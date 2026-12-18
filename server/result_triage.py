"""Optional diagnostic measurements. Never add them to paper scores."""

import hashlib
import json

STEPS = {
    "flow": (
        "核对入口选区、方向、面积及法向流量积分，区分全域与对称域",
        "纠正入口施加方式，核实原生设置并保留原文目标",
    ),
    "thermal": (
        "核对同一控制体、符号、积分面、单位、周期倍数及储能项",
        "核实实际加热面积、功率与流固界面，修正后重建",
    ),
    "geometry": ("从保存模型核对尺寸和区域选区", "复核图示比例和几何映射，修正后重建"),
    "metric": ("核对原生分量、统计窗口与单位", "从已保存解重建报告定义并独立复核"),
    "material": ("核对物性单位、温区和有效材料域", "检查公式与材料绑定，修正后重建"),
}


def _measure(spec, key, row):
    from .science_review import evaluate

    # Reuse exactly the same unit and component parser as the designated reports.
    field = dict(spec, key=key, reference=0, near_zero=True, abs_tol=1)
    measurement = evaluate({key: field}, row)[key]
    if measurement["status"] not in {"FAIL", "PASS"}:
        raise ValueError(measurement.get("reason", "missing readback"))
    return measurement["actual"]


def triage(doc, row):
    from .science_review import number

    if row.get("state") != "CLOSED":
        return []
    actions = []
    for name, spec in doc.get("diagnostic_readbacks", {}).items():
        info = {
            "name": name,
            "input_sha256": row.get("input_sha256"),
            "operation": row.get("operation_id"),
            "case": doc.get("case_id") or doc.get("operation_id"),
            "paper": doc.get("paper"),
            "job_created": row.get("job_created"),
            "first_submit_ns": row.get("first_submit_ns"),
            "spec": spec,
        }
        try:
            domain = spec["domain"]
            if domain not in STEPS:
                raise ValueError("unknown diagnostic domain")
            tol = number(spec["abs_tol"])
            if tol < 0 or ("compare_key" in spec) == ("reference" in spec):
                raise ValueError(
                    "specify a nonnegative diagnostic tolerance and one comparator"
                )
            actual = _measure(spec, spec.get("key", name), row)
            if "compare_key" in spec:
                other = dict(spec)
                for k in ("native_unit", "component", "component_source"):
                    other.pop(k, None)
                    if "compare_" + k in spec:
                        other[k] = spec["compare_" + k]
                if spec["compare_key"] == spec.get("key", name):
                    raise ValueError("identical diagnostic keys")
                target = _measure(other, spec["compare_key"], row)
            else:
                target = spec["reference"]
            delta = number(actual) - number(target)
            if abs(delta) <= tol:
                continue
            info.update(actual=actual, target=target, delta=str(delta))
            detail = f"{actual} vs {target} {spec['unit']}"
        except (KeyError, ValueError, TypeError) as exc:
            domain = "metric"
            detail = info["missing"] = str(exc)
        key = hashlib.sha256(json.dumps(info, sort_keys=True).encode()).hexdigest()
        past = doc.get("attempts", {}).get(key, {})
        step = 0
        if str(past.get("evidence") or "").strip():
            if past.get("outcome") == "ruled_out":
                continue
            if past.get("outcome") in ("fixed", "ineffective", "confirmed"):
                step = 1
        actions.append(
            {
                "domain": domain,
                "observation": info,
                "observation_id": key,
                "action": f"{name} {detail} · {STEPS[domain][step]}",
                "read_only": True,
                "step": step + 1,
            }
        )
    return sorted(
        actions,
        key=lambda x: ("metric", "flow", "thermal", "geometry", "material").index(
            x["domain"]
        ),
    )

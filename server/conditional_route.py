"""Rank an exploratory trial from the current evidence. No native operations."""


def select(doc, results, queue):
    ctx = doc.get("_conditional_context")
    if (
        not ctx
        or not ctx["matched"]
        or not any(q["domain"] == "calibration" for q in queue)
    ):
        return None
    row = doc["_diagnostic_row"]
    if (
        row.get("state") != "CLOSED"
        or row.get("submissions") != 1
        or row.get("active_at_close") != 0
        or row.get("exit_code") != 0
        or not row.get("first_submit_ns")
        or doc["_observed_native"]["termination"]
        not in ("CONVERGED", "SOLVER_RETURNED")
        or not results
        or any(s["status"] not in ("PASS", "FAIL") for s in results.values())
    ):
        return None
    variables = {
        k: v["variable"] for k, v in ctx["decisions"].items() if v.get("variable")
    }
    if not variables:
        return None
    known = doc.get("diagnosis", {})
    if known.get("domain") and known["domain"] != "calibration":
        return None
    limit = doc.get("improvement", {}).get("max_revisions")
    if limit != "until_deadline" and not (type(limit) is int and limit > 0):
        return None
    for key, item in ctx["decisions"].items():
        if not item["conditional"]:
            continue
        spec = doc["inputs"][key]
        trace = item.get("source_trace", {})
        if trace.get("review") == "STALE_OR_INCOMPLETE" or (
            trace.get("leads")
            and trace.get("review") != "MATCHED"
            and not spec.get("rationale")
            and item["selected"]["kind"] == "assumption"
        ):
            return {
                "domain": spec.get("domain") or "metric",
                "read_only": True,
                "action": f"先回查 {key} 的原文标注，核实工况、单位或记录排除依据",
                "source_trace": trace,
            }
        if (
            item["selected"]["kind"] == "reported"
            and not spec.get("rationale")
            and any(
                v["kind"] == "reported" and v["value"] != item["selected"]["value"]
                for v in item["alternatives"]
            )
        ):
            return {
                "domain": spec.get("domain") or "metric",
                "read_only": True,
                "action": f"核对 {key} 的原文冲突并记录取舍依据，不能用拟合消除冲突",
            }
    for domain, attempt in doc.get("attempts", {}).items():
        if (
            attempt.get("outcome") == "confirmed"
            and attempt.get("evidence")
            and domain != "calibration"
        ):
            known_action = next((q for q in queue if q["domain"] == domain), None)
            if known_action:
                return dict(known_action, read_only=True, evidence=attempt["evidence"])
    if known.get("evidence"):
        return None
    failed = [k for k, s in results.items() if s["status"] == "FAIL"]
    if not failed:
        return None
    return {
        "domain": "calibration",
        "mode": "EXPLORE_ASSUMPTIONS",
        "action": "按有依据的假设范围选点，比较 "
        + ", ".join(failed)
        + "。沿用原任务执行 scripts/improve_case.py，记录有效最优解",
        "failed": failed,
        "protected": [k for k, s in results.items() if s["status"] == "PASS"],
        "variables": variables,
        "diagnostic_keys": list(doc.get("diagnostic_readbacks", {})),
        "input_sha256": row["input_sha256"],
        "first_submit_ns": row["first_submit_ns"],
        "interpretation": "条件探索，未证明偏差由所选参数引起，未测项目保持未知",
    }

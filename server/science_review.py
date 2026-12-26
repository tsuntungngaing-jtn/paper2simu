"""Read only local native readbacks. An error diagnosis never implies a new submission."""

import json
from decimal import Decimal

from .science_inputs import lookup

REPAIRS = {
    "case": "核对工况、单位与参考值，按同一工况配对",
    "metric": "核对统计窗口、截面与表达式，从保存解重新提取",
    "geometry": "检查几何、区域与连通关系",
    "flow": "检查实际入口和出口读回",
    "thermal": "核实热边界的选区和有效面积",
    "material": "检查物性、单位和温区",
    "physics": "核对物理模型适用范围",
    "numerics": "按需诊断网格和收敛",
    "calibration": "仅对有范围依据的缺失参数规划条件校准",
}


def number(x):
    if type(x) not in (int, float) or not Decimal(str(x)).is_finite():
        raise ValueError("expected finite number")
    return Decimal(str(x))


# Fixed SI relationships. No expression evaluation or inference from a target.
HEAT_ROUTES = {
    "area_resistance_supply": ("cm2 K/W","K",("wall",)),
    "area_resistance": ("cm2 K/W","K",("wall","inlet")),
    "nu_wall_bulk": ("1", "K", ("wall", "fluid")),
    "darcy_pressure": ("1", "Pa", ("inlet", "outlet")),
    "fluid_temperature": ("K", "K", ("fluid",)),
}


def heat_inputs(spec):
    unit, native, slots = HEAT_ROUTES[spec["formula"]]
    inputs = spec.get("inputs")
    if (spec.get("unit") != unit or not isinstance(inputs, dict) or set(inputs) != set(slots)
            or any(not isinstance(v, dict) or v.get("unit") != native
                   or not isinstance(v.get("report"), str) or not v["report"].strip()
                   or not str(v.get("selection") or "").strip() for v in inputs.values())):
        raise ValueError("invalid derived report, selection or SI unit")
    keys = [inputs[k]["report"] for k in slots]
    if len(set(keys)) != len(keys):
        raise ValueError("distinct reports required")
    return keys


def study_value(raw, spec):
    """Compute SI heat-sink quantities from one independently reopened Fluent case."""
    import math

    def read(name):
        entries = raw if isinstance(raw, list) else [raw]
        values = [entry[name] for entry in entries if name in entry]
        if len(values) != 1:
            raise ValueError("missing or ambiguous report " + name)
        v = values[0]
        if isinstance(v, list):
            # One aggregate report with optional zero group ID. No per-zone selection.
            if len(v) not in (1,2) or (len(v)==2 and (v[1]!=0 or (spec["formula"] in HEAT_ROUTES and type(v[1]) is not int))):
                raise ValueError("ambiguous report components " + name)
            v = v[0]
        return number(v) if spec["formula"] in HEAT_ROUTES else float(number(v))

    def positive(value):
        if not math.isfinite(value) or value <= 0:
            raise ValueError("invalid physical scale or zero denominator")
        return value

    name=spec["formula"]
    if name in HEAT_ROUTES:
        values = [read(k) for k in heat_inputs(spec)]
        if name == "fluid_temperature":
            return positive(values[0])
        if not str(spec.get("scale_source") or "").strip():
            raise ValueError("missing physical scale provenance")
        if name == "area_resistance_supply":
            supply=positive(number(spec.get("supply_K")))
            return positive(values[0]-supply)/positive(number(spec.get("flux_W_cm2")))
        delta = positive(values[0] - values[1])
        if name == "area_resistance":
            positive(values[1])
            return delta / positive(number(spec.get("flux_W_cm2")))
        if name == "nu_wall_bulk":
            positive(values[1])
            return positive(number(spec.get("scale_K"))) / delta
        return positive(number(spec.get("scale_per_Pa"))) * delta
    units={"reff":"K/W","delta_t":"K","delta_p":"Pa","j_over_f":"1"}
    if spec["unit"] != units[name]:
        raise ValueError("incorrect formula units")
    if name == "reff":
        return (read("tbase")-read("tin"))/positive(read("qheater"))
    if name == "delta_t":
        spread=read("tmax")-read("tmin")
        if spread < 0:
            raise ValueError("reversed temperature extrema")
        return spread
    dp = read("pin")-read("pout")
    if name == "delta_p":
        return dp
    water=spec["water"]
    rho,mu,cp,k=(positive(float(number(water[x]))) for x in ("rho","mu","cp","k"))
    u=positive(float(number(spec["velocity_m_s"])))
    length=positive(float(number(spec["length_m"])))
    d=4*positive(read("fluidvolume"))/positive(read("pairarea"))
    flux=positive(read("qheater"))/positive(read("heatarea"))
    h=flux/positive(read("tbase")-(read("tin")+read("bulk"))/2)
    re=positive(rho*u*d/mu)
    pr=positive(mu*cp/k)
    j=h*d/k/(re*pr**(1/3))
    f=positive(dp*d/(2*u*u*rho*length))
    return j/f


# Previously frozen SI derivations without a formula tag. Match the entire
# definition, including references and sources. Never edit the task or its snapshot.
SINGLE_30 = {'reff': {'unit': 'K/W', 'reference': 2.74, 'definition': '(area mean bottom temperature - inlet temperature)/(heater area * flux), Eq4', 'source': 'Fig8a p8 single-layer black square at 3.0 m/s, graphical estimate'}, 'delta_t': {'unit': 'K', 'reference': 3.66, 'definition': 'bottom max minus bottom min, Eq5', 'source': 'Fig8b p8 single-layer black square at 3.0 m/s, graphical estimate'}, 'delta_p': {'unit': 'Pa', 'reference': 8650, 'definition': 'inlet minus outlet area mean static pressure', 'source': 'Fig8c p8 single-layer black square at 3.0 m/s, graphical estimate'}, 'j_over_f': {'unit': '1', 'reference': 0.145, 'definition': 'Eqs6-14, Dh=4V/S, all fluid and wetted interface once, L=5.6 mm assumed. Tav=(Tin+mass mean Tout)/2, h=q/(Ts-Tav), Nu=hDh/k, Re=rho U Dh/mu, Pr=mu cp/k, j=Nu/(Re Pr^(1/3)), f=dp Dh/(2 U^2 rho L)', 'source': 'Fig8d p8 single-layer black square at 3.0 m/s, graphical estimate', 'water': {'rho': 998.2, 'cp': 4182, 'mu': 0.001003, 'k': 0.6}, 'velocity_m_s': 3.0, 'length_m': 0.0056}}

def formula_name(metrics,name):
    return metrics[name].get('formula',name if metrics==SINGLE_30 else None)

def validate_routes(metrics,reports):
    needed={'reff':{'tbase','tin','qheater'},'delta_t':{'tmax','tmin'},
            'delta_p':{'pin','pout'},'j_over_f':{'pin','pout','fluidvolume','pairarea','qheater','heatarea','tbase','tin','bulk'}}
    for k,spec in metrics.items():
        formula=formula_name(metrics,k)
        if spec.get("native_unit", spec.get("unit")) != spec.get("unit"):
            raise ValueError("inconsistent native unit "+k)
        if formula in HEAT_ROUTES:
            keys = heat_inputs(spec)
            missing = set(keys) - set(reports)
            if missing:
                raise ValueError("unbound derived metric "+k+": "+", ".join(sorted(missing)))
            probe=float(number(spec.get("supply_K")))+1 if formula=="area_resistance_supply" else 2
            study_value({key: [probe-i, 0] for i, key in enumerate(keys)}, spec)
            continue
        if formula is None:
            if spec.get('key',k) not in reports:raise ValueError('unbound native metric '+k)
        else:
            if formula not in needed or not needed[formula]<=set(reports):
                raise ValueError('unbound derived metric '+k)
            study_value([{n:[2 if n in ('pin','tbase','tmax') else 1,0] for n in needed[formula]}],dict(spec,formula=formula))

def score_limit(spec):
    ref=number(spec["reference"])
    if not ref or spec.get("near_zero") is True:
        return number(spec["abs_tol"])
    return abs(ref)*Decimal("0.15")


def evaluate(metrics, row):
    results = {}
    rb = row.get("readback") or {}
    closed = (
        row.get("state") == "CLOSED"
        and row.get("submissions") == 1
        and row.get("exit_code") == 0
        and row.get("active_at_close") == 0
    )
    for name, spec in metrics.items():
        key = spec.get("key", name)
        out = results[name] = dict(spec, status="NOT_RUN")
        out.pop("error", None)
        if not closed:
            continue
        try:
            if not (spec.get("unit") and spec.get("definition") and spec.get("source")):
                raise ValueError("补齐单位、定义和论文出处")
            if spec.get("native_unit", spec["unit"]) != spec["unit"]:
                raise ValueError("单位不一致")
            if row["solver"] == "comsol":
                value = rb["quantities"][key]["reopened"]
            elif formula_name(metrics,name) is not None:
                formula=formula_name(metrics,name)
                value = study_value(rb["raw"],dict(spec,formula=formula))
                if 'formula' not in spec:out['derived_by']=formula
            else:
                raw = rb["raw"]
                matches = [
                    e[key]
                    for e in (raw if isinstance(raw, list) else [raw])
                    if key in e
                ]
                if len(matches) != 1:
                    raise ValueError("报告缺失或重名")
                value = matches[0]
                if isinstance(value, list):
                    index = spec.get("component", 0 if len(value) == 1 else None)
                    if (type(index) is not int or not 0 <= index < len(value)
                            or (len(value) != 1 and not spec.get("component_source"))):
                        raise ValueError("需明确统计分量和原生定义来源")
                    value = value[index]
            ref = number(spec["reference"])
            if isinstance(value, Decimal):
                delta = abs(value - ref)
                value = float(value)
                number(value)
            else:
                delta = abs(number(value) - ref)
            absolute = not ref or spec.get("near_zero") is True
            scale = score_limit(spec)
            if scale <= 0:
                raise ValueError("绝对容差须大于零")
            out.update(
                actual=value,
                error=str(delta if absolute else delta / abs(ref)),
                mode="absolute" if absolute else "relative",
                status="PASS" if delta < scale else "FAIL",
            )
        except (TypeError, KeyError, ValueError, ArithmeticError) as exc:
            out.update(status="MISSING", reason=str(exc))
    return results


def checked_scores(doc, row, events):
    """Use only declared diagnostics, before the paper objective or any fit."""
    from .result_triage import triage

    findings = triage(doc, row)
    if row.get("time_contract") and (row.get("transient") or {}).get("contract")!=row["time_contract"]:
        findings.append(dict(domain="numerical",action="Verify full time window and reopened fields",read_only=True))
    rb = row.get("readback") or {}
    if row.get("solver") == "fluent" and row.get("state") == "CLOSED" and (
        rb.get("iteration_evidence") == "UNKNOWN"
        or (events.get("iteration_source") == "session-v1" and not (
            rb.get("iteration_evidence") == "MEASURED_ZERO"
            and rb.get("additional_iterations") == 0
            and type(rb.get("iterations_before")) is int
            and rb["iterations_before"] == rb.get("iterations_after")
        ))
    ):
        findings.insert(0, dict(domain="metric", action="独立重开的追加步数未知，仅作诊断", read_only=True))
    if events["save"] == "CHECKPOINT_CHANGED":
        findings.insert(0, dict(domain="metric", action="保存文件与原作业摘要不符，核对原保存点", read_only=True))
    unresolved = (row.get("solver") == "fluent" and "iteration_limit" in row.get("returned", {})
                  and events["termination"] != "CONVERGED")
    if "score_context" in doc and row.get("state") == "CLOSED":
        from .score_binding import matches
        if not matches(doc["score_context"], row):
            findings.append(dict(domain="metric", action="Verify original and revision score identity", read_only=True))
    if (row.get("solver") == "fluent" and row.get("state") == "CLOSED"
            and any(m.get("formula") in HEAT_ROUTES for m in doc.get("metrics", {}).values())
            and (events["termination"] != "CONVERGED" or rb.get("iteration_evidence") != "MEASURED_ZERO"
                 or rb.get("additional_iterations") != 0 or type(rb.get("iterations_before")) is not int
                 or rb["iterations_before"] <= 0 or rb["iterations_before"] != rb.get("iterations_after"))):
        findings.append(dict(domain="metric", action="Verify convergence and zero-step reopen", read_only=True))
    return evaluate(doc.get("metrics", {}), {} if findings or unresolved else row), findings


def posthoc_comparisons(scores):
    """Keep observations separate from acceptance when no pre-submit snapshot exists."""
    fields = ("unit", "source", "definition", "reference", "actual", "reason")
    comparisons = {name: {k: item[k] for k in fields if k in item}
                   for name, item in scores.items()}
    pending = {name: dict(status="NOT_RUN", reason="No pre-submit metric snapshot")
               for name in scores}
    return pending, comparisons


def remediation(root, doc, results, searches):
    event = doc.get("_observed_native", {})
    state = event.get("state")
    if state in ("FAILED", "TIMEOUT") or (
        state == "CLOSED" and event.get("has_limit")
        and event.get("termination") in ("UNKNOWN", "LIMIT_UNCONFIRMED")
    ):
        from .failure_diagnosis import actions
        queue = actions(event)
        first = queue[0]
        searches["repair:" + first["domain"]] = lookup(
            root, doc, first["action"], first["domain"], 3
        )
        return queue, first["action"]
    failed = [k for k, v in results.items() if v["status"] in ("FAIL", "MISSING")]
    observed = doc.get("_findings")
    if observed is None:
        from .result_triage import triage
        observed = triage(doc, doc.get("_diagnostic_row", {}))
    if not failed and not observed:
        return [], None
    previous = doc.get("attempts", {})
    queue = []
    for domain, action in REPAIRS.items():
        if previous.get(domain, {}).get("outcome") in (
            "ruled_out",
            "ineffective",
            "fixed",
        ) and previous[domain].get("evidence"):
            continue
        queue.append({"domain": domain, "action": action})
    confirmed = doc.get("diagnosis", {})
    if any(results[k]["status"] == "MISSING" for k in failed):
        queue = [{"domain": "metric", "action": "核对报告名称、统计分量、单位与表达式，从保存点提取，缺项不拟合"}]
    elif observed:
        queue = observed
    else:
        from .conditional_route import select

        selected = select(doc, results, queue)
        if selected:
            queue = [selected] + [
                item for item in queue if item["domain"] != selected["domain"]
            ]
        elif confirmed.get("evidence"):
            queue.sort(key=lambda item: item["domain"] != confirmed.get("domain"))
    if not queue:
        return [], "所有登记方法已尝试，复核模型适用范围，保留未达标结论"
    topic = queue[0]["domain"]
    searches["repair:" + topic] = lookup(
        root, doc, " ".join(failed) + " " + queue[0]["action"], topic, 3
    )
    if observed or queue[0].get("read_only"):
        return queue, queue[0]["action"]
    if topic == "calibration":
        if not doc.get("calibration_plan"):
            if queue[0].get("mode") == "EXPLORE_ASSUMPTIONS":
                return queue, queue[0]["action"]
            return queue, "列出有物理依据的可变参数及独立留出工况"
        from .channel_fit import validate

        try:
            plan = json.loads(
                (root / doc["calibration_plan"]).read_text(encoding="utf-8-sig")
            )
            validate(plan)
        except (
            OSError,
            ValueError,
            KeyError,
            TypeError,
            ImportError,
            RuntimeError,
        ) as exc:
            queue[0]["read_only"] = True
            return queue, "校准计划需修正 " + str(exc)
        if plan.get("issue"):
            queue[0]["read_only"] = True
            return queue, "优先修复 " + str(plan["issue"])
        method = plan.get("method", "auto")
        if method == "auto":
            if plan.get("response") in ("expensive", "nonsmooth"):
                method = "gp"
            elif plan.get("response") == "smooth" and 1 < len(plan["variables"]) < 4:
                method = "least_squares"
        queue[0].update(
            method=method, variables=list(plan["variables"]), budget=plan["budget"]
        )
        return queue, "现有通道校准计划已校验，保留原工况时间及尝试限制，不在此处重投"
    return queue, queue[0]["action"]

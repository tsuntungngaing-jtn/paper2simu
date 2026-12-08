"""Pure historical bounded research plan: no host, ledger, or native calls."""
import copy
import math
from pathlib import Path
import re
from .autonomous_exploration import validate_candidate
from .review_authority import content_digest
from .acceptance_contract import validate_acceptance
from uncertainty.parameter_belief import ParameterBelief
from uncertainty.sensitivity import plan_endpoint_runs


def require(ok, message):
    if not ok:
        raise PermissionError(message)


NAME = re.compile(r"[A-Za-z][A-Za-z0-9_]{0,127}")
UNIT = re.compile(r"[A-Za-z0-9_*/^(). -]{1,80}")


def number(v):
    return type(v) in (int, float) and math.isfinite(v)


def planned_trials(p):
    r = p.get("research")
    if r is None:
        return []
    require(isinstance(r, dict) and set(r) == {"controller_root", "case_spec",
                 "seed_assignments", "parameter_bindings", "qois", "expand_endpoints"},
            "exact bounded research scope required")
    spec = r["case_spec"]
    require(not isinstance(spec, dict) or "ua_contract" not in spec,
            "UA strict tasks cannot use the historical baseline parameter executor")
    require(isinstance(spec, dict) and spec.get("current_task", "solve") == "solve",
            "original scientific case specification required")
    require(isinstance(r["controller_root"], str) and Path(r["controller_root"]).is_absolute(),
            "existing protected case directory required")
    validate_acceptance(spec.get("acceptance_spec"))
    criteria = spec.get("acceptance_spec", {}).get("criteria", [])
    require(len(criteria) == 6 and all(c["metric"] == "absolute_error" or c["tolerance"] == .15
                                      for c in criteria), "preserve frozen six criteria and strict relative threshold")
    require(isinstance(r["qois"], dict) and set(r["qois"]) == {c["id"] for c in criteria},
            "exact six frozen QoI definitions required")
    for c in criteria:
        q = r["qois"][c["id"]]
        require(isinstance(q, dict) and set(q) == {"expression","unit","dataset_tag","solution_tag","inner","outer"}
                and q["unit"] == c["unit"]
                and isinstance(q["expression"], str) and 0 < len(q["expression"].strip()) <= 1024
                and all(isinstance(q[k], str) and NAME.fullmatch(q[k]) for k in ("dataset_tag","solution_tag"))
                and all(type(q[k]) is int and q[k] >= 1 for k in ("inner","outer")),
                "explicit approved native scalar expression, unit and solution indices required")
    bounds = r["parameter_bindings"]
    require(isinstance(bounds, dict) and bounds, "existing global parameter bindings required")
    names = []
    for q,b in bounds.items():
        require(isinstance(q,str) and q and isinstance(b,dict) and set(b)=={"name","unit","range"}
                and isinstance(b["name"],str) and NAME.fullmatch(b["name"])
                and isinstance(b["unit"],str) and UNIT.fullmatch(b["unit"])
                and isinstance(b["range"],list) and len(b["range"])==2
                and all(number(v) for v in b["range"]) and b["range"][0]<=b["range"][1],
                "explicit finite physical parameter scope required")
        names.append(b["name"])
    require(len(set(names))==len(names), "duplicate native parameter binding")
    require(type(r["expand_endpoints"]) is bool and isinstance(r["seed_assignments"],list)
            and r["seed_assignments"], "at least one evidence-labeled seed required")
    maximum = spec.get("exploration_policy", {}).get("max_candidates")
    require(type(maximum) is int and 1 <= maximum <= 100, "original candidate limit required")
    require(len(r["seed_assignments"]) <= maximum, "seed count exceeds original candidate limit")
    candidates = {}
    designs = set()
    def add(assignments):
        a = validate_candidate(spec, copy.deepcopy(assignments))
        require(set(x["quantity_id"] for x in a["assignments"]) == set(bounds),
                "complete parameter assignment for this native scope required")
        for x in a["assignments"]:
            b = bounds[x["quantity_id"]]
            require(number(x["value"]) and x["unit"] == b["unit"]
                    and all(number(v) for v in x["range"])
                    and b["range"][0] <= x["range"][0] <= x["value"] <= x["range"][1] <= b["range"][1],
                    "candidate outside actual approved native parameter scope")
        design=content_digest({x["quantity_id"]:x["value"] for x in a["assignments"]})
        if design not in designs and len(candidates)<maximum:
            candidates[a["candidate_id"]] = a
            designs.add(design)
    for seed in r["seed_assignments"]:
        add(seed)
    if r["expand_endpoints"]:
        for seed in r["seed_assignments"]:
            for a in seed:
                belief=ParameterBelief(parameter=a["quantity_id"],symbol=bounds[a["quantity_id"]]["name"],
                    unit=a["unit"],status="inferred",central_estimate=a["value"],
                    plausible_range={"low":a["range"][0],"high":a["range"][1]},
                    coverage="low",range_kind="estimated_plausible_range")
                for v in plan_endpoint_runs(belief)["runs"]:
                    if v["value"] == a["value"]:
                        continue
                    varied=copy.deepcopy(seed)
                    changed=next(x for x in varied if x["quantity_id"]==a["quantity_id"])
                    changed["value"]=v["value"]
                    changed["origin"]="assumption"
                    changed["basis"]=a["basis"]+"; existing endpoint sensitivity plan: "+v["label"]
                    changed["calibration_refs"]=[]
                    changed["validation_refs"]=[]
                    add(varied)
    template=p["production"]
    out=[]
    for cid,candidate in candidates.items():
        ident=content_digest([p["resource_id"],p["clock_contract"]["contract_sha256"],
                              template["operation_id"],cid])
        prep=copy.deepcopy(template["preparation"])
        for key in ("result_path","progress_path"):
            path=Path(prep[key])
            prep[key]=str(path.with_name(path.stem+"-"+ident[:24]+path.suffix))
        prep["parameter_updates"]={bounds[a["quantity_id"]]["name"]:
                format(a["value"],".17g")+("["+a["unit"]+"]" if a["unit"]!="1" else "")
                for a in candidate["assignments"]}
        prep["qoi_readbacks"]=copy.deepcopy(r["qois"])
        op=dict(template,operation_id="research-"+ident,run_id="native-"+ident,preparation=prep)
        out.append({"candidate":candidate,"operation":op})
    require(out, "no well-posed approved research candidate")
    return out


def operation_ids(p):
    return {x["operation_id"] for x in [*p["fixtures"],p["production"]]} | {
        t["operation"]["operation_id"] for t in planned_trials(p)}



"""Additional opt-in scientific checks; never replaces the frozen QoI contract."""
import math
import json
import re
from .receipt_evidence import load_receipt, load_retained_bytes
from .review_authority import content_digest, require_verified

def _finite(v):
    if type(v) not in (int, float) or not math.isfinite(v):
        raise ValueError("finite real value required")
    return v

def _history_value(history, window, objective_type):
    """Compute the frozen estimator from exact retained sample data.
    No extrapolation, implicit interpolation, or unfrozen quadrature.
    """
    if not isinstance(history,list) or not history:
        raise ValueError("missing objective history")
    if any(not isinstance(row,list) or len(row)!=2 for row in history):
        raise ValueError("history requires [time,value] samples")
    samples=[(_finite(t),_finite(v)) for t,v in history]
    if any(b[0]<=a[0] for a,b in zip(samples,samples[1:])):
        raise ValueError("history times must be strictly increasing")
    if objective_type=="steady":
        if window!={"aggregation":"steady_scalar"} or len(samples)!=1:
            raise ValueError("steady scalar definition mismatch")
        return samples[0][1]
    start,end=_finite(window["start"]),_finite(window["end"])
    if objective_type=="terminal_time":
        if window.get("aggregation")!="terminal_sample" or start!=end or samples[-1][0]!=end:
            raise ValueError("terminal sample window mismatch")
        return samples[-1][1]
    if (window.get("aggregation")!="trapezoidal_time_mean" or start>=end
            or samples[0][0]!=start or samples[-1][0]!=end or len(samples)<2):
        raise ValueError("time-average window or aggregation mismatch")
    return math.fsum((b[0]-a[0])*(a[1]+b[1])/2 for a,b in zip(samples,samples[1:]))/(end-start)


def _verified_values(contract,result,*,root,index,authority):
    # The frozen contract identifies the expected runs and output lineage;
    # an operator/reviewer supplies a new binding if native IDs only become
    # available after submission. Never choose them from the result being scored.
    if root is None or not isinstance(index,dict) or authority.index_sha256!=content_digest(index):
        raise ValueError("independently approved retained lineage index required")
    lineage=contract.get("lineage")
    window=contract.get("extraction_window")
    if not isinstance(lineage,dict) or set(lineage)!={"baseline","candidate"} or not isinstance(window,dict):
        raise ValueError("frozen lineage and extraction window required")
    if result.get("lineage")!=lineage or result.get("extraction_window")!=window:
        raise ValueError("run/solution/dataset lineage or time window mismatch")
    if contract["objective_type"]!="steady" and window.get("end")!=contract["evaluation_time"]:
        raise ValueError("frozen evaluation time mismatch")
    require_verified(authority,"round11_frozen_lineage",{"contract_sha256":content_digest(contract),"lineage":lineage})
    refs=result.get("lineage_receipts")
    if not isinstance(refs,dict) or set(refs)!=set(lineage) or len(set(refs.values()))!=2:
        raise ValueError("distinct native lineage receipts required")
    keys=("case_id","plan_sha256","model_sha256","operation_id","run_id","solution_id","dataset_id","provider_instance")
    values={}
    for label in ("baseline","candidate"):
        identity=lineage[label]
        if not isinstance(identity,dict) or set(identity)!=set(keys) or any(not isinstance(identity[k],str) or not identity[k].strip() for k in keys):
            raise ValueError("incomplete native lineage")
        if any(not re.fullmatch(r"[0-9a-f]{64}",identity[k]) for k in ("plan_sha256","model_sha256")):
            raise ValueError("invalid lineage digest")
        receipt=load_receipt(root,index,refs[label])
        if (receipt.get("lineage")!=identity or receipt.get("extraction_window")!=window
                or receipt.get("contract_sha256")!=content_digest(contract)
                or receipt.get("native_terminal") is not True or receipt.get("fresh_solution") is not True
                or receipt.get("objective_binding")!={k:contract[k] for k in ("objective_type","expression","selection","unit","algorithm","evaluation_time")}):
            raise ValueError("native lineage receipt mismatch")
        require_verified(authority,"round11_native_lineage_receipt",receipt)
        data=json.loads(load_retained_bytes(root,index,receipt["history_artifact_id"]))
        if not isinstance(data,dict) or data.get("lineage")!=identity or data.get("extraction_window")!=window:
            raise ValueError("history artifact lineage mismatch")
        values[label]=_history_value(data["samples"],window,contract["objective_type"])
    if any(lineage["baseline"][k]==lineage["candidate"][k] for k in ("operation_id","run_id")):
        raise ValueError("baseline and candidate must identify distinct native runs")
    for label,key in (("baseline","baseline"),("candidate","objective")):
        if not math.isclose(values[label],_finite(result[key]),rel_tol=1e-12,abs_tol=1e-12):
            raise ValueError("reported objective differs from retained extraction")
    return values


def evaluate(contract, result, *, authority, root=None, index=None):
    require_verified(authority, "round10_frozen_optimization_contract", contract)
    if result.get("contract_sha256") != content_digest(contract):
        raise ValueError("result not bound to frozen contract")
    require_verified(authority, "round10_fresh_optimization_result", result)
    for k in ("objective_type", "expression", "selection", "unit", "evaluation_time", "algorithm"):
        if k not in contract or contract[k] is None or contract[k] == "" or result.get(k) != contract[k]:
            raise ValueError("objective definition mismatch: " + k)
    if contract["objective_type"] not in {"terminal_time", "time_average", "steady"}:
        raise ValueError("unknown objective type")
    if not all(result.get(k) is True for k in ("fresh_solution", "native_terminal", "converged", "independent_validation")):
        return {"status": "BLOCKED_OR_INCOMPLETE", "reproduction_pass": False}
    if "lineage" not in contract or root is None or index is None:
        return {"status":"BLOCKED_OR_INCOMPLETE","reason":"VERIFIED_LINEAGE_REQUIRED","reproduction_pass":False}
    values = _verified_values(contract,result,root=root,index=index,authority=authority)
    reference, candidate = _finite(contract["reference_objective"]), values["candidate"]
    baseline_ref, baseline_sim = _finite(contract["reference_baseline"]), values["baseline"]
    if contract.get("direction") not in {"min", "max"}:
        raise ValueError("objective direction required")
    sign = 1 if contract["direction"] == "min" else -1
    gain_ref, gain_sim = sign*(baseline_ref-reference), sign*(baseline_sim-candidate)
    gain_tol = _finite(contract["gain_absolute_tolerance"])
    if not gain_ref > 0 or not gain_tol > 0 or gain_tol >= gain_ref:
        raise ValueError("gain tolerance must distinguish no improvement")
    if reference == 0:
        raise ValueError("zero objective requires separate absolute QoI contract")
    constraints = contract["constraints"]
    observed = result["constraint_values"]
    if not isinstance(constraints, dict) or set(constraints) != set(observed):
        raise ValueError("complete constraint manifest required")
    feasible = True
    for key, spec in constraints.items():
        val = _finite(observed[key])
        lo, hi = spec.get("lower"), spec.get("upper")
        if lo is None and hi is None:
            raise ValueError("constraint bounds required")
        if lo is not None and hi is not None and _finite(lo)>_finite(hi):
            raise ValueError("inverted constraint bounds")
        feasible &= (lo is None or val >= _finite(lo)) and (hi is None or val <= _finite(hi))
    error = abs(candidate-reference)/abs(reference)
    gain_error = abs(gain_sim-gain_ref)
    passed = error < .15 and gain_sim > 0 and gain_error < gain_tol and feasible
    return {"status": "PASS_ADDITIONAL_CHECKS" if passed else "FAIL_ADDITIONAL_CHECKS",
            "objective_relative_error": error, "gain_reference": gain_ref,
            "gain_observed": gain_sim, "gain_absolute_error": gain_error,
            "constraints_feasible": feasible, "reproduction_pass": False}

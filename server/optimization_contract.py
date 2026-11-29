"""Additional opt-in scientific checks; never replaces the frozen QoI contract."""
import math
from .review_authority import content_digest, require_verified

def _finite(v):
    if type(v) not in (int, float) or not math.isfinite(v):
        raise ValueError("finite real value required")
    return v

def evaluate(contract, result, *, authority):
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
    reference, candidate = _finite(contract["reference_objective"]), _finite(result["objective"])
    baseline_ref, baseline_sim = _finite(contract["reference_baseline"]), _finite(result["baseline"])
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

"""Bounded one-factor response estimates on verified, retained physical trials."""
import math


def pair(history, best):
    last = history[-1]
    field = last.get("axis")
    if (not field or not best or last["asset"] != best["asset"]
            or last.get("decision") != "KEEP" or "response_test" not in last.get("trial_plan", {})
            or last.get("test_result", {}).get("result") != "SUPPORTED_AT_POINT"):
        return None
    prior = next((t for t in reversed(history[:-1]) if t.get("decision") == "KEEP"), None)
    if not prior or prior["asset"] == last["asset"]:
        return None
    for trial in (prior, last):
        if (trial.get("events", {}).get("reopen") != "VERIFIED"
                or not trial.get("residuals") or not trial.get("point")):
            return None
    a, b = prior["point"], last["point"]
    if a.keys() != b.keys() or {k for k in a if a[k] != b[k]} != {field}:
        return None
    if prior["residuals"].keys() != last["residuals"].keys():
        return None
    return dict(field=field, x=a[field], before=prior["residuals"],
                assets=[prior["asset"], last["asset"]])


def estimate(pair, x, residuals, target, sign, bounds):
    """No extrapolation beyond one measured step or the original input interval."""
    lo, hi = bounds
    dx = x - pair["x"]
    if not dx or not lo <= pair["x"] <= hi:
        return None
    y = {k:float(v) for k,v in residuals.items()}
    slopes = {k:(y[k]-float(pair["before"][k]))/dx for k in y}
    if not all(math.isfinite(v) for v in [*y.values(), *slopes.values()]):
        return None
    slope = slopes[target]
    if slope*sign <= 0 or abs(slope*dx) <= .005*max(1, abs(y[target])):
        return None
    step = min(abs(dx), max(-abs(dx), -y[target]/slope))
    value = min(hi, max(lo, x+step))
    predicted = {k:v+slopes[k]*(value-x) for k,v in y.items()}
    if (not all(math.isfinite(v) for v in predicted.values())
            or any(abs(y[k]) < 1 <= abs(predicted[k]) for k in y)
            or max(map(abs, predicted.values())) >= max(map(abs, y.values()))):
        return None
    return value, slopes, predicted

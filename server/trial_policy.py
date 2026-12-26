"""Evidence-driven next trial for new ordinary cases. No solver or authorization I/O."""
from math import isfinite

VERSION = "response-v1"


def local_pivot(cfg):
    return (cfg.get("trial_policy")==VERSION and cfg.get("evidence_pivot") is True
            and cfg.get("pivot_strategy")=="source-response-v1" and "research_agent" not in cfg
            and not cfg.get("corrections"))


def enabled(doc):
    return doc.get("improvement", {}).get("trial_policy") == VERSION


def requested(doc):
    return (doc.get("autonomy",{}).get("trial_policy")==VERSION
            or doc.get("trial_policy")==VERSION or enabled(doc))


def continuation(doc, report, execute):
    if not execute:
        return "READ_ONLY"
    if report["verdict"] not in ("REVIEW", "FAILED"):
        return report["verdict"]
    if not report.get("submitted"):
        return "NO_SUBMISSION"
    if doc.get("environment_block"):
        return "ENVIRONMENT_BLOCK"
    if not doc.get("improvement"):
        return "NO_IMPROVEMENT_PLAN"
    if doc.get("revision", {}).get("authorized") is not True:
        return "NO_REVISION_GRANT"
    return "ENTER_CORRECTION"


def route(valid, best, bounds, history, config):
    """Only compare like-for-like trials. Distances are fractions of prior ranges."""
    names = sorted(best["residuals"])
    target = max(names, key=lambda k: abs(float(best["residuals"][k])))
    rows = []
    for trial in valid:
        if sorted(trial["residuals"]) != names:
            raise ValueError("incomparable trial metrics")
        y = [float(trial["residuals"][k]) for k in names]
        if not all(map(isfinite, y)):
            raise ValueError("nonfinite trial")
        rows.append(y)
    loss = [max(map(abs, y)) for y in rows]
    info = dict(version=VERSION, target=target, recent_loss=loss[-4:])
    if len(rows) < 3:
        return None, dict(info, route="baseline_design")
    recent = rows[-3:]
    span = max(max(a)-min(a) for a in zip(*recent))
    scale = max(1., *loss[-3:])
    stalled = min(loss[-2:]) >= min(loss[:-2]) * .995
    flat = span <= .005 * scale
    volatile = span >= .25 * scale
    info.update(relative_span=span/scale, stalled=stalled)
    if (local_pivot(config) and history[-1].get("axis")
            and history[-1].get("decision")=="REVERT"):
        return None, dict(info,route="review_definition",trigger="rejected_axis",
                          rejected_axis=history[-1]["axis"],
                          next_check="Restore incumbent and test a different supported axis")
    if not stalled:
        return None, dict(info, route="continue_improving")
    if flat and local_pivot(config):
        return None, dict(info, route="review_definition", trigger="flat_stalled",
                          next_check="Recheck saved scores and identify an independent source-backed response")
    center = best["point"]
    # A signed bracket on one comparable axis is more informative than a wide gap.
    if len(bounds)==1 and "property_case" not in bounds:
        from .assumption_search import propose
        key = next(iter(bounds))
        lo,hi = bounds[key]
        candidate,method = propose(bounds,valid,best)
        if candidate and method.startswith("bracket") and hi>lo:
            gap = min(abs(candidate[key]-r["point"][key]) for r in history)
            if gap > 0 and gap >= max(.0001*(hi-lo), float(config.get("resolution",{}).get(key,0))):
                return candidate,dict(info,route=method,axis=key,
                    prediction="Reduce absolute error of "+target,
                    falsifier="Bracket did not reduce error or lost an accepted metric")
    moves = []
    recent_axes = {k for k in bounds if len({r["point"][k] for r in valid[-3:]}) > 1}
    for k, (lo, hi) in sorted(bounds.items()):
        if k == "property_case" or hi <= lo:
            continue
        # Keep other inputs fixed, including categorical/material hypotheses.
        used = sorted({r["point"][k] for r in history
                       if all(r["point"][j] == v for j, v in center.items() if j != k)
                       and lo <= r["point"][k] <= hi})
        if flat and k in recent_axes:
            continue
        resolution = float(config.get("resolution", {}).get(k, 0))
        if not isfinite(resolution) or resolution < 0:
            raise ValueError("invalid resolution")
        for x in [lo, hi] + [(a+b)/2 for a,b in zip(used,used[1:])]:
            gap = min((abs(x-v) for v in used), default=hi-lo)
            if gap <= 0 or gap < max(resolution, .01*(hi-lo)):
                continue
            moves.append((k not in recent_axes, gap/(hi-lo), k, x))
    if not moves:
        return None, dict(info, route="review_definition",
                          next_check="Compare geometry, sections, units and averaging against saved fields")
    _, gap, key, x = max(moves)
    mode = "switch_axis" if flat else "isolate_response" if volatile else "cover_gap"
    return {**center, key:x}, dict(info, route=mode, axis=key, normalized_gap=gap,
        prediction="Reduce absolute normalized error of " + target,
        falsifier="No reduction or regression of a passing metric after verified reopen")


def control_plateau(history, controls):
    """Two distinct numerical changes after flow repair with negligible QoI response."""
    tail = history[-3:]
    if len(tail) < 3 or any(not t.get("residuals") for t in tail):
        return False
    numeric = {c["key"] for c in controls if c["role"] == "resolution"}
    for a,b in zip(tail,tail[1:]):
        if a["point"].keys() != b["point"].keys() or a["residuals"].keys()!=b["residuals"].keys():
            return False
        changed = {k for k in a["point"] if a["point"][k]!=b["point"][k]}
        if not changed or not changed <= numeric:
            return False
    for k in tail[0]["residuals"]:
        v = [float(t["residuals"][k]) for t in tail]
        if not all(map(isfinite,v)) or max(v)-min(v) > .005*max(1.,*map(abs,v)):
            return False
        if len({abs(x)<1 for x in v})>1:
            return False
    return True

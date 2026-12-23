"""Cost evidence for discovery on the retained COMSOL discretization."""

from . import science_workflow as wf
from .revision_assets import immutable


def comparable(doc, out, rows, reserve_ns):
    """Use the slowest verified observation at identical implementation settings.

    Physical inputs can differ. Only typed controls describe discretization,
    and the physical rebuilder separately forbids changing any of them.
    """
    controls = doc.get("controls", [])
    if not any(c.get("role") == "resolution" for c in controls):
        return None
    best = out.get("best")
    trials = out["history"]
    if not best or len(trials) != len(rows) or not rows:
        return None
    keys = [c["key"] for c in controls]
    if not all(k in best["point"] for k in keys):
        return None
    settings = {k: best["point"][k] for k in keys}
    samples = []
    for trial, row in zip(trials, rows):
        if row.get("input_sha256") != trial["asset"] or not all(k in trial["point"] for k in keys):
            return None
        if any(trial["point"][k] != v for k, v in settings.items()):
            continue
        start, finish = row.get("started_ns"), row.get("finished_ns")
        if (row.get("state") != "CLOSED" or row.get("exit_code") != 0
                or row.get("submissions") != 1 or row.get("active_at_close") != 0
                or trial["events"].get("reopen") != "VERIFIED"
                or type(start) is not int or type(finish) is not int or not 0 < start < finish):
            return None
        samples.append(dict(asset=trial["asset"], started_ns=start, finished_ns=finish,
                            elapsed_ns=finish-start))
    if not any(s["asset"] == best["asset"] for s in samples):
        return None
    return dict(anchor=best["asset"], settings=settings, samples=samples,
                reserve_ns=reserve_ns, estimated_ns=max(s["elapsed_ns"] for s in samples)+reserve_ns)


def select(folder, contract, doc, out, rows, reserve_ns, default, left, replay, execute):
    """Bind the selected estimate to this prefix. Never reprice old decisions."""
    prefix = [r["input_sha256"] for r in rows]
    path = folder / ("trial-cost-" + wf.digest([contract, prefix]) + ".json")
    recorded = path.exists()
    if not recorded and (replay or not execute or left > default):
        return default
    cost = comparable(doc, out, rows, reserve_ns)
    if not cost or cost["estimated_ns"] >= default:
        if recorded:
            raise ValueError("changed comparable trial history")
        return default
    if not recorded and left <= cost["estimated_ns"]:
        return default
    proof = dict(cost, contract=contract, history=prefix, original_ns=default,
                 deadline_ns=rows[0]["deadline_ns"])
    if recorded:
        if wf.read(path) != proof:
            raise ValueError("changed comparable trial cost")
    else:
        immutable(path, wf.encode(proof).encode())
    out["trial_basis"] = proof
    out["estimated_with_reserve_s"] = cost["estimated_ns"]/1e9
    return cost["estimated_ns"]

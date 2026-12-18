"""Route a stalled numerical trial away from parameter learning. No pass verdict."""
import hashlib
import json
import math
from pathlib import Path
from statistics import median


def trend(row, cap):
    """Compare continuity in two non-overlapping windows of the bound Fluent stream."""
    if cap < 100 or row.get("solver") != "fluent":
        return None
    try:
        raw = (Path(row["folder"]) / "iteration-output.json").read_bytes()
        sha = hashlib.sha256(raw).hexdigest()
        if row["returned"]["output_sha256"] != sha:
            return None
        data = json.loads(raw)
        if (data["operation"] != row["operation_id"] or
                data["deadline_ns"] != row["deadline_ns"] or
                data["input_sha256"] != row["input_sha256"] or
                data["folder"] != row["folder"] or data["source"] != "session-v1"):
            return None
        lines = [s.split() for s in data["lines"]]
        width = min(100, cap // 5)
        if len(lines) < cap or any(int(s[0]) != i for i,s in enumerate(lines[-cap:],1)):
            return None
        values = [float(s[1]) for s in lines[-cap:]]
        if not all(math.isfinite(v) and v > 0 for v in values):
            return None
        prior = median(values[cap//2-width:cap//2])
        tail = median(values[-width:])
        return dict(output_sha256=sha, width=width, middle=prior, tail=tail, ratio=tail/prior)
    except (OSError, ValueError, KeyError, TypeError, IndexError, AttributeError):
        return None


def redirect(row, trials, original_cap):
    if len(trials)<2 or not any("residuals" in t for t in trials):
        return None
    latest = trials[-1]
    if latest["events"]["termination"] != "LIMIT_UNCONFIRMED":
        return None
    cap = latest["iteration_cap"]
    result = trend(row,cap)
    if not result or result["ratio"] < .95:
        return None
    return dict(reason="stalled_continuity", excluded=latest["asset"],
                from_cap=cap, next_cap=original_cap, diagnostic=result)

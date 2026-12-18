"""Versioned offline route observations. No signer, clock writes or runtime permissions."""

import argparse
import json
from pathlib import Path

from .native_first import digest
from .review_authority import content_digest

SCHEMA = "connection-baseline/1"
PATH_FIELDS = (
    "host",
    "build",
    "api",
    "api_version",
    "route",
    "command",
    "cores",
    "mpi",
    "isolation",
    "executable_sha256",
    "code_sha256",
    "package_sha256",
)
STAGES = (
    "connection",
    "settings",
    "iterations",
    "solve_return",
    "save",
    "save_before_extract",
    "same_session_zero",
    "fresh_process_zero",
    "mesh_stop",
    "iteration_stop",
    "release",
)


def launch_digest(path):
    """Use exact host measurements. Unknowns are recordable but not portable."""
    if not isinstance(path, dict):
        return None
    for field in PATH_FIELDS:
        v = path.get(field)
        if field == "cores":
            if type(v) is not int or v <= 0:
                return None
        elif (
            not isinstance(v, str)
            or not v.strip()
            or v.strip().upper() in {"UNKNOWN", "NOT_RUN"}
            or field.endswith("_sha256")
            and not digest(v)
        ):
            return None
    return content_digest(path)


def paired_scope(normal, expiry):
    """Pair only distinct matched fixtures. A pair does not authorize a paper."""
    if normal.get("layer") != "fixture" or expiry.get("layer") != "fixture":
        return "UNPAIRED"
    launch = launch_digest(normal.get("path"))
    other = launch_digest(expiry.get("path"))
    if not launch or not other:
        return "INCOMPLETE_PATH"
    if launch != other:
        return "UNMATCHED_PATH"
    if not digest(normal.get("asset_sha256")) or normal["asset_sha256"] != expiry.get(
        "asset_sha256"
    ):
        return "UNMATCHED_MODEL"
    for key in ("job_id", "receipt_sha256"):
        values = [r.get(key) for r in (normal, expiry)]
        if not all(isinstance(v, str) and v.strip() for v in values) or values[0] == values[1]:
            return "UNPAIRED"
        if key == "receipt_sha256" and not all(map(digest, values)):
            return "UNPAIRED"
    if normal.get("kind") != "normal" or expiry.get("kind") != "expiry":
        return "UNPAIRED"
    if any(
        normal["stages"].get(k) != "OBSERVED"
        for k in ("iterations", "solve_return", "save", "release")
    ):
        return "INCOMPLETE_NORMAL"
    if expiry.get("exit_code") != 124 or expiry["stages"].get("release") != "OBSERVED":
        return "UNCONFIRMED_STOP"
    for phase, key in (("MESH", "mesh_stop"), ("ITERATION", "iteration_stop")):
        if expiry.get("load") == phase and expiry["stages"].get(key) == "OBSERVED":
            return key.upper() + "_ONLY"
    return "UNCONFIRMED_STOP"


def absolute_deadline(first_submission_ns):
    """Projection for the fixed four-hour batch only. Never substitute reconnect time."""
    if first_submission_ns is None:
        return None
    if type(first_submission_ns) is not int or first_submission_ns < 0:
        raise ValueError("original submission timestamp required")
    return first_submission_ns + 14400 * 10**9


def summarize(data):
    if data["schema"] != SCHEMA:
        raise ValueError("unsupported connection baseline")
    result = {
        "schema": SCHEMA,
        "revision": data.get("revision"),
        "paper_release": "NOT_GRANTED",
        "absolute_deadline_ns": absolute_deadline(data.get("first_native_submission_ns")),
        "native_execution_authorized": False,
        "execution_performed": False,
        "scientific_status": "NOT_RUN",
        "observations": [],
        "pairs": [],
    }
    seen = set()
    for r in data["records"]:
        if r["id"] in seen or r["layer"] not in {"history", "fixture", "paper"}:
            raise ValueError("invalid observation identity")
        seen.add(r["id"])
        states = r["stages"]
        if set(states) != set(STAGES) or set(states.values()) - {
            "OBSERVED",
            "UNKNOWN",
            "NOT_RUN",
            "PARTIAL",
        }:
            raise ValueError("explicit stage states required")
        for load, stage in (("MESH", "mesh_stop"), ("ITERATION", "iteration_stop")):
            if states[stage] == "OBSERVED" and (r["kind"] != "expiry" or r.get("load") != load):
                raise ValueError("stop phase mismatch")
        result["observations"].append(
            {
                "id": r["id"],
                "layer": r["layer"],
                "stages": states,
                "launch_sha256": launch_digest(r["path"]),
            }
        )
    rows = {r["id"]: r for r in data["records"] if r["layer"] == "fixture"}
    for a, b in data["pairs"]:
        result["pairs"].append({"normal": a, "expiry": b, "scope": paired_scope(rows[a], rows[b])})
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("snapshot", type=Path)
    data = json.loads(parser.parse_args().snapshot.read_text(encoding="utf-8-sig"))
    print(json.dumps(summarize(data), indent=2))


if __name__ == "__main__":
    main()

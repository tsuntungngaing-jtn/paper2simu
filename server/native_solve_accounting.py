"""Offline accounting projection for an independently reconciled native-solve history.

Never start a clock, authorize a solve, or release a claim. The caller must
authenticate inventory, event provenance, resource/operation identity, and
the immutable case contract outside this module. Do not use this projection
in lieu of a verified resource-side watchdog.
"""
from __future__ import annotations
import argparse
import json
import re
from pathlib import Path

NS = 1_000_000_000
HEX = re.compile(r"[0-9a-f]{64}")
FIELDS = frozenset({"case_id", "operation_id", "native_run_id", "interval_id",
                    "start_ns", "end_ns", "start_evidence_sha256", "end_evidence_sha256"})

def _ident(value):
    return isinstance(value, str) and bool(value.strip()) and len(value) <= 256

def _digest(value):
    return isinstance(value, str) and HEX.fullmatch(value) is not None

def _timestamp(value):
    return type(value) is int and value >= 0

def project(*, case_id, budget_seconds, intervals, inventory_complete):
    """Exact integer-nanosecond sum; unknown or ambiguous history blocks new work.

    Intervals cover only observed native solving, not process startup, queue,
    meshing, model loading or output saving. Each interval belongs to one
    physical case, including all endpoints, retries and provider switches.
    A repeated identical receipt is deduplicated; a conflicting copy fails.
    The current single-solver contract prohibits overlapping distinct intervals.
    """
    if not _ident(case_id) or type(budget_seconds) is not int or budget_seconds <= 0:
        raise ValueError("immutable case identity and positive integral budget required")
    if type(inventory_complete) is not bool or not isinstance(intervals, list):
        raise ValueError("explicit history coverage and interval list required")
    seen, runs, closed, open_ids = {}, {}, [], []
    for row in intervals:
        if not isinstance(row, dict) or set(row) not in (FIELDS, FIELDS | {'elapsed_mono_ns'}) or row["case_id"] != case_id:
            raise ValueError("exact interval fields for the same physical case required")
        if not all(_ident(row[k]) for k in ("operation_id","native_run_id","interval_id")):
            raise ValueError("original interval identity required")
        if not _timestamp(row["start_ns"]) or not _digest(row["start_evidence_sha256"]):
            raise ValueError("native solve start evidence required")
        end = row["end_ns"]
        if "elapsed_mono_ns" in row and (end is None or not _timestamp(row["elapsed_mono_ns"])):
            raise ValueError("verified closed monotonic interval required")
        if end is None:
            if row["end_evidence_sha256"] is not None:
                raise ValueError("unsettled interval must not assert terminal evidence")
        elif not _timestamp(end) or end < row["start_ns"] or not _digest(row["end_evidence_sha256"]):
            raise ValueError("verified end evidence and nonnegative interval required")
        key = (row["native_run_id"], row["interval_id"])
        if key in seen:
            if seen[key] != row:
                raise ValueError("conflicting copies of original interval")
            continue
        if runs.setdefault(row["native_run_id"], row["operation_id"]) != row["operation_id"]:
            raise ValueError("native run aliased to another operation")
        seen[key] = row
        if end is None:
            open_ids.append(list(key))
        else:
            closed.append((row["start_ns"], end, row.get("elapsed_mono_ns", end-row["start_ns"])))
    closed.sort()
    if any(a[1] > b[0] for a,b in zip(closed,closed[1:])):
        raise ValueError("overlapping native solve intervals require reconciliation")
    # An unresolved run is never treated as stopped by timeout or disconnect.
    # Only settled durations are included in the lower bound.
    elapsed = sum(duration for _, _, duration in closed)
    budget_ns = budget_seconds * NS
    settled = inventory_complete and not open_ids
    remaining = max(0,budget_ns-elapsed)
    return {"schema":"native-solve-accounting/1", "case_id":case_id,
            "budget_ns":budget_ns,"verified_elapsed_ns":elapsed,
            "remaining_upper_bound_ns":remaining,
            "remaining_settled_ns":remaining if settled else None,
            "unsettled_intervals":open_ids,"unique_intervals":len(seen),
            "duplicate_receipts":len(intervals)-len(seen),
            "overrun_ns":max(0,elapsed-budget_ns),
            "state":("EXHAUSTED" if elapsed>=budget_ns else
                     "SETTLED_CANDIDATE" if settled else "HOLD_UNSETTLED_HISTORY"),
            "native_execution_authorized":False,"hard_stop_verified":False,
            "production_enforcement":"NOT_RUN"}

def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("input",type=Path)
    args=parser.parse_args()
    print(json.dumps(project(**json.loads(args.input.read_text(encoding="utf-8"))),indent=2))

if __name__=="__main__":
    main()

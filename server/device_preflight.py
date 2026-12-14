"""Offline pre-submission report. No grants, live calls, ledger or dashboard writes."""
import argparse
import json
from pathlib import Path
from .execution_continuity import plan_continuity

LICENSE = {
    "commercial_entitlement": "LICENSE_VERIFIED",
    "native_denial": "LICENSE_DENIED",
    "suspect_configuration": "LICENSE_CONFIGURATION_SUSPECT",
    "unknown": "LICENSE_UNVERIFIED",
}


def project(record):
    """Report one device observation and only its known unsubmitted backlog."""
    ids = record["pending_ids"]
    if (not isinstance(ids, list) or any(not isinstance(i, str) or not i.strip()
                                        or i != i.strip() for i in ids)
            or len(set(ids)) != len(ids)):
        raise ValueError("unique pending IDs required")
    if record.get("submission_state") != "VERIFIED_NOT_SUBMITTED":
        raise ValueError("reconcile uncertain submissions with original ledger first")
    for key in ("device", "evidence_ref"):
        if not isinstance(record.get(key), str) or not record[key].strip():
            raise ValueError(key + " required")
    kind = record.get("license_observation", "unknown")
    if kind not in LICENSE:
        raise ValueError("unknown license observation kind")
    state = LICENSE[kind]
    start = record["solver_state"]
    if start not in ("SOLVER_NOT_STARTED", "SOLVER_START_FAILED"):
        raise ValueError("only known pre-submission states supported")
    error = record.get("native_error_ref")
    if (kind == "native_denial" or start == "SOLVER_START_FAILED") and (
            not isinstance(error, str) or not error.strip()):
        raise ValueError("native error reference required")
    plan = None
    if "request" in record:
        request = record["request"]
        if request.get("solver") != "comsol" or request.get("original_job_state") != record["submission_state"]:
            raise ValueError("conflicting provider or job state")
        plan = plan_continuity(request)
    blockers = []
    if state != "LICENSE_VERIFIED":
        blockers.append(state)
    if start == "SOLVER_START_FAILED":
        blockers.append(start)
    if not plan or plan["status"] != "CANDIDATE":
        blockers.append(plan["reason"] if plan else "ROUTE_UNASSESSED")
    return dict(schema="device-preflight/1", device=record["device"],
                evidence_ref=record["evidence_ref"], native_error_ref=record.get("native_error_ref"),
                evidence_verified_by_tool=False, license_state=state, solver_state=start,
                device_blockers=blockers, route_diagnostic=plan,
                next_action="HOLD_NATIVE" if blockers else "RECHECK_LIVE_ADMISSION",
                independent_work=["SOURCE_READING", "PARAMETER_EXTRACTION", "CASE_FREEZE"],
                pending=[dict(id=i, state="PENDING", scientific_status="NOT_RUN") for i in ids],
                submission_delta=0, scientific_failure_delta=0, execution_performed=False,
                native_execution_authorized=False)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("input", type=Path)
    print(json.dumps(project(json.loads(parser.parse_args().input.read_text(encoding="utf-8-sig"))),
                     ensure_ascii=False, indent=2))

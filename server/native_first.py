"""Offline native-first candidate selector. No launch, attach, or authorization.

Inputs are reported observations, not authenticated receipts. The admitted
A04 host must independently verify method evidence, ownership, journal,
clock, fencing and permission immediately before any native action.
"""
from __future__ import annotations

import argparse
import json
import math
import re
from pathlib import Path

ROUTES = {
    "fluent": ("fluent_saved_solution", "fluent_journal_batch", "fluent_pyfluent", "fluent_mcp"),
    "comsol": ("comsol_saved_solution", "comsol_java_api", "comsol_batch", "comsol_java_mph", "comsol_mcp"),
}
SUPPORTED = {
    "saved_solution": {"readback"},
    "journal_batch": {"replay", "solve"},
    "batch": {"replay", "solve"},
    "pyfluent": {"readback", "replay", "solve", "build", "inspect"},
    "java_api": {"build", "inspect", "readback", "solve"},
    "java_mph": {"readback", "replay", "solve", "build", "inspect"},
    "mcp": {"readback", "replay", "solve", "build", "inspect"},
}
HEX = re.compile(r"[0-9a-f]{64}")
IDENTITY_FIELDS = ("input_sha256", "recipe_sha256", "solution_sha256", "extraction_sha256")


def digest(value):
    return isinstance(value, str) and HEX.fullmatch(value) is not None


def matching_fluent_stop(route, cap, model_sha256=None, *, round_launch=False):
    """Compare host-bound observations. Only the enrolled authority verifies evidence."""
    stop = cap.get("stop_receipt")
    if (round_launch and route == "fluent_pyfluent" and isinstance(stop, dict)
            and stop.get("coverage") == "SAME_HOST_BUILD_API_JOB"):
        # Reuse the verified launch only. The current case remains bound separately.
        import socket
        path = cap.get("launch")
        if (not isinstance(path, dict) or path.get("host") != socket.gethostname()
                or path.get("build") != "23.1.0.10208" or path.get("api") != "PyFluent 0.37.0"
                or path.get("cores") != 1 or path.get("ui") != "hidden_gui"
                or path.get("precision") != "double" or path.get("isolation") != "Windows Job Object"
                or path.get("start_watchdog") is not False or not digest(model_sha256)):
            return False
        from .review_authority import content_digest
        if content_digest(path) != cap.get("launch_sha256"):
            return False
        model_sha256 = None
    return (cap.get("route") == route and digest(cap.get("launch_sha256"))
            and isinstance(stop, dict) and stop.get("route") == route
            and stop.get("launch_sha256") == cap["launch_sha256"]
            and (model_sha256 is None or (digest(model_sha256) and stop.get("model_sha256")==model_sha256))
            and stop.get("workload") == "ACTIVE_SOLVE"
            and digest(stop.get("evidence_sha256")))


def matching_history(expected, observed):
    """Exact artifact identity only; does not certify physical correctness."""
    return (isinstance(expected, dict) and isinstance(observed, dict)
            and all(digest(expected.get(k)) and expected[k] == observed.get(k)
                    for k in IDENTITY_FIELDS)
            and isinstance(expected.get("solver_build"), str)
            and bool(expected["solver_build"].strip())
            and expected["solver_build"] == observed.get("solver_build"))


def plan_route(request):
    if not isinstance(request, dict):
        raise ValueError("request must be an object")
    solver, operation = request.get("solver"), request.get("operation")
    if solver not in ROUTES or operation not in {"readback", "replay", "solve", "build", "inspect"}:
        raise ValueError("explicit supported solver and operation required")
    result = {"schema": "native-first/0.6.6", "solver": solver,
              "operation": operation, "route": None, "status": "BLOCKED",
              "reason": None, "rejections": [], "native_execution_authorized": False,
              "execution_performed": False, "scientific_status": "NOT_RUN"}
    def blocked(reason):
        return dict(result, reason=reason)
    if request.get("license_observation") in ("source_conflict", "suspect_configuration", "native_denial"):
        return blocked("LICENSE_INCIDENT_UNRESOLVED")
    if request.get("original_job_state") not in {"VERIFIED_IDLE", "VERIFIED_NOT_SUBMITTED", "VERIFIED_TERMINAL_RELEASED"}:
        return blocked("ORIGINAL_JOB_UNRESOLVED")
    if request.get("independent_veto") is not False:
        return blocked("VETO_OR_UNKNOWN")
    profile = request.get("execution_profile", "STRICT_MULTI_AGENT")
    if profile not in {"STRICT_MULTI_AGENT","BASELINE_SINGLE_WRITER"}:
        return blocked("TASK_PROFILE_UNRESOLVED")
    baseline = profile == "BASELINE_SINGLE_WRITER"
    if baseline:
        # A route preference is not authority. Require the explicitly
        # approved baseline and actual compatible single-writer endpoint;
        # do not convert a strict task or an unresolved review to baseline.
        if (request.get("profile_authorization")!="VERIFIED" or request.get("strict_required") is not False
                or request.get("strict_runtime") is not False or request.get("writer")!="SINGLE_EXECUTOR"
                or request.get("writer_isolation")!="VERIFIED_SINGLE_WRITER"
                or request.get("task_open") is not True or request.get("human_hold") is not False
                or (operation in {"build","solve","replay"} and request.get("resource_admission")!="VERIFIED")
                or request.get("review_requirement") not in {"ADVISORY","INDEPENDENT_REQUIRED"}
                or (operation in {"build","solve","replay"} and request.get("review_requirement")=="INDEPENDENT_REQUIRED"
                    and request.get("independent_review")!="VERIFIED")
                or request.get("execution_mode") not in {"UNATTENDED","SUPERVISED","HUMAN_REQUIRED"}
                or (operation in {"build","solve","replay"} and request.get("execution_mode")=="HUMAN_REQUIRED"
                    and request.get("human_review")!="VERIFIED")):
            return blocked("BASELINE_SCOPE_OR_WRITER_UNVERIFIED")
    elif request.get("writer") != "A04":
        return blocked("EXCLUSIVE_WRITER_REQUIRED")
    # Strict retains its previous gate. In the explicitly approved
    # baseline, non-solve build/readback/inspect can progress while actual
    # solve-time enforcement is being prepared. A closed task or resource
    # denial is never bypassed. A new solve still needs the original clock.
    if not baseline or operation in {"solve","replay"}:
        if request.get("clock_phase") != "OPEN":
            return blocked("CASE_CLOCK_NOT_OPEN")
        remaining = request.get("remaining_seconds")
        if type(remaining) not in (int, float) or not math.isfinite(remaining) or remaining <= 0:
            return blocked("CASE_BUDGET_EXHAUSTED_OR_UNKNOWN")
    hard = request.get("require_hard_deadline")
    if type(hard) is not bool:
        return blocked("DEADLINE_REQUIREMENT_UNKNOWN")
    mode = request.get('budget_mode', 'WALL_CLOCK')
    if mode not in {'WALL_CLOCK', 'NATIVE_SOLVE_TIME'}:
        return blocked('BUDGET_MODE_UNKNOWN')
    routes = request.get("routes")
    if not isinstance(routes, dict) or set(routes) - set(ROUTES[solver]):
        raise ValueError("route inventory must be scoped to selected solver")
    prior = request.get("previous_route")
    if prior is not None:
        if prior not in ROUTES[solver]:
            raise ValueError("previous route belongs to another solver")
        if request.get("switch_review") != "VERIFIED":
            return blocked("ROUTE_SWITCH_REVIEW_REQUIRED")
    editable = request.get("require_editable_mph", False)
    if type(editable) is not bool or (editable and solver != "comsol"):
        raise ValueError("require_editable_mph is a COMSOL boolean")
    for route in ROUTES[solver]:
        family = route[len(solver)+1:]
        if operation not in SUPPORTED[family]:
            continue
        if route == prior:
            continue
        cap = routes.get(route, {})
        if not isinstance(cap, dict):
            result["rejections"].append({"route": route, "reason": "INVALID_CAPABILITY_RECORD"})
            continue
        if cap.get("state") != "VERIFIED" or not digest(cap.get("evidence_sha256")):
            result["rejections"].append({"route": route, "reason": "CAPABILITY_UNVERIFIED"})
            continue
        if not isinstance(cap.get("operations"), list) or operation not in cap["operations"]:
            result["rejections"].append({"route": route, "reason": "OPERATION_UNVERIFIED"})
            continue
        # A JVM or a compiler alone is not an enrolled native provider.
        if family == "java_api" and not digest(cap.get("host_binding_sha256")):
            result["rejections"].append({"route": route, "reason": "JAVA_HOST_UNVERIFIED"})
            continue
        if family == "java_api" and operation == "solve" and not digest(cap.get("lifecycle_sha256")):
            result["rejections"].append({"route": route, "reason": "JAVA_LIFECYCLE_UNVERIFIED"})
            continue
        if editable and operation == "build" and not digest(cap.get("editable_tree_sha256")):
            result["rejections"].append({"route": route, "reason": "EDITABLE_TREE_UNVERIFIED"})
            continue
        if family == "saved_solution" and (request.get("allow_reuse") is not True
                or not matching_history(request.get("expected_history"), request.get("observed_history"))):
            result["rejections"].append({"route": route, "reason": "HISTORY_IDENTITY_OR_REUSE_UNVERIFIED"})
            continue
        if mode == 'NATIVE_SOLVE_TIME' and operation in {'solve','replay'} and cap.get('native_solve_clock') != 'VERIFIED_PERSISTENT_PHASE_STOP':
            result['rejections'].append({'route':route,'reason':'NATIVE_SOLVE_CLOCK_UNVERIFIED'})
            continue
        if hard and operation in {"solve", "replay"} and cap.get("hard_deadline") != "VERIFIED_ISOLATED":
            result["rejections"].append({"route": route, "reason": "HARD_DEADLINE_UNVERIFIED"})
            continue
        if solver == "fluent" and hard and operation in {"solve", "replay"}:
            if not matching_fluent_stop(route, cap, request.get("model_sha256"),
                                        round_launch=operation == "solve" and request.get("current_round") == 1):
                result["rejections"].append({"route":route, "reason":"FLUENT_STOP_PATH_UNVERIFIED"})
                continue
            result["launch_sha256"] = cap["launch_sha256"]
        return dict(result, route=route, status="CANDIDATE",
                    reason="MCP_FALLBACK" if family == "mcp" else "NATIVE_FIRST")
    return blocked("NO_ELIGIBLE_ROUTE")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("input", type=Path)
    args = parser.parse_args()
    print(json.dumps(plan_route(json.loads(args.input.read_text(encoding="utf-8"))), indent=2))


if __name__ == "__main__":
    main()

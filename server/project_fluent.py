"""Project-local strict Fluent host. Evidence is data, never a grant or code."""
from importlib import metadata
import json
from pathlib import Path
import socket
import sys

from . import __version__
from .fluent_round import validate_input
from .native_execution_bridge import NativeExecutionBridge
from .review_authority import content_digest

NAME = "project-fluent"


def inventory(entries):
    names = sorted(h.name for h in entries)
    try:
        api = metadata.version("ansys-fluent-core")
    except metadata.PackageNotFoundError:
        api = None
    return dict(project_host=NAME, installed_hosts=names, interpreter=sys.executable,
                root=str(Path(__file__).resolve().parents[1]), version=__version__,
                computer=socket.gethostname(), pyfluent=api,
                discovery="INSTALLED_HOSTS_VISIBLE" if names else "NO_INSTALLED_HOSTS_IN_THIS_INTERPRETER",
                grant="NOT_CHECKED", execution_performed=False)


def project_input(plan, output_root=None):
    """Project route is the reviewed duct. Generic adapters retain their own profile."""
    from .duct231 import PROFILE
    if plan.get("profile") != PROFILE:
        raise ValueError("CURRENT_ROUND_MISMATCH")
    return validate_input(plan, output_root)


def prepare(operation_id, handoff):
    """Local input inspection only. Never load a host plugin or open a ledger."""
    report = json.loads(Path(handoff).read_text(encoding="utf-8-sig"))
    plan = report["current_round"]
    path = report["launch_candidate"]
    if operation_id != report["operation_id"] or operation_id != plan["operation_id"]:
        raise ValueError("OPERATION_MISMATCH")
    if path["host"] != socket.gethostname():
        raise ValueError("WRONG_COMPUTER")
    case = project_input(plan)
    if case.stat().st_size != report["case_bytes_reported"]:
        raise ValueError("CURRENT_CASE_MISMATCH")
    return dict(host=NAME, operation_id=operation_id, stage="PREPARED_INPUT_ONLY",
                case_sha256=plan["case_sha256"], plan_digest=content_digest(plan),
                launch_candidate_sha256=content_digest(path),
                grant="NOT_CHECKED", native_execution_authorized=False, execution_performed=False)


def load(operation_id, resource):
    """Resource supplies existing authority, original clock and live phase observers."""
    if resource is None:
        raise PermissionError("A04_RESOURCE_AND_GRANT_UNAVAILABLE")
    ctx = resource(operation_id)
    if not isinstance(ctx, dict):
        raise PermissionError("ORIGINAL_OPERATION_UNAVAILABLE")
    scope = ctx["scope"]
    plan = ctx["current_round"]
    if scope["operation_id"] != operation_id or plan["operation_id"] != operation_id:
        raise PermissionError("OPERATION_MISMATCH")
    if (scope["solver"], scope["route"], scope["operation"]) != ("fluent","fluent_pyfluent","solve"):
        raise PermissionError("ROUTE_MISMATCH")
    cap = ctx["capability_receipt"]
    if cap["launch"]["host"] != socket.gethostname():
        raise PermissionError("WRONG_COMPUTER")
    bridge = ctx.get("bridge")
    if bridge is None:
        # Direct resource API: reuse the original objects, never create a clock or grant.
        def unbound(*args):
            raise RuntimeError("no job bound yet")
        bridge = NativeExecutionBridge(runtime=ctx["runtime"], clock=ctx["clock"],
            authority=ctx["authority"], observe_peer=ctx["observe_peer"],
            observe_phase=ctx["observe_phase"], owned_stop=unbound, verify_terminal=unbound)
    if (not isinstance(bridge, NativeExecutionBridge) or bridge.observe_baseline is not None
            or getattr(bridge.runtime,"require_a04_gate",None) is not True):
        raise PermissionError("ORIGINAL_STRICT_A04_REQUIRED")
    # Enforce the original live grant even on a repeated request. reserve checks it again.
    bridge._write_gate(scope)
    contract, previous = bridge.clock.attempt(operation_id)
    if (contract["resource_id"],contract["case_id"]) != (scope["resource_id"],scope["case_id"]):
        raise PermissionError("ORIGINAL_CLOCK_MISMATCH")
    if previous:
        raise PermissionError("ORIGINAL_OPERATION_EXISTS_RECONCILE_ONLY")
    project_input(plan, scope["output_root"])
    return dict(bridge=bridge, scope=scope, current_round=plan,
                native_run_id=ctx["native_run_id"], capability_receipt=cap)


def dispatch(operation_id, resource):
    from .fluent_round import execute_round
    context = load(operation_id, resource)
    return execute_round(**context)

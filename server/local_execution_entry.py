"""Local fixed-action discovery and request: metadata is not authorization.

The Agent's computer is the execution host. This module does not select remote
hosts, enroll tasks, change permissions, or create state. Only the existing
fixed advisory action can be requested here; strict UA must use its own
authenticated composition. Absence in one lookup is not proof of FIRST.
"""
import re
import socket
from pathlib import Path


STRICT_COMPONENTS = (
    "ua_host_entry", "ua_case_cycle", "ua_commissioning_authority",
    "ua_live_authority", "ua_native_review", "ua_production_host",
    "ua_role_service", "pc10_host_primitives", "acceptance_contract",
)


def package_entry_inventory():
    """Report source presence at this loaded package, not live availability."""
    root = Path(__file__).resolve().parent
    profiles = {}
    for profile, modules in (("BASELINE_SINGLE_WRITER", ("pc10_native_entry",)),
                             ("STRICT_MULTI_AGENT", STRICT_COMPONENTS)):
        missing = [name for name in modules if not (root / (name + ".py")).is_file()]
        profiles[profile] = {"status": "MISSING_COMPONENTS" if missing else "PRESENT_UNVERIFIED",
                             "missing_modules": missing}
    return {"execution_host": socket.gethostname(), "scope": "LOCAL_PACKAGE_ONLY",
            "profiles": profiles, "native_execution_authorized": False}


def _unsigned(value):
    if type(value) is int and -(1 << 31) <= value < (1 << 32):
        return value & 0xffffffff
    return None


def _failure(exc, stage):
    outer = _unsigned(getattr(exc, "hresult", None))
    info = getattr(exc, "excepinfo", None)
    inner = _unsigned(info[5]) if isinstance(info, (tuple, list)) and len(info) == 6 else None
    # Only IDispatch's exception envelope delegates to EXCEPINFO.scode.
    effective = inner if outer == 0x80020009 and inner is not None else outer
    if stage in {"run", "instance"}:
        # A missing path after Run is not proof the operation never started.
        status = "ACCESS_DENIED" if stage == "run" and effective == 0x80070005 else "REQUEST_UNCONFIRMED"
    elif effective == 0x80070005:
        status = "ACCESS_DENIED"
    elif stage in {"folder", "task"} and effective in {0x80070002, 0x80070003}:
        status = "NOT_FOUND_IN_QUERIED_SCOPE"
    elif effective in {0x800706BA, 0x80010108}:
        status = "UNREACHABLE"
    elif effective == 0x80040154 and stage == "dispatch":
        status = "BACKEND_UNAVAILABLE"
    else:
        status = "UNKNOWN"
    return {"status": status, "stage": stage,
            "outer_hresult": None if outer is None else f"0x{outer:08X}",
            "inner_hresult": None if inner is None else f"0x{inner:08X}",
            "effective_hresult": None if effective is None else f"0x{effective:08X}"}


def _lookup(policy_sha256):
    if not isinstance(policy_sha256, str) or not re.fullmatch("[0-9a-f]{64}", policy_sha256):
        raise PermissionError("exact registered policy SHA-256 required")
    report = {"execution_host": socket.gethostname(), "profile": "BASELINE_SINGLE_WRITER",
              "policy_sha256": policy_sha256, "folder": r"\Paper2Simu",
              "task_name": "run-" + policy_sha256, "native_execution": "UNVERIFIED",
              "task_origin": "UNKNOWN"}
    try:
        import win32com.client
        import pywintypes
    except ImportError as exc:
        return dict(report, status="BACKEND_UNAVAILABLE", stage="import",
                    error_type=type(exc).__name__), None, None, exc
    stage = "dispatch"
    try:
        scheduler = win32com.client.Dispatch("Schedule.Service")
        stage = "connect"
        scheduler.Connect()
        stage = "folder"
        folder = scheduler.GetFolder(report["folder"])
        stage = "task"
        task = folder.GetTask(report["task_name"])
    except pywintypes.com_error as exc:
        return dict(report, **_failure(exc, stage)), None, pywintypes.com_error, exc
    return dict(report, status="FOUND_UNVERIFIED", stage="task"), task, pywintypes.com_error, None


def discover_fixed_action(policy_sha256):
    """Only read the exact local scheduler locator; do not call Run."""
    report, _, _, _ = _lookup(policy_sha256)
    return report


def _raise_report(report, cause):
    status = report["status"]
    code = report.get("effective_hresult")
    detail = f" ({report['stage']}; HRESULT {code})" if code else f" ({report['stage']})"
    if status == "ACCESS_DENIED":
        exc = PermissionError("fixed action access denied by Task Scheduler" + detail)
    elif status == "NOT_FOUND_IN_QUERIED_SCOPE":
        exc = FileNotFoundError("original fixed action not found in queried scope" + detail)
    else:
        exc = RuntimeError("fixed action request unconfirmed" + detail +
                           "; inspect original task and operation before retrying")
    exc.entry_discovery = report
    raise exc from cause


def request_fixed_action(policy_sha256):
    """Resolve and request the SAME object once; no fallback or auto-registration."""
    report, task, error_type, cause = _lookup(policy_sha256)
    if task is None:
        _raise_report(report, cause)
    stage = "run"
    try:
        instance = task.Run(None)
        stage = "instance"
        instance_id = str(instance.InstanceGuid)
    except error_type as exc:
        _raise_report(dict(report, **_failure(exc, stage)), exc)
    return {"status": "REGISTERED_ACTION_REQUESTED", "instance": instance_id,
            "policy_sha256": policy_sha256, "native_execution": "UNVERIFIED"}

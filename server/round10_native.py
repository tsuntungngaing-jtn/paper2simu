"""Route-specific observation, not native admission or execution."""
from . import isolated_batch

def isolated_capabilities(runtime):
    result = {"run_mode": "isolated_batch", "state": "NOT_RUN",
              "runtime_id": runtime.runtime_id, "native_execution_authorized": False,
              "running_stop": "UNKNOWN", "deadline_enforcement": "UNKNOWN",
              "native_stop_verification": "UNKNOWN"}
    if not runtime.isolated_enabled or not runtime.executor_id:
        return dict(result, state="BLOCKED_OPERATOR_OPT_IN")
    try:
        isolated_batch.platform_check()
        executable = isolated_batch.batch_executable()
    except Exception as exc:
        return dict(result, state="BLOCKED_PLATFORM_OR_INSTALLATION",
                    error_type=type(exc).__name__)
    return dict(result, state="PLATFORM_PREFLIGHT_ONLY",
                batch_executable=str(executable),
                native_validation="NOT_RUN")

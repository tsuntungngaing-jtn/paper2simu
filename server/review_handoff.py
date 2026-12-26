"""Advisory handoff for direct workflow consumers. Never authorizes a release."""
import time

from .trial_policy import continuation

PARENT_KEYS = ("paper", "case_id", "operation_id", "solver", "input_sha256",
               "science_snapshot_sha256", "job_root_pid", "job_created",
               "first_submit_ns", "deadline_ns", "watch_end_tick", "terminal_sha256")


def review(doc, report, row, execute):
    entry = continuation(doc, report, execute)
    result = dict(entry=entry, native_state=report["native_state"],
                  verdict=report["verdict"], execution_authorized=False)
    events = report["native_events"]
    result["termination"] = events["termination"]
    failed = [key for key, metric in report["metrics"].items() if metric["status"] == "FAIL"]
    result["failed_metrics"] = failed
    if not execute or report["verdict"] != "REVIEW" or not report["submitted"]:
        return dict(result, action=entry)
    if (row.get("state") != "CLOSED" or row.get("submissions") != 1
            or row.get("exit_code") != 0 or row.get("active_at_close") != 0):
        return dict(result, action="RECONCILE_PARENT")
    # A successful parent and an independent stop drill are different processes.
    result["stop_drill"] = "NOT_CHECKED"
    if row["solver"] == "fluent" and events["termination"] != "CONVERGED":
        return dict(result, action="DIAGNOSE_CONVERGENCE")
    if entry != "ENTER_CORRECTION":
        return dict(result, action=entry)
    from .numerical_verification import supported
    if (not failed and supported(report)) or any(v["status"] not in ("PASS","FAIL") for v in report["metrics"].values()):
        return dict(result, action="DIAGNOSE_READBACK")
    if not all(row.get(k) for k in PARENT_KEYS):
        return dict(result, action="UNBOUND_PARENT")
    result["parent"] = {key: row[key] for key in PARENT_KEYS}
    # A host-specific profile may bind the original executor. Never infer a new one.
    if row.get("s09_profile"):
        result["parent"]["s09_profile"] = row["s09_profile"]
    if (row["deadline_ns"] - row["first_submit_ns"] != 14400 * 10**9
            or report["deadline_ns"] != row["deadline_ns"]):
        return dict(result, action="CLOCK_MISMATCH")
    if time.time_ns() >= row["deadline_ns"] or time.perf_counter_ns() >= row["watch_end_tick"]:
        return dict(result, action="EXPIRED")
    if (report.get("queue") and report["queue"][0].get("read_only")
            or doc["improvement"].get("max_revisions") == 0):
        return dict(result, action="DIAGNOSE_ONLY")
    axes = sorted(report.get("binding", {}).get("adjustable", {}))
    cfg = doc["improvement"]
    discover = (cfg.get("trial_policy") == "response-v1" and cfg.get("research_agent") is not False
                and cfg.get("pivot_strategy") == "physics-discovery-v1")
    if not axes and not (discover or doc.get("controls") or doc["improvement"].get("corrections")
                         or report.get("binding", {}).get("repair_source")):
        return dict(result, action="NO_BOUND_TRIAL")
    return dict(result, action="REVIEW_TRIAL", frozen_axes=axes, next_required=[
        "evidence", "bounded change", "prediction", "falsifier", "remaining budget",
        "original executor", "independent stop evidence", "independent reopen", "keep or revert"])

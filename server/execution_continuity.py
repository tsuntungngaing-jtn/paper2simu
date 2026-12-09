"""Execution profile selection, not resource permission or a native executor.

Keep the previously authorized single-writer workflow usable. Strict
resource isolation is never downgraded on a fault. All inputs are host
observations/declarations; the selected existing provider still enforces
its original live admission. This module does not modify environment,
credentials, clocks, historical records, or execute a solver.
"""
from .native_first import plan_route, ua_contract_blocker

BASELINE = "BASELINE_SINGLE_WRITER"
STRICT = "STRICT_MULTI_AGENT"
MODES = {"UNATTENDED", "SUPERVISED", "HUMAN_REQUIRED"}
MUTATIONS = {"build", "solve", "replay"}
READS = {"inspect", "readback"}

def plan_continuity(request):
    """Return a bounded next-action candidate or the precise blocker.

    A baseline approval is an explicit task choice, not a fallback from a
    missing mandatory grant. Review service readiness is relevant only
    when required by the selected task/endpoint. Never infer an approved
    route from an old successful run or from offline fixture status.
    """
    if not isinstance(request, dict):
        raise ValueError("task request object required")
    profile = request.get("execution_profile")
    mode = request.get("execution_mode")
    op = request.get("operation")
    result = {"schema":"execution-continuity/1", "execution_profile":profile,
              "execution_mode":mode, "operation":op, "status":"BLOCKED",
              "route":None, "reason":None, "next_action":None,
              "native_execution_authorized":False, "execution_performed":False,
              "scientific_status":"NOT_RUN"}
    def hold(reason, action):
        return dict(result, reason=reason, next_action=action)
    if op not in MUTATIONS | READS:
        raise ValueError("explicit supported operation required")
    ua_blocker = ua_contract_blocker(request)
    if ua_blocker:
        return hold(ua_blocker, "verify actual strict scope and independent AI reviews; no baseline fallback")
    if profile not in {BASELINE, STRICT} or mode not in MODES:
        return hold("TASK_PROFILE_UNRESOLVED","read frozen task authorization; do not silently change profile")
    if request.get("profile_authorization") != "VERIFIED":
        return hold("TASK_PROFILE_UNAPPROVED","verify existing scoped task authorization or obtain explicit revised choice")
    if request.get("human_hold") is not False:
        return hold("OPERATOR_HOLD_OR_UNKNOWN","check actual hold state; do not override")
    if request.get("original_job_state") not in {"VERIFIED_IDLE","VERIFIED_NOT_SUBMITTED","VERIFIED_TERMINAL_RELEASED"}:
        return hold("ORIGINAL_JOB_UNRESOLVED","observe original job and reconcile; no replacement operation")
    if request.get("independent_veto") is not False:
        return hold("VETO_OR_UNKNOWN","retain veto; obtain fresh evidence and required clearance")
    if request.get("task_open") is not True:
        return hold("TASK_CLOSED_OR_UNKNOWN","inspect original task cutoff and authorization")
    if op in MUTATIONS and request.get("resource_admission") != "VERIFIED":
        return hold("RESOURCE_ADMISSION_UNRESOLVED","query actual provider and original resource/history; no alternate-root bypass")
    if profile == BASELINE:
        # Existing strict jobs/configs remain strict, even if the UI or
        # reviewer service is broken. Only an explicitly approved task
        # with an actually compatible existing endpoint can use this lane.
        if request.get("strict_required") is not False or request.get("strict_runtime") is not False:
            return hold("STRICT_REQUIREMENT_PRESENT_OR_UNKNOWN","retain strict lane; do not disable gate")
        if request.get("writer") != "SINGLE_EXECUTOR":
            return hold("SINGLE_EXECUTOR_REQUIRED","bind actual authorized sole executor")
        if request.get("writer_isolation") != "VERIFIED_SINGLE_WRITER":
            return hold("WRITER_OWNERSHIP_UNVERIFIED","verify actual endpoint and exclusive writer; no concurrent native editing")
    else:
        if request.get("writer") != "A04":
            return hold("EXCLUSIVE_A04_REQUIRED","bind actual A04 native executor")
        if op in MUTATIONS and request.get("strict_admission") != "VERIFIED":
            return hold("STRICT_ADMISSION_UNVERIFIED","verify enrolled A04, actual review authority and resource receipt")
    if mode == "HUMAN_REQUIRED" and op in MUTATIONS and request.get("human_review") != "VERIFIED":
        return hold("MANDATORY_HUMAN_REVIEW_MISSING","obtain the task-required decision")
    # Optional UI health is intentionally irrelevant. Required independent
    # review is not optional, and a veto cannot be bypassed in any profile.
    review = request.get("review_requirement")
    if review not in {"ADVISORY","INDEPENDENT_REQUIRED"}:
        return hold("REVIEW_REQUIREMENT_UNKNOWN","read approved task review contract")
    if op in MUTATIONS and (review == "INDEPENDENT_REQUIRED" or profile == STRICT) and request.get("independent_review") != "VERIFIED":
        return hold("INDEPENDENT_REVIEW_MISSING","dispatch real required reviewer or retain the affected block")
    # Native-first validates route capabilities, old job, budget and hard
    # deadline. It accepts the baseline sole executor only through this
    # explicitly scoped profile. Non-solve baseline work is handled
    # separately by the route planner; no fabricated remaining budget.
    route = plan_route(request)
    if route["status"] != "CANDIDATE":
        return dict(result, reason=route["reason"], next_action="inspect the named route/clock capability; continue independent authorized work",
                    rejections=route["rejections"])
    return dict(result, status="CANDIDATE",route=route["route"],reason=route["reason"],
                next_action="recheck live original provider admission; execute only the approved operation through that existing route",
                review_status=("INDEPENDENT_REVIEW_REPORTED" if request.get("independent_review")=="VERIFIED"
                               else "ADVISORY_OR_NOT_RUN"),
                rejections=route["rejections"])

def main():
    import argparse,json
    from pathlib import Path
    p=argparse.ArgumentParser(description=__doc__);p.add_argument("input",type=Path)
    print(json.dumps(plan_continuity(json.loads(p.parse_args().input.read_text(encoding="utf-8"))),
                     ensure_ascii=False,indent=2))

if __name__=="__main__":main()

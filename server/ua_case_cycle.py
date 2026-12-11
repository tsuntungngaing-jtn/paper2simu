"""Host-only bounded UA case-cycle consumer; no issuer or replacement ledger.

A trusted host supplies the original project authorization, enrolled strict
bridge/adapter and independently observed terminal evidence. This module
schedules only exact approved conditional trials, never invents authority or
scientific results and never falls back to the historical executor.
"""
import json
import hashlib
import math
from pathlib import Path
import time
from .a04_resource_gate import FIELDS
from .acceptance_contract import validate_acceptance, compare_observations
from .autonomous_exploration import interaction_mode, enabled, validate_candidate
from .native_first import UA_CONTRACT, ROUTES, digest
from .native_execution_bridge import NativeExecutionBridge, execute_ua_enrolled
from .native_solve_accounting import NS
from .orchestrator import ClosedLoopController
from .persistent_native_clock import PersistentNativeClock, interval_start
from .pc10_host_primitives import protected, canonical, sha_file
from .review_authority import ReviewAuthority, content_digest, require_verified, require_permission as require
from . import shared_guard
from .coordination import Coordinator

SCHEMA="ua-case-cycle/1"
APPEND_SCHEMA="ua-case-cycle/2"
CASE_FIELDS={"case_id","spec","clock_path","clock_contract_sha256","trials"}
TRIAL_FIELDS={"scope","capability","native_run_id","assignments","summary_path"}


def _appendable(project):
    return project.get("schema")==APPEND_SCHEMA


def project_grant(project):
    """Immutable authorization identity. v1 retains its exact original digest."""
    if not _appendable(project):
        return project
    return {**project,"cases":[{k:v for k,v in case.items() if k not in {"trials","sealed"}}
                                for case in project["cases"]]}


def project_sha256(project):
    return content_digest(project_grant(project))


def project_authorized(authority,project):
    kind="ua_project_grant" if _appendable(project) else "ua_project_cycle"
    return authority.verify(kind,project_grant(project)) is True


def trial_approval(project,case,trial):
    immutable={k:v for k,v in case.items() if k not in {"trials","sealed"}} if _appendable(project) else case
    return dict(project_sha256=project_sha256(project),case=immutable,trial=trial)


def _bounded_trial(case,trial):
    allowed=case["candidate_scope"]
    require(isinstance(allowed,dict) and set(allowed)=={"native_scope","capability_sha256","parameters"}
            and isinstance(allowed["native_scope"],dict)
            and set(allowed["native_scope"])==FIELDS-{"operation_id","expires_ns"}
            and digest(allowed["capability_sha256"])
            and isinstance(allowed["parameters"],dict) and bool(allowed["parameters"]),
            "exact immutable candidate scope required")
    require({k:v for k,v in trial["scope"].items() if k not in {"operation_id","expires_ns"}}
            ==allowed["native_scope"] and content_digest(trial["capability"])==allowed["capability_sha256"],
            "derived operation outside immutable native/capability scope")
    for a in trial["assignments"]:
        limit=allowed["parameters"].get(a["quantity_id"])
        require(isinstance(limit,dict) and set(limit)=={"unit","range"}
                and a["unit"]==limit["unit"],"derived candidate outside authorized quantities/units")
        bounds=limit["range"]
        require(isinstance(bounds,list) and len(bounds)==2
                and all(type(x) in (int,float) and math.isfinite(x) for x in bounds)
                and bounds[0]<=bounds[1] and type(a["value"]) in (int,float)
                and all(type(x) in (int,float) and math.isfinite(x) for x in a["range"])
                and bounds[0]<=a["range"][0]<=a["value"]<=a["range"][1]<=bounds[1],
                "derived candidate outside authorized physical range")


def _inventory(project,case):
    return dict(project_sha256=project_sha256(project),
                trials=[content_digest(t) for t in case["trials"]],sealed=case["sealed"])


def _verify_inventory(authority,project,case,state):
    """Append-only prefix in the existing original case snapshot, no new ledger."""
    current=_inventory(project,case)
    old=state.get("ua_trial_inventory")
    if old is None:
        require(not state.get("native_candidate_bindings") and not state.get("ua_cycle_final"),
                "legacy case cannot silently migrate to appendable grant")
    else:
        require(isinstance(old,dict) and set(old)==set(current)
                and old["project_sha256"]==current["project_sha256"]
                and isinstance(old["trials"],list) and type(old["sealed"]) is bool
                and current["trials"][:len(old["trials"])]==old["trials"]
                and (not old["sealed"] or current==old)
                and (not state.get("ua_cycle_final") or current==old),
                "original trial inventory changed, removed, reordered or sealed")
    if old!=current:
        require_verified(authority,"ua_trial_inventory_append",{
            "project_sha256":current["project_sha256"],"case_id":case["case_id"],
            "previous":old,"current":current,"trials":case["trials"]})
        for t in case["trials"]:
            require_verified(authority,"ua_case_trial",trial_approval(project,case,t))
    return current


def selected_cases(project, case_id=None):
    """Selection narrows execution only; never changes the signed project."""
    cases=project["cases"]
    if case_id is None:
        return cases
    matches=[case for case in cases if case["case_id"]==case_id]
    require(len(matches)==1,"exact approved case selection required")
    return matches


def _validate(project, authority, coordinator, now, protect, sid, *, history_only=False, case_id=None):
    require(isinstance(project,dict) and set(project)=={
        "schema","project_id","plan_sha256","resource_id","controller_root","expires_ns","cases"}
        and project["schema"] in {SCHEMA,APPEND_SCHEMA} and isinstance(authority,ReviewAuthority)
        and project["plan_sha256"]==authority.plan_sha256
        and project["resource_id"]==coordinator.resource_id
        and isinstance(project["project_id"],str) and project["project_id"].strip()
        and type(project["expires_ns"]) is int and project["expires_ns"]>0
        and (history_only or now<project["expires_ns"]),
        "exact current approved UA project required")
    # Verify shape before projecting the new stable grant.
    require(isinstance(project["cases"],list) and project["cases"] and all(isinstance(c,dict) for c in project["cases"]),
            "approved cases required")
    if history_only:
        require_verified(authority,"ua_project_history_readback",project)
    elif not project_authorized(authority,project):
        raise ValueError("trusted UA project verification rejected")
    roots=set(coordinator.roots())
    root=protect(project["controller_root"],sid)
    require(root.is_dir() and not any(root.is_relative_to(p) for p in roots),
            "original private controller root required")
    require(isinstance(project["cases"],list) and project["cases"],"approved cases required")
    selected={case['case_id'] for case in selected_cases(project,case_id)}
    seen_cases,seen_ops,seen_runs,seen_summaries,seen_clocks=set(),set(),set(),set(),set()
    for case in project["cases"]:
        fields=CASE_FIELDS|{"candidate_scope","sealed"} if _appendable(project) else CASE_FIELDS
        allowed=(fields,fields|{"clock_origin"}) if _appendable(project) else (fields,)
        require(isinstance(case,dict) and set(case) in allowed
                and ("clock_origin" not in case or case["clock_origin"]=="FIRST")
                and isinstance(case["case_id"],str) and case["case_id"]
                and case["case_id"].casefold() not in seen_cases
                and case["case_id"] not in {".",".."}
                and Path(case["case_id"]).name==case["case_id"]
                and not any(ch in case["case_id"] for ch in '/\\:*?"<>|')
                and not case["case_id"].endswith((" ","."))
                and not any(ord(ch)<32 for ch in case["case_id"])
                and case["case_id"].split(".")[0].upper() not in
                    {"CON","PRN","AUX","NUL",*(f"COM{i}" for i in range(1,10)),*(f"LPT{i}" for i in range(1,10))}
                and digest(case["clock_contract_sha256"])
                and isinstance(case["spec"],dict)
                and interaction_mode(case["spec"])=="AI_ONLY"
                and enabled(case["spec"])
                and case["spec"].get("current_task","solve")=="solve"
                and bool(case["spec"].get("acceptance_spec",{}).get("criteria")),
                "exact approved AI_ONLY case and scientific contract required")
        seen_cases.add(case["case_id"].casefold())
        validate_acceptance(case["spec"]["acceptance_spec"])
        # All signed path identities and global collisions remain checked.
        # Only the selected case requires its clock to be available/readable.
        active=case["case_id"] in selected
        first=active and not history_only and _appendable(project) and case.get("clock_origin")=="FIRST"
        path=canonical(case["clock_path"],False) if not active or first else protect(case["clock_path"],sid)
        if first:
            protect(path.parent,sid)
            if path.exists():
                protect(path,sid)
        require((not active or first or path.is_file()) and path not in seen_clocks
                and not any(path.is_relative_to(p) for p in roots),
                "distinct existing private native clock required")
        seen_clocks.add(path)
        trials=case["trials"]
        require(isinstance(trials,list) and 0<len(trials)<=case["spec"]["exploration_policy"]["max_candidates"],
                "approved finite candidate inventory required")
        if _appendable(project):
            require(type(case["sealed"]) is bool,"explicit appendable case closure required")
        candidate_ids=set()
        for trial in trials:
            require(isinstance(trial,dict) and set(trial)==TRIAL_FIELDS,"exact trial inventory required")
            s=trial["scope"]
            require(isinstance(s,dict) and set(s)==FIELDS
                    and all(isinstance(s[k],str) and s[k].strip() for k in FIELDS-{"expires_ns"})
                    and s["case_id"]==case["case_id"]
                    and s["resource_id"]==project["resource_id"] and s["plan_sha256"]==project["plan_sha256"]
                    and digest(s["plan_sha256"]) and digest(s["model_sha256"])
                    and s["solver"] in ROUTES and s["route"] in ROUTES[s["solver"]]
                    and not s["route"].endswith("_saved_solution")
                    and s["operation"] in {"solve","replay"} and type(s["expires_ns"]) is int
                    and 0<s["expires_ns"]<=project["expires_ns"]
                    and s["operation_id"] not in seen_ops
                    and isinstance(trial["native_run_id"],str) and trial["native_run_id"].strip()
                    and trial["native_run_id"] not in seen_runs,
                    "trial outside approved strict case scope")
            require(canonical(s["output_root"]) in roots,"trial output root outside original resource")
            cap=trial["capability"]
            require(isinstance(cap,dict) and cap.get("ua_contract")==UA_CONTRACT
                    and cap.get("route")==s["route"] and cap.get("phase_barrier")=="VERIFIED"
                    and cap.get("owned_stop")=="VERIFIED" and cap.get("independent_watchdog")=="VERIFIED"
                    and cap.get("budget_mode")=="NATIVE_SOLVE_TIME" and digest(cap.get("evidence_sha256")),
                    "trial lacks exact original phase/stop/accounting capability")
            cid=validate_candidate(case["spec"],trial["assignments"])["candidate_id"]
            if _appendable(project):
                _bounded_trial(case,trial)
            require(cid not in candidate_ids,"candidate duplicated in original case")
            candidate_ids.add(cid)
            summary=canonical(trial["summary_path"],False)
            require(summary not in seen_summaries and summary.parent!=root,
                    "unique original summary outside controller snapshot namespace required")
            parent=protect(summary.parent,sid) if active else canonical(summary.parent,False)
            require(not any(parent.is_relative_to(p) for p in roots),
                    "summary must be outside native writable roots")
            seen_ops.add(s["operation_id"]); seen_runs.add(trial["native_run_id"]); seen_summaries.add(summary)
    # Check all cases together, including cross-case collisions. SQLite's
    # auxiliary files are part of the original store namespace.
    ledger_paths={coordinator.path,*seen_clocks}
    require(len(ledger_paths)==len(seen_clocks)+1,"original clock aliases Coordinator")
    ledger_files=ledger_paths|{Path(str(p)+suffix) for p in ledger_paths for suffix in ("-wal","-shm","-journal")}
    require(len(ledger_files)==4*len(ledger_paths)
            and not seen_summaries & ledger_files
            and not any(p.parent==root and p.suffix.casefold()==".json" for p in ledger_files),
            "summary/controller namespace aliases original ledger files")
    return root


def _read_never_started(c,clock,trial,row,authority):
    """Rejoin a settled original reserved-only recovery, not a solve result."""
    s=trial["scope"]; oid=s["operation_id"]; run=trial["native_run_id"]
    req=row["request"]; contract,phases=clock.attempt(oid)
    release=row["proof"]
    require(row["kind"]=="native_solve" and row["released"] and row["state"] in {"reserved","launching"}
            and req.get("scope")==s and req.get("native_run_id")==run
            and req.get("clock_path")==str(clock.path) and req.get("ua_contract")==UA_CONTRACT
            and isinstance(req.get("initial_native_review"),dict)
            and set(phases or {})=={"reserve","never_started"}
            and isinstance(release,dict) and set(release)=={"never_started","evidence"}
            and release["never_started"] is True,"original never-started recovery binding required")
    proof=release["evidence"]; reserve=phases["reserve"]; event=phases["never_started"]
    require(reserve["claim_id"]==row["job_id"] and reserve["owner"]==row["owner"]
            and reserve["grant_sha256"]==req["grant_sha256"]
            and reserve["case_id"]==s["case_id"] and reserve["resource_id"]==c.resource_id
            and reserve["provider"]==s["route"] and reserve["evidence_sha256"]==req["grant_sha256"]
            and all(p["native_run_id"]==run for p in phases.values())
            and isinstance(proof,dict) and proof.get("job_id")==row["job_id"]
            and proof.get("native_run_id")==run and proof.get("never_started") is True
            and proof.get("original_launcher_fenced") is True
            and proof.get("claim_phase","reserved")==row["state"]
            and type(proof.get("active_processes")) is int and proof["active_processes"]==0
            and digest(proof.get("evidence_sha256")) and event["evidence_sha256"]==proof["evidence_sha256"]
            and not Path(trial["summary_path"]).exists(),"original recovery proof or output conflicts")
    require_verified(authority,"native_solve_reserved_reconciliation",
                     {"original_request":req,"job_id":row["job_id"],"proof":proof,
                      "reserve":reserve,"never_started":event})
    result=dict(operation=s,operation_id=oid,native_run_id=run,resource_id=c.resource_id,
                job_id=row["job_id"],status="NEVER_STARTED_RECONCILED",artifacts=[],saved=None,
                terminal=proof,case_clock=dict(contract_sha256=contract["contract_sha256"],
                    verified_elapsed_ns=0,never_started_evidence_sha256=event["evidence_sha256"]))
    return result


def _read_result(c,clock,trial,candidate_id,authority,sid,protect,*,finish_release=False):
    """Consume authenticated original phase/result evidence.

    Normally read an already released claim. A trusted executing host may
    finish the original release after a crash *after* the authenticated terminal
    clock append. This is not reconciliation of an absent phase, an
    inferred stop, a fresh approval, or a new native launch.
    """
    s=trial["scope"]; oid=s["operation_id"]; run=trial["native_run_id"]
    row=c.get(operation_id=oid)
    require(row is not None and row["kind"]=="native_solve"
            and (row["released"] or (finish_release and row["state"] in {"running","stopping"})),
            "original native claim unresolved")
    req=row["request"]
    contract,phases=clock.attempt(oid)
    require(req.get("scope")==s and req.get("native_run_id")==run
            and req.get("clock_path")==str(clock.path) and req.get("ua_contract")==UA_CONTRACT
            and isinstance(req.get("initial_native_review"),dict)
            and set(phases or {})=={"reserve","start","end","terminal"}
            and phases["reserve"]["claim_id"]==row["job_id"]
            and phases["reserve"]["owner"]==row["owner"]
            and phases["reserve"]["grant_sha256"]==req["grant_sha256"]
            and all(p["native_run_id"]==run for p in phases.values()),
            "original strict claim and native phase history differ")
    path=protect(trial["summary_path"],sid)
    raw=path.read_bytes(); sha=hashlib.sha256(raw).hexdigest()
    data=json.loads(raw)
    require(isinstance(data,dict),"original protected summary required")
    require(phases["terminal"]["evidence_sha256"]==sha,
            "terminal evidence does not bind protected summary")
    failure_keys={"save_failure","solve_failure"} & data.keys()
    require(len(failure_keys)<=1,"conflicting original failure summaries")
    failure=next(iter(failure_keys),None)
    failed=failure is not None
    expected={"case_id","operation_id","native_run_id","model_sha256",
              "candidate_id","artifacts","saved","observations"}
    require(set(data)==(expected|{failure,"owned_terminal","evidence"} if failed else expected)
            and (data["case_id"],data["operation_id"],data["native_run_id"],
                 data["model_sha256"],data["candidate_id"])==
                 (s["case_id"],oid,run,s["model_sha256"],candidate_id),
            "original protected summary scope differs")
    if failed:
        evidence=data[failure]
        require(isinstance(evidence,dict) and set(evidence)=={"type","message"}
                and all(isinstance(evidence[k],str) for k in evidence)
                and bool(evidence["type"]) and data["saved"] is None
                and data["artifacts"]==[] and data["observations"]=={}
                and isinstance(data["evidence"],list) and bool(data["evidence"]),
                "failed execution cannot contain comparable results")
    else:
        require(isinstance(data["saved"],dict) and data["saved"].get("reopened_nonempty") is True
                and isinstance(data["artifacts"],list) and bool(data["artifacts"])
                and isinstance(data["observations"],dict),"exact reopened candidate result required")
    if failed or not row["released"]:
        # Exactly reconstruct the adapter proof, from the existing
        # immutable summary bound by the independently verified terminal event.
        # Never construct a proof from a boot time or an absent output.
        owned=data.get("owned_terminal") if failed else data["saved"].get("owned_terminal")
        fields={"job_id","operation_id","native_run_id","pid","created_at","active_processes",
                "stop_requested_ns","exit_observed_ns","exit_code","evidence_sha256"}
        require(isinstance(owned,dict) and set(owned)==fields
                and owned["operation_id"]==oid and type(owned["active_processes"]) is int
                and owned["active_processes"]==0 and type(owned["exit_code"]) is int
                and owned["exit_observed_ns"]==phases["terminal"]["at_ns"]
                and content_digest({k:v for k,v in owned.items() if k!="evidence_sha256"})
                    ==owned["evidence_sha256"],
                "original owned terminal proof required")
        stop=owned["stop_requested_ns"]
        if failed:
            require(stop is None or (type(stop) is int and
                    phases["end"]["at_ns"]<=stop<=owned["exit_observed_ns"]),
                    "failure stop must follow the original solver return")
        else:
            require(owned["exit_code"]==0 and stop is None,
                    "original normal owned terminal proof required")
        proof=dict(owned,owned_evidence_sha256=owned["evidence_sha256"],evidence_sha256=sha)
        if row["released"]:
            require(row["proof"]==dict(native_stopped=True,evidence=proof),
                    "original release proof differs from the protected failure summary")
    else:
        proof=row["proof"]["evidence"]
    require(proof["job_id"]==row["job_id"] and proof["native_run_id"]==run
            and proof["active_processes"]==0 and proof["evidence_sha256"]==sha,
            "terminal evidence does not bind protected summary")
    root=Path(s["output_root"])
    for ref in data["artifacts"]:
        require(isinstance(ref,dict) and set(ref)=={"path","sha256"} and digest(ref["sha256"]),
                "original artifact reference required")
        p=canonical(ref["path"])
        require(p.is_file() and p.is_relative_to(root) and sha_file(p)==ref["sha256"],
                "original output artifact changed or outside scope")
    require(failed or any(ref["path"]==data["saved"].get("result_path") and
                ref["sha256"]==data["saved"].get("result_sha256") for ref in data["artifacts"]),
            "reopened artifact not retained")
    ref={"path":str(path),"sha256":sha}
    require_verified(authority,"ua_original_native_result",{"scope":s,"summary":data,"reference":ref,
                     "original_request":req,"terminal":proof,"phases":phases})
    if not row["released"]:
        # The same terminal verification already required by finalize(), not a
        # new reconciliation grant or administrator signature. Read the clock
        # and retained terminal proof before releasing the original claim only.
        require_verified(authority,"native_solve_terminal",{"scope":s,"proof":proof})
        c.release(row["job_id"],row["owner"],{"native_stopped":True,"evidence":proof})
    # Per-operation clock evidence is stable even after subsequent case trials.
    start_ns = interval_start(phases["start"], phases["end"])
    result=dict(operation=s,operation_id=oid,native_run_id=run,resource_id=c.resource_id,
                job_id=row["job_id"],status=(
                    "SOLVE_FAILED" if failure=="solve_failure" else
                    "SAVE_FAILED" if failed else "OBSERVATION_COMPLETE"),
                artifacts=data["artifacts"],
                saved=data["saved"],terminal=proof,case_clock={
                    "contract_sha256":contract["contract_sha256"],
                    "start_ns":start_ns,"end_ns":phases["end"]["at_ns"],
                    "verified_elapsed_ns":phases["end"].get("elapsed_mono_ns", phases["end"]["at_ns"]-start_ns)})
    return result,ref,data["observations"]


def _live_project_authority(base, authority, project, case, trial, now_ns):
    """Recheck the original project grant at each write boundary.

    Do not gate owned-stop or original terminal readback on an active
    submission grant; revocation must not prevent safe cleanup.
    """
    write_checks={"native_a04_endpoint_isolation","native_a04_write_grant",
                  "native_solve_route_enrollment","native_solve_adapter_instance",
                  "ua_native_review_context","ua_native_independent_review_record"}
    original=trial["scope"]
    approval=trial_approval(project,case,trial)
    def verify(kind,payload):
        if kind in write_checks:
            scope=payload.get("scope")
            if (not isinstance(scope,dict) or any(scope.get(k)!=v for k,v in original.items())
                    or now_ns()>=min(project["expires_ns"],original["expires_ns"])
                    or not project_authorized(authority,project)
                    or authority.verify("ua_case_trial",approval) is not True):
                return False
        return base.verify(kind,payload) is True
    return ReviewAuthority(base.plan_sha256,base.index_sha256,verify)



def _first_clock_contract(case,c):
    st=c.path.stat()
    return dict(resource_id=c.resource_id,case_id=case["case_id"],budget_seconds=14400,
                contract_sha256=case["clock_contract_sha256"],history=[],
                coordinator_identity=content_digest(dict(path=str(c.path),device=st.st_dev,
                    inode=st.st_ino,resource_id=c.resource_id)))


def _assert_no_prior_case_execution(case,c):
    """Do not infer FIRST from absent local files or from an idle resource."""
    cid=case["case_id"]
    ops={trial["scope"]["operation_id"] for trial in case["trials"]}
    runs={trial["native_run_id"] for trial in case["trials"]}
    require(c.case(cid) is None,"original legacy clock exists; never initialize a replacement")
    for row in c.inspect():
        request=row["request"]
        scope=request.get("scope") or {}
        require(not (row["operation_id"] in ops or request.get("case_id")==cid
                     or scope.get("case_id")==cid or request.get("native_run_id") in runs
                     or request.get("clock_path")==case["clock_path"]),
                "original case execution evidence exists; never initialize a replacement")
    require(not any(Path(trial["summary_path"]).exists() for trial in case["trials"]),
            "original case summary exists; never initialize a replacement")


def _initialize_first_clock(project,case,c,authority,ctrl,now_ns,protect,sid):
    """Consume an explicit FIRST statement in the existing signed grant.

    A marker in the original atomic case snapshot precedes initialization.
    The existing clock's exclusive-create and snapshot CAS prevent duplicate
    publication. A pending marker can resume only with no original execution
    evidence and an exact pristine clock. Once active, a missing/replaced
    clock is never re-created. No inferred grant, additional signature or DB.
    """
    if not (_appendable(project) and case.get("clock_origin")=="FIRST"):
        return
    cid=case["case_id"]
    path=canonical(case["clock_path"],False)
    protect(path.parent,sid)
    contract=_first_clock_contract(case,c)
    binding=dict(project_sha256=project_sha256(project),clock_path=str(path),
                 contract_sha256=content_digest(contract))
    try:
        state=ctrl.resume(cid,case["spec"])
    except KeyError:
        state=None
    marker=(state or {}).get("ua_first_clock")
    if marker is not None:
        require(isinstance(marker,dict) and marker.get("binding")==binding
                and marker.get("state") in {"PENDING","ACTIVE"},
                "original FIRST clock binding changed")
        if marker["state"]=="ACTIVE":
            require(path.is_file(),"original active FIRST clock unavailable; never reset")
            p=protect(path,sid)
            st=p.stat()
            require(marker==dict(binding=binding,state="ACTIVE",device=st.st_dev,inode=st.st_ino),
                    "original active FIRST clock identity changed")
            return
        require(marker==dict(binding=binding,state="PENDING")
                and not state["runs"] and not state.get("native_candidate_bindings")
                and not state.get("native_candidate_archive") and not state.get("ua_cycle_final")
                and state["budgets"]["solve_count"]==0,
                "FIRST pending marker conflicts with original execution state")
    else:
        # A pre-existing clock is ordinary retained state, never an invitation
        # to rewrite or reset it. Missing clock plus old snapshot is UNKNOWN.
        if path.exists():
            protect(path,sid)
            return
        require(state is None,"original case snapshot exists without clock; never reset")
    _assert_no_prior_case_execution(case,c)
    require(project_authorized(authority,project) and now_ns()<project["expires_ns"],
            "original FIRST authorization unavailable")
    # This is the same initialization verification already used by the
    # persistent clock, not a new per-experiment resource approval.
    require_verified(authority,"native_clock_initialize",contract)
    if marker is None:
        state=ctrl.start(cid,case["spec"],first_clock=dict(binding=binding,state="PENDING"))
    clock=PersistentNativeClock(path,authority,now_ns=now_ns)
    if not path.exists():
        clock.initialize(contract)
    p=protect(path,sid)
    require(clock.pristine_contract()==contract,"original pending FIRST clock is not pristine")
    _assert_no_prior_case_execution(case,c)
    st=p.stat()
    state["ua_first_clock"]=dict(binding=binding,state="ACTIVE",device=st.st_dev,inode=st.st_ino)
    ctrl.store.save(state)


def _original_clocks(project,c,authority,now_ns,*,read_only=False,case_id=None):
    clocks={}
    for case in selected_cases(project,case_id):
        cid=case["case_id"]
        clock=PersistentNativeClock(case["clock_path"],authority,now_ns=now_ns,read_only=read_only)
        contract,_=clock.attempt(case["trials"][0]["scope"]["operation_id"])
        require(contract["case_id"]==cid and contract["resource_id"]==c.resource_id
                and contract["contract_sha256"]==case["clock_contract_sha256"]
                and contract["budget_seconds"]==14400,"original four-hour native clock required")
        require(all(row["end_ns"] is not None and row["end_ns"]<=now_ns() for row in contract["history"]),
                "original historical solve time cannot be in the future")
        st=c.path.stat()
        require(contract["coordinator_identity"]==content_digest(dict(path=str(c.path),device=st.st_dev,
                inode=st.st_ino,resource_id=c.resource_id)),"original coordinator identity differs")
        clocks[cid]=(clock,contract)
    return clocks


def _original_binding(project,trial,c,clock,contract):
    return dict(resource_id=c.resource_id,clock_path=str(clock.path),
                contract_sha256=contract["contract_sha256"],operation_sha256=content_digest(trial["scope"]),
                trial_sha256=content_digest(trial),project_sha256=project_sha256(project))


def inspect_original_case_cycle(project,*,runtime,authority,administrator_sid,
                                now_ns=time.time_ns,protect=protected,state_sid=None):
    """Read only the exact original project, even after new-work expiry.

    Separate independent history-read authorization; no new launch, case
    creation, settlement, archive mutation, or handoff. Callers must present
    the original retained inventory, not a new plan using an expired grant.
    """
    project=json.loads(json.dumps(project,allow_nan=False))
    state_sid=administrator_sid if state_sid is None else state_sid
    path=protect(runtime.coordination_path,state_sid)
    protect(path.parent,state_sid)
    c=Coordinator(path,runtime.resource_id,read_only=True)
    root=_validate(project,authority,c,now_ns(),protect,state_sid,history_only=True)
    for snapshot in root.glob("*.json"):
        protect(snapshot,state_sid)
    clocks=_original_clocks(project,c,authority,now_ns,read_only=True)
    ctrl=ClosedLoopController(root)
    results=[]
    for case in project["cases"]:
        cid=case["case_id"]
        clock,contract=clocks[cid]
        try:
            state=ctrl.resume(cid,case["spec"])
        except KeyError:
            state=None
        if _appendable(project) and state is not None:
            require(state.get("ua_trial_inventory")==_inventory(project,case),
                    "historical readback requires exact retained inventory")
        bindings=(state or {}).get("native_candidate_bindings",{})
        require(set(bindings)<={t["scope"]["operation_id"] for t in case["trials"]},
                "historical case contains operations outside original inventory")
        observations=[]
        for trial in case["trials"]:
            s=trial["scope"];oid=s["operation_id"];run=trial["native_run_id"]
            candidate=validate_candidate(case["spec"],trial["assignments"])
            row=c.get(operation_id=oid)
            old=bindings.get(oid)
            if old is not None:
                require(old["binding"]==_original_binding(project,trial,c,clock,contract)
                        and old["candidate_id"]==candidate["candidate_id"] and old["native_run_id"]==run,
                        "historical original trial binding changed")
            if row is None:
                require(not Path(trial["summary_path"]).exists()
                        and run not in (state or {}).get("runs",{}),
                        "historical original claim missing for recorded result")
                observations.append(dict(operation_id=oid,status="NO_RECORDED_CLAIM"))
            else:
                require(old is not None and row["kind"]=="native_solve"
                        and row["request"].get("scope")==s
                        and row["request"].get("native_run_id")==run
                        and row["request"].get("clock_path")==str(clock.path),
                        "historical original claim binding differs")
                if not row["released"]:
                    observations.append(dict(operation_id=oid,status="ORIGINAL_CLAIM_UNRESOLVED"))
                elif row["proof"].get("never_started") is True:
                    _read_never_started(c,clock,trial,row,authority)
                    observations.append(dict(operation_id=oid,status="NEVER_STARTED_RECONCILED"))
                else:
                    result,reference,values=_read_result(c,clock,trial,candidate["candidate_id"],authority,state_sid,protect)
                    readback={"SAVE_FAILED":"ORIGINAL_SAVE_FAILURE_READ_BACK",
                              "SOLVE_FAILED":"ORIGINAL_SOLVE_FAILURE_READ_BACK"}.get(result["status"])
                    checks,numeric=compare_observations(case["spec"]["acceptance_spec"],values,
                                                        "FAIL" if readback else "COMPLETED")
                    observations.append(dict(operation_id=oid,
                        status=readback or "ORIGINAL_RESULT_READ_BACK",
                        summary=reference,criteria=checks,numeric_comparison_status=numeric,
                        final_scientific_pass=False))
        results.append(dict(case_id=cid,clock=clock.status(),operations=observations))
    return dict(status="ORIGINAL_HISTORY_READBACK",project_sha256=project_sha256(project),
                cases=results,native_execution="NOT_RUN",new_submission_authorized=False)


def execute_case_cycle(project,*,runtime,authority,administrator_sid,bridge_factory,
                       now_ns=time.time_ns,protect=protected,state_sid=None,case_id=None):
    """Run finite approved AI_ONLY cases, reuse originals on restart, never retry
    an unresolved operation. Trusted host creates actual enrolled adapters.
    Return conditional numeric comparison and explicit independently accepted
    handoff; no scientific PASS is manufactured."""
    project=json.loads(json.dumps(project,allow_nan=False))
    require(callable(bridge_factory) and callable(now_ns),"trusted strict adapter factory required")
    c=shared_guard.coordinator(runtime,required=True)
    state_sid=administrator_sid if state_sid is None else state_sid
    root=_validate(project,authority,c,now_ns(),protect,state_sid,case_id=case_id)
    cases=selected_cases(project,case_id)
    ids=None if case_id is None else [case_id]
    snapshots=root.glob("*.json") if ids is None else (root/(cid+".json") for cid in ids)
    for snapshot in snapshots:
        if ids is None or snapshot.exists():
            protect(snapshot,state_sid)
    ctrl=ClosedLoopController(root,case_ids=ids)
    completed=[]
    failed_cases=[]
    # Validate already retained prefixes before *any* new work. Persist only
    # on the selected case below, using existing snapshot compare-and-swap.
    if _appendable(project):
        for case in cases:
            try:
                state=ctrl.resume(case["case_id"],case["spec"])
            except KeyError:
                state={}
            _verify_inventory(authority,project,case,state)
    for case in cases:
        _initialize_first_clock(project,case,c,authority,ctrl,now_ns,protect,state_sid)
    clocks=_original_clocks(project,c,authority,now_ns,case_id=case_id)
    for case in cases:
        cid=case["case_id"]; spec=case["spec"]
        clock,contract=clocks[cid]
        try:
            ctrl.resume(cid,spec)
        except KeyError:
            ctrl.start(cid,spec)
        state=ctrl.state(cid)
        if _appendable(project):
            inventory=_verify_inventory(authority,project,case,state)
            if state.get("ua_trial_inventory")!=inventory:
                state["ua_trial_inventory"]=inventory
                ctrl.store.save(state)
        approved_ops={t["scope"]["operation_id"] for t in case["trials"]}
        require(set(state.get("native_candidate_bindings",{}))<=approved_ops,
                "existing case operations outside approved cycle; reconcile")
        unrun=[]
        for index,trial in enumerate(case["trials"]):
            s=trial["scope"]; oid=s["operation_id"]; run=trial["native_run_id"]
            candidate=validate_candidate(spec,trial["assignments"])
            candidate_id=candidate["candidate_id"]
            binding=_original_binding(project,trial,c,clock,contract)
            state=ctrl.state(cid)
            old=state.get("native_candidate_bindings",{}).get(oid)
            row=c.get(operation_id=oid)
            archived=state.get("native_candidate_archive",{}).get(oid)
            if old is not None:
                require(old["binding"]==binding and old["candidate_id"]==candidate_id
                        and old["native_run_id"]==run,"original case trial identity changed")
            if row is not None:
                require(old is not None,"original claim lacks original case binding")
                if not row["released"]:
                    _,retained=clock.attempt(oid)
                    if (row["kind"]=="native_solve" and row["state"] in {"running","stopping"}
                            and set(retained or {})=={"reserve","start","end","terminal"}
                            and Path(trial["summary_path"]).is_file()):
                        _read_result(c,clock,trial,candidate_id,authority,state_sid,protect,finish_release=True)
                    else:
                        return dict(status="HOLD_ORIGINAL_NATIVE_OPERATION",case_id=cid,operation_id=oid,completed=completed)
            else:
                require(archived is None and run not in state["runs"],"original claim missing for recorded run")
                view=clock.status()
                if not view["can_reserve"]:
                    if (view["state"]=="EXHAUSTED" and view["remaining_settled_ns"]==0
                            and view["overrun_ns"]==0 and not view["pending_operations"]
                            and not any(not job["released"] for job in c.inspect())):
                        remaining=case["trials"][index:]
                        require(all(c.get(operation_id=t["scope"]["operation_id"]) is None
                                    and t["native_run_id"] not in state["runs"]
                                    and not Path(t["summary_path"]).exists() for t in remaining),
                                "cannot archive unrun candidates with original execution evidence")
                        unrun=[t["scope"]["operation_id"] for t in remaining]
                        break
                    return dict(status="HOLD_ORIGINAL_CLOCK",case_id=cid,clock=view,completed=completed)
                require(now_ns()<min(project["expires_ns"],s["expires_ns"]),"approved submission window expired")
                require(project_authorized(authority,project),"original project authorization revoked")
                require_verified(authority,"ua_case_trial",trial_approval(project,case,trial))
                if old is None:
                    ctrl.propose_exploration(cid,trial["assignments"])
                    selected=ctrl.select_exploration(cid,candidate_id)
                    if not selected["dependency_admission"]["success"]:
                        return dict(status="HOLD_SCIENTIFIC_DEPENDENCY",case_id=cid,completed=completed)
                    state=ctrl.state(cid)
                    if (state.get("last_mutation") or {}).get("note")!=candidate_id:
                        ctrl.mutate_model(cid,"conditional_parameter_candidate",candidate_id)
                ctrl.bind_native_candidate(cid,candidate_id,oid,run,binding)
                require(not Path(trial["summary_path"]).exists(),"unexpected original summary without claim")
                bridge,adapter=bridge_factory(case,trial,clock)
                require(isinstance(bridge,NativeExecutionBridge) and bridge.runtime is runtime
                        and bridge.clock is clock and bridge.observe_baseline is None
                        and callable(bridge.ua_review_bundle) and isinstance(bridge.authority,ReviewAuthority)
                        and bridge.authority.plan_sha256==authority.plan_sha256,
                        "original strict native execution bridge required")
                bridge.authority=_live_project_authority(bridge.authority,authority,project,case,trial,now_ns)
                execute_ua_enrolled(bridge,s,native_run_id=run,capability_receipt=trial["capability"],adapter=adapter)
            row=c.get(operation_id=oid)
            if row["proof"].get("never_started") is True:
                result=_read_never_started(c,clock,trial,row,authority)
                record=ctrl.consume_native_candidate(cid,oid,result,None)
                comparison=dict(status="NOT_RUN",criteria=[],run_id=run,
                    model_revision=record["model_revision"],spec_revision=record["spec_revision"],
                    numeric_comparison_status="NOT_RUN",final_scientific_pass=False,
                    reason="ORIGINAL_NEVER_STARTED_RECONCILED")
                ctrl.archive_native_candidate(cid,oid,comparison)
            else:
                result,ref,observations=_read_result(c,clock,trial,candidate_id,authority,state_sid,protect)
                record=ctrl.consume_native_candidate(cid,oid,result,ref)
                if archived is None:
                    comparison=ctrl.evaluate_acceptance(cid,run,record["model_revision"],record["spec_revision"],observations)
                    ctrl.archive_native_candidate(cid,oid,comparison)
                else:
                    require(archived["binding"]==state["native_candidate_bindings"][oid]
                            and archived["run"]==record,"archived original run changed")
                    # Recompute frozen numerical comparison from the original
                    # reopened summary without mutating the current case or
                    # pretending a current calibration validates an old run.
                    comparison=archived["comparison"]
                    checks,numeric=compare_observations(spec["acceptance_spec"],observations,record["status"])
                    require(isinstance(comparison,dict)
                            and comparison.get("criteria")==checks
                            and comparison.get("numeric_comparison_status")==numeric
                            and comparison.get("run_id")==run
                            and comparison.get("model_revision")==record["model_revision"]
                            and comparison.get("spec_revision")==record["spec_revision"]
                            and comparison.get("conditional_exploration") is True
                            and comparison.get("final_scientific_pass") is False
                            and comparison.get("scope")=="configured_criteria_only"
                            and comparison.get("evidence_authentication")=="caller_supplied_unverified"
                            and (comparison.get("status")==numeric if numeric!="PASS" else
                                 comparison.get("status") in {"CONDITIONAL","INSUFFICIENT_EVIDENCE",
                                     "CALIBRATED_NOT_INDEPENDENTLY_VALIDATED"}),
                            "archived original numerical comparison changed")
        state=ctrl.state(cid)
        if _appendable(project) and not case["sealed"]:
            # A budget-exhausted or open inventory is not a final handoff.
            # A trusted host must explicitly close the original inventory.
            return dict(status="AWAITING_APPROVED_CANDIDATES",case_id=cid,completed=completed,
                        clock=clock.status(),scientific_acceptance="NOT_ESTABLISHED")
        archive=state.get("native_candidate_archive",{})
        recovered=any(x["run"]["status"]!="COMPLETED" for x in archive.values())
        completed_native=any(x["run"]["status"]=="COMPLETED" for x in archive.values())
        final=dict(case_id=cid,project_sha256=project_sha256(project),
                   clock=clock.status(),candidate_archive=archive,
                   unrun_operations=unrun,
                   status="BUDGET_EXHAUSTED" if unrun else
                          "CANDIDATES_SETTLED_WITH_RECOVERY" if recovered else "CANDIDATES_COMPLETED",
                   scientific_status="CONDITIONAL" if completed_native else "NOT_PASS",
                   handoff=True)
        require(not final["clock"]["pending_operations"] and final["clock"]["overrun_ns"]==0
                and not any(not job["released"] for job in c.inspect()),"original resource/clock not settled")
        require_verified(authority,"ua_case_cycle_handoff",final)
        existing=state.get("ua_cycle_final")
        require(existing is None or existing==final,"original case final record changed")
        if existing is None:
            state["ua_cycle_final"]=final
            ctrl.store.save(state)
        if any(x["run"]["status"]=="FAIL" for x in archive.values()):
            failed_cases.append(cid)
        completed.append(cid)
    if failed_cases:
        return dict(status="APPROVED_CASES_SETTLED_WITH_FAILURE",completed=completed,
                    failed_cases=failed_cases,scientific_acceptance="NOT_ESTABLISHED")
    return dict(status="APPROVED_CASES_COMPLETED",completed=completed,scientific_acceptance="NOT_ESTABLISHED")

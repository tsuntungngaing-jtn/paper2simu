"""Host-only bounded UA case-cycle consumer; no issuer, ledger or clock creation.

A trusted host supplies the original project authorization, enrolled strict
bridge/adapter and independently observed terminal evidence. This module
schedules only exact approved conditional trials, never invents authority or
scientific results and never falls back to the historical executor.
"""
import json
import hashlib
from pathlib import Path
import time
from .a04_resource_gate import FIELDS
from .acceptance_contract import validate_acceptance, compare_observations
from .autonomous_exploration import interaction_mode, enabled, validate_candidate
from .native_first import UA_CONTRACT, ROUTES, digest
from .native_execution_bridge import NativeExecutionBridge, execute_ua_enrolled
from .native_solve_accounting import NS
from .orchestrator import ClosedLoopController
from .persistent_native_clock import PersistentNativeClock
from .pc10_host_primitives import protected, canonical, sha_file
from .review_authority import ReviewAuthority, content_digest, require_verified, require_permission as require
from . import shared_guard

SCHEMA="ua-case-cycle/1"
CASE_FIELDS={"case_id","spec","clock_path","clock_contract_sha256","trials"}
TRIAL_FIELDS={"scope","capability","native_run_id","assignments","summary_path"}


def _validate(project, authority, coordinator, now, protect, sid):
    require(isinstance(project,dict) and set(project)=={
        "schema","project_id","plan_sha256","resource_id","controller_root","expires_ns","cases"}
        and project["schema"]==SCHEMA and isinstance(authority,ReviewAuthority)
        and project["plan_sha256"]==authority.plan_sha256
        and project["resource_id"]==coordinator.resource_id
        and isinstance(project["project_id"],str) and project["project_id"].strip()
        and type(project["expires_ns"]) is int and now<project["expires_ns"],
        "exact current approved UA project required")
    require_verified(authority,"ua_project_cycle",project)
    roots=set(coordinator.roots())
    root=protect(project["controller_root"],sid)
    require(root.is_dir() and not any(root.is_relative_to(p) for p in roots),
            "original private controller root required")
    require(isinstance(project["cases"],list) and project["cases"],"approved cases required")
    seen_cases,seen_ops,seen_runs,seen_summaries,seen_clocks=set(),set(),set(),set(),set()
    for case in project["cases"]:
        require(isinstance(case,dict) and set(case)==CASE_FIELDS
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
        path=protect(case["clock_path"],sid)
        require(path.is_file() and path not in seen_clocks
                and not any(path.is_relative_to(p) for p in roots),
                "distinct existing private native clock required")
        seen_clocks.add(path)
        trials=case["trials"]
        require(isinstance(trials,list) and 0<len(trials)<=case["spec"]["exploration_policy"]["max_candidates"],
                "approved finite candidate inventory required")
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
            require(cid not in candidate_ids,"candidate duplicated in original case")
            candidate_ids.add(cid)
            summary=canonical(trial["summary_path"],False)
            require(summary not in seen_summaries and summary.parent!=root,
                    "unique original summary outside controller snapshot namespace required")
            parent=protect(summary.parent,sid)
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
    require(row["kind"]=="native_solve" and row["released"] and row["state"]=="reserved"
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


def _read_result(c,clock,trial,candidate_id,authority,sid,protect):
    """Use only a released original claim, authenticated phase history and
    protected result bytes bound to terminal evidence. No callback result labels."""
    s=trial["scope"]; oid=s["operation_id"]; run=trial["native_run_id"]
    row=c.get(operation_id=oid)
    require(row is not None and row["kind"]=="native_solve" and row["released"],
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
    proof=row["proof"]["evidence"]
    require(proof["job_id"]==row["job_id"] and proof["native_run_id"]==run
            and proof["active_processes"]==0 and proof["evidence_sha256"]==sha
            and phases["terminal"]["evidence_sha256"]==sha,
            "terminal evidence does not bind protected summary")
    data=json.loads(raw)
    require(isinstance(data,dict) and set(data)=={"case_id","operation_id","native_run_id",
            "model_sha256","candidate_id","artifacts","saved","observations"}
            and (data["case_id"],data["operation_id"],data["native_run_id"],data["model_sha256"],data["candidate_id"])
            ==(s["case_id"],oid,run,s["model_sha256"],candidate_id)
            and isinstance(data["artifacts"],list) and bool(data["artifacts"])
            and isinstance(data["saved"],dict) and data["saved"].get("reopened_nonempty") is True
            and isinstance(data["observations"],dict),"exact reopened candidate result required")
    root=Path(s["output_root"])
    for ref in data["artifacts"]:
        require(isinstance(ref,dict) and set(ref)=={"path","sha256"} and digest(ref["sha256"]),
                "original artifact reference required")
        p=canonical(ref["path"])
        require(p.is_file() and p.is_relative_to(root) and sha_file(p)==ref["sha256"],
                "original output artifact changed or outside scope")
    require(any(ref["path"]==data["saved"].get("result_path") and
                ref["sha256"]==data["saved"].get("result_sha256") for ref in data["artifacts"]),
            "reopened artifact not retained")
    ref={"path":str(path),"sha256":sha}
    require_verified(authority,"ua_original_native_result",{"scope":s,"summary":data,"reference":ref,
                     "original_request":req,"terminal":proof,"phases":phases})
    # Per-operation clock evidence is stable even after subsequent case trials.
    result=dict(operation=s,operation_id=oid,native_run_id=run,resource_id=c.resource_id,
                job_id=row["job_id"],status="OBSERVATION_COMPLETE",artifacts=data["artifacts"],
                saved=data["saved"],terminal=proof,case_clock={
                    "contract_sha256":contract["contract_sha256"],
                    "start_ns":phases["start"]["at_ns"],"end_ns":phases["end"]["at_ns"],
                    "verified_elapsed_ns":phases["end"]["at_ns"]-phases["start"]["at_ns"]})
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
    approval={"project_sha256":content_digest(project),"case":case,"trial":trial}
    def verify(kind,payload):
        if kind in write_checks:
            scope=payload.get("scope")
            if (not isinstance(scope,dict) or any(scope.get(k)!=v for k,v in original.items())
                    or now_ns()>=min(project["expires_ns"],original["expires_ns"])
                    or authority.verify("ua_project_cycle",project) is not True
                    or authority.verify("ua_case_trial",approval) is not True):
                return False
        return base.verify(kind,payload) is True
    return ReviewAuthority(base.plan_sha256,base.index_sha256,verify)


def execute_case_cycle(project,*,runtime,authority,administrator_sid,bridge_factory,
                       now_ns=time.time_ns,protect=protected,state_sid=None):
    """Run finite approved AI_ONLY cases, reuse originals on restart, never retry
    an unresolved operation. Trusted host creates actual enrolled adapters.
    Return conditional numeric comparison and explicit independently accepted
    handoff; no scientific PASS is manufactured."""
    project=json.loads(json.dumps(project,allow_nan=False))
    require(callable(bridge_factory) and callable(now_ns),"trusted strict adapter factory required")
    c=shared_guard.coordinator(runtime,required=True)
    state_sid=administrator_sid if state_sid is None else state_sid
    root=_validate(project,authority,c,now_ns(),protect,state_sid)
    for snapshot in root.glob("*.json"):
        protect(snapshot,state_sid)
    clocks={}
    for case in project["cases"]:
        cid=case["case_id"]
        clock=PersistentNativeClock(case["clock_path"],authority,now_ns=now_ns)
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
    ctrl=ClosedLoopController(root)
    completed=[]
    for case in project["cases"]:
        cid=case["case_id"]; spec=case["spec"]
        clock,contract=clocks[cid]
        try:
            ctrl.resume(cid,spec)
        except KeyError:
            ctrl.start(cid,spec)
        state=ctrl.state(cid)
        approved_ops={t["scope"]["operation_id"] for t in case["trials"]}
        require(set(state.get("native_candidate_bindings",{}))<=approved_ops,
                "existing case operations outside approved cycle; reconcile")
        unrun=[]
        for index,trial in enumerate(case["trials"]):
            s=trial["scope"]; oid=s["operation_id"]; run=trial["native_run_id"]
            candidate=validate_candidate(spec,trial["assignments"])
            candidate_id=candidate["candidate_id"]
            binding=dict(resource_id=c.resource_id,clock_path=str(clock.path),
                         contract_sha256=contract["contract_sha256"],operation_sha256=content_digest(s),
                         trial_sha256=content_digest(trial),project_sha256=content_digest(project))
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
                require_verified(authority,"ua_project_cycle",project)
                require_verified(authority,"ua_case_trial",{"project_sha256":content_digest(project),"case":case,"trial":trial})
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
        archive=state.get("native_candidate_archive",{})
        recovered=any(x["run"]["status"]=="NOT_RUN" for x in archive.values())
        completed_native=any(x["run"]["status"]=="COMPLETED" for x in archive.values())
        final=dict(case_id=cid,project_sha256=content_digest(project),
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
        completed.append(cid)
    return dict(status="APPROVED_CASES_COMPLETED",completed=completed,scientific_acceptance="NOT_ESTABLISHED")

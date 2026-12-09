"""Actual PC10 bounded parameter research using the existing case and clock.

The protected administrator policy authorizes the finite scope; a candidate,
result comparison or caller-supplied status does not authorize native work.
This direct route varies existing global scalar parameters only.
"""
import copy
import json
import math
from pathlib import Path
import re
from contextlib import contextmanager

from .review_authority import content_digest
from .pc10_host_primitives import require, protected, canonical, sha_file
from .orchestrator import ClosedLoopController
from .repair import RepairController

from .pc10_research_plan import NAME, UNIT, number, planned_trials, operation_ids


@contextmanager
def single_case_writer(policy, coordinator):
    """OS lock only; a crash releases this lock, not the native claim."""
    import os
    path=coordinator.path.with_name(coordinator.path.name+".research.lock")
    protected(path.parent,policy.sid)
    with path.open("a+b") as stream:
        protected(path,policy.sid)
        if path.stat().st_size==0:
            stream.write(b"\0");stream.flush();os.fsync(stream.fileno())
        stream.seek(0)
        if os.name=="nt":
            import msvcrt
            msvcrt.locking(stream.fileno(),msvcrt.LK_NBLCK,1)
            try:
                yield
            finally:
                stream.seek(0);msvcrt.locking(stream.fileno(),msvcrt.LK_UNLCK,1)
        else:
            import fcntl
            fcntl.flock(stream.fileno(),fcntl.LOCK_EX|fcntl.LOCK_NB)
            try:
                yield
            finally:
                fcntl.flock(stream.fileno(),fcntl.LOCK_UN)


def consume_summary(policy,c,clock,op):
    """Recover a lost caller ACK from original protected native evidence."""
    row=c.get(operation_id=op["operation_id"])
    if row is None:
        return None
    path=policy.audit/("run-"+content_digest(op["operation_id"]))/"summary.json"
    require(path.is_file() and row["released"], "original native operation unresolved; reconcile original evidence")
    path=protected(path,policy.sid)
    result=json.loads(path.read_bytes())
    _,phases=clock.attempt(op["operation_id"])
    reserve=(phases or {}).get("reserve",{})
    terminal=(phases or {}).get("terminal",{})
    require(result.get("operation")==op and result.get("job_id")==row["job_id"]
            and result.get("operation_id")==op["operation_id"] and result.get("native_run_id")==op["run_id"]
            and result.get("resource_id")==c.resource_id
            and result.get("coordinator_identity")==json.loads(protected(policy.audit/"domain.json",policy.sid).read_bytes())
            and result.get("source_sha256")==policy.data["source_sha256"]
            and result.get("worker_python_sha256")==policy.data["worker_python_sha256"]
            and result.get("preparation")==op["preparation"]
            and result.get("resource_released") is True
            and row["request"].get("case_id")==op["case_id"]
            and row["request"].get("native_run_id")==op["run_id"]
            and row["request"].get("preparation")==op["preparation"]
            and row["request"].get("clock_path")==str(clock.path)
            and row["request"].get("policy_sha256")==policy.sha
            and reserve.get("claim_id")==row["job_id"]
            and reserve.get("native_run_id")==op["run_id"]
            and reserve.get("grant_sha256")==content_digest(row["request"])
            and {"reserve","start","end","terminal"}==set(phases or {})
            and terminal.get("native_run_id")==op["run_id"]
            and isinstance(result.get("terminal"),dict)
            and terminal.get("evidence_sha256")==content_digest(result["terminal"])
            and row.get("proof",{}).get("evidence")==result["terminal"],
            "retained native result, original claim and clock do not agree")
    for ref in result["evidence"]:
        require(sha_file(protected(ref["path"],policy.sid))==ref["sha256"],"original native evidence changed")
    for ref in result["artifacts"]:
        require(sha_file(canonical(ref["path"]))==ref["sha256"],"original native artifact changed")
    if result.get("status")=="OBSERVATION_COMPLETE":
        saved=result.get("saved") or {}
        require(saved.get("reopened_nonempty") is True
                and saved.get("parameter_readback")==op["preparation"].get("parameter_updates", {})
                and any(ref["path"]==saved.get("result_path") and ref["sha256"]==saved.get("result_sha256")
                        for ref in result["artifacts"]),
                "original reopened candidate artifact/parameter readback missing")
    return result,{"path":str(path),"sha256":sha_file(path)}


def _rank(archive):
    ranked=[]
    for op,record in archive.items():
        comparison=record["comparison"]
        checks=comparison.get("criteria",[])
        if len(checks)!=6 or not all(number(x.get("error")) and x["criterion"]["tolerance"]>0 for x in checks):
            continue
        j=max(x["error"]/x["criterion"]["tolerance"] for x in checks)
        ranked.append({"operation_id":op,"candidate_id":record["binding"]["candidate_id"],"J":j,
                       "numeric_comparison_status":comparison.get("numeric_comparison_status")})
    return sorted(ranked,key=lambda x:(x["J"],x["operation_id"]))


def execute_research(policy,c,check,clock,contract,review,*,runner):
    p=policy.data
    r=p["research"]
    case_id=p["clock_contract"]["case_id"]
    require(NAME.fullmatch(case_id.replace("-","_")),"safe physical case filename required")
    with single_case_writer(policy,c):
        root=protected(r["controller_root"],policy.sid)
        for path in root.glob("*.json"):
            protected(path,policy.sid)
        ctrl=ClosedLoopController(root)
        spec=r["case_spec"]
        try:
            ctrl.resume(case_id,spec)
        except KeyError:
            ctrl.start(case_id,spec)
        repair=RepairController(ctrl)
        trials=planned_trials(p)
        if ctrl.state(case_id).get("research_final"):
            final=ctrl.state(case_id)["research_final"]
            require(final["contract_sha256"]==content_digest(contract),"original final contract differs")
            require(not clock.status()["pending_operations"],"original final clock unresolved")
            for trial in trials:
                if trial["operation"]["operation_id"] in ctrl.state(case_id).get("native_candidate_archive",{}):
                    require(consume_summary(policy,c,clock,trial["operation"]) is not None,"archived original receipt missing")
            return final
        pending=list(trials)
        while pending:
            # Reconcile bound work first. Then use actual observed scores to
            # prioritize nearest untested allowed designs; no guessed gradients.
            state=ctrl.state(case_id)
            archived=state.get("native_candidate_archive",{})
            ranks=_rank(archived)
            remaining=[t for t in pending if t["operation"]["operation_id"] not in archived]
            bound=[t for t in remaining if t["operation"]["operation_id"] in state.get("native_candidate_bindings",{})]
            if bound:
                trial=bound[0]
            elif ranks and remaining:
                best=next(t for t in trials if t["candidate"]["candidate_id"]==ranks[0]["candidate_id"])
                values={a["quantity_id"]:a["value"] for a in best["candidate"]["assignments"]}
                def distance(t):
                    return sum(abs(a["value"]-values[a["quantity_id"]])/
                               max(1e-300,r["parameter_bindings"][a["quantity_id"]]["range"][1]-
                                   r["parameter_bindings"][a["quantity_id"]]["range"][0])
                               for a in t["candidate"]["assignments"])
                trial=min(remaining,key=distance)
            else:
                trial=pending[0]
            pending.remove(trial)
            op,candidate=trial["operation"],trial["candidate"]
            state=ctrl.state(case_id)
            oid=op["operation_id"]
            if oid in state.get("native_candidate_archive",{}):
                require(consume_summary(policy,c,clock,op) is not None,"archived original receipt missing")
                continue
            known=state.get("native_candidate_bindings",{}).get(oid)
            original=c.get(operation_id=oid)
            if original is not None:
                require(known is not None,"original native claim lacks retained case binding")
                retained=consume_summary(policy,c,clock,op)
                require(retained is not None,"original native result unavailable")
            else:
                timing=clock.status()
                if timing["pending_operations"] or timing["remaining_settled_ns"] is None:
                    return {"status":"HOLD_ORIGINAL_CLOCK","case_id":case_id,"clock":timing,"handoff":False}
                if timing["remaining_settled_ns"]==0:
                    break
                policy.recheck()
                if known is None:
                    proposal=repair.propose_conditional(case_id,candidate["assignments"])
                    require(proposal["candidate_id"]==candidate["candidate_id"],"candidate identity drift")
                    selected=ctrl.select_exploration(case_id,candidate["candidate_id"])
                    if not selected["dependency_admission"]["success"]:
                        return {"status":"HOLD_SCIENTIFIC_DEPENDENCY","case_id":case_id,
                                "admission":selected["dependency_admission"],"handoff":False}
                    ctrl.mutate_model(case_id,"conditional_parameter_candidate",candidate["candidate_id"])
                binding=dict(resource_id=c.resource_id,clock_path=str(clock.path),
                             contract_sha256=content_digest(contract),operation_sha256=content_digest(op))
                ctrl.bind_native_candidate(case_id,candidate["candidate_id"],oid,op["run_id"],binding)
                result=runner(policy,c,check,op,clock=clock,contract=contract,phase_review=review)
                if not result.get("resource_released"):
                    return {"status":"HOLD_ORIGINAL_NATIVE_OPERATION","case_id":case_id,
                            "operation_id":oid,"clock":clock.status(),"handoff":False}
                retained=consume_summary(policy,c,clock,op)
                require(retained is not None,"actual runner did not retain original result")
            result,ref=retained
            run=ctrl.consume_native_candidate(case_id,oid,result,ref)
            if run["status"]=="COMPLETED":
                observed=(result.get("saved") or {}).get("qoi_observations",{})
                comparison=ctrl.evaluate_acceptance(case_id,run["run_id"],run["model_revision"],run["spec_revision"],observed)
            else:
                comparison={"status":"BLOCKED","numeric_comparison_status":"NOT_RUN","criteria":[]}
            ctrl.archive_native_candidate(case_id,oid,comparison)
        state=ctrl.state(case_id)
        timing=clock.status()
        if timing["pending_operations"] or timing["remaining_settled_ns"] is None:
            return {"status":"HOLD_ORIGINAL_CLOCK","case_id":case_id,"clock":timing,"handoff":False}
        archive=state.get("native_candidate_archive",{})
        ranked=_rank(archive)
        final={"status":"BUDGET_EXHAUSTED" if timing["remaining_settled_ns"]==0 else "CANDIDATES_COMPLETED",
               "case_id":case_id,"contract_sha256":content_digest(contract),"clock":timing,
               "candidate_archive":archive,"ranked_observed":ranked,
               "best_observed":ranked[0] if ranked else None,
               "competing_numeric_fits":[x for x in ranked if x["J"]<1],
               "unrun_candidates":[t["candidate"]["candidate_id"] for t in trials
                                    if t["operation"]["operation_id"] not in archive],
               "identifiability":"NOT_ESTABLISHED","scientific_status":"CONDITIONAL" if ranked else "NOT_PASS",
               "handoff":True}
        state["research_final"]=final
        state["workflow_state"]="BUDGET_EXHAUSTED" if final["status"]=="BUDGET_EXHAUSTED" else "DELIVERY_READY"
        ctrl.store.save(state)
        return final

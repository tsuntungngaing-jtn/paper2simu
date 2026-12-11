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

from .autonomous_exploration import validate_candidate
from .review_authority import content_digest
from .pc10_native_policy import require, protected, canonical, sha_file
from .acceptance_contract import validate_acceptance
from .orchestrator import ClosedLoopController
from .repair import RepairController
from uncertainty.parameter_belief import ParameterBelief
from uncertainty.sensitivity import plan_endpoint_runs

NAME = re.compile(r"[A-Za-z][A-Za-z0-9_]{0,127}")
UNIT = re.compile(r"[A-Za-z0-9_*/^(). -]{1,80}")


def number(v):
    return type(v) in (int, float) and math.isfinite(v)


def planned_trials(p):
    r = p.get("research")
    if r is None:
        return []
    require(isinstance(r, dict) and set(r) == {"controller_root", "case_spec",
                 "seed_assignments", "parameter_bindings", "qois", "expand_endpoints"},
            "exact bounded research scope required")
    spec = r["case_spec"]
    require(isinstance(spec, dict) and spec.get("current_task", "solve") == "solve",
            "original scientific case specification required")
    require(isinstance(r["controller_root"], str) and Path(r["controller_root"]).is_absolute(),
            "existing protected case directory required")
    validate_acceptance(spec.get("acceptance_spec"))
    criteria = spec.get("acceptance_spec", {}).get("criteria", [])
    require(len(criteria) == 6 and all(c["metric"] == "absolute_error" or c["tolerance"] == .15
                                      for c in criteria), "preserve frozen six criteria and strict relative threshold")
    require(isinstance(r["qois"], dict) and set(r["qois"]) == {c["id"] for c in criteria},
            "exact six frozen QoI definitions required")
    for c in criteria:
        q = r["qois"][c["id"]]
        require(isinstance(q, dict) and set(q) == {"expression","unit","dataset_tag","solution_tag","inner","outer"}
                and q["unit"] == c["unit"]
                and isinstance(q["expression"], str) and 0 < len(q["expression"].strip()) <= 1024
                and all(isinstance(q[k], str) and NAME.fullmatch(q[k]) for k in ("dataset_tag","solution_tag"))
                and all(type(q[k]) is int and q[k] >= 1 for k in ("inner","outer")),
                "explicit approved native scalar expression, unit and solution indices required")
    bounds = r["parameter_bindings"]
    require(isinstance(bounds, dict) and bounds, "existing global parameter bindings required")
    names = []
    for q,b in bounds.items():
        require(isinstance(q,str) and q and isinstance(b,dict) and set(b)=={"name","unit","range"}
                and isinstance(b["name"],str) and NAME.fullmatch(b["name"])
                and isinstance(b["unit"],str) and UNIT.fullmatch(b["unit"])
                and isinstance(b["range"],list) and len(b["range"])==2
                and all(number(v) for v in b["range"]) and b["range"][0]<=b["range"][1],
                "explicit finite physical parameter scope required")
        names.append(b["name"])
    require(len(set(names))==len(names), "duplicate native parameter binding")
    require(type(r["expand_endpoints"]) is bool and isinstance(r["seed_assignments"],list)
            and r["seed_assignments"], "at least one evidence-labeled seed required")
    maximum = spec.get("exploration_policy", {}).get("max_candidates")
    require(type(maximum) is int and 1 <= maximum <= 100, "original candidate limit required")
    require(len(r["seed_assignments"]) <= maximum, "seed count exceeds original candidate limit")
    candidates = {}
    designs = set()
    def add(assignments):
        a = validate_candidate(spec, copy.deepcopy(assignments))
        require(set(x["quantity_id"] for x in a["assignments"]) == set(bounds),
                "complete parameter assignment for this native scope required")
        for x in a["assignments"]:
            b = bounds[x["quantity_id"]]
            require(number(x["value"]) and x["unit"] == b["unit"]
                    and all(number(v) for v in x["range"])
                    and b["range"][0] <= x["range"][0] <= x["value"] <= x["range"][1] <= b["range"][1],
                    "candidate outside actual approved native parameter scope")
        design=content_digest({x["quantity_id"]:x["value"] for x in a["assignments"]})
        if design not in designs and len(candidates)<maximum:
            candidates[a["candidate_id"]] = a
            designs.add(design)
    for seed in r["seed_assignments"]:
        add(seed)
    if r["expand_endpoints"]:
        for seed in r["seed_assignments"]:
            for a in seed:
                belief=ParameterBelief(parameter=a["quantity_id"],symbol=bounds[a["quantity_id"]]["name"],
                    unit=a["unit"],status="inferred",central_estimate=a["value"],
                    plausible_range={"low":a["range"][0],"high":a["range"][1]},
                    coverage="low",range_kind="estimated_plausible_range")
                for v in plan_endpoint_runs(belief)["runs"]:
                    if v["value"] == a["value"]:
                        continue
                    varied=copy.deepcopy(seed)
                    changed=next(x for x in varied if x["quantity_id"]==a["quantity_id"])
                    changed["value"]=v["value"]
                    changed["origin"]="assumption"
                    changed["basis"]=a["basis"]+"; existing endpoint sensitivity plan: "+v["label"]
                    changed["calibration_refs"]=[]
                    changed["validation_refs"]=[]
                    add(varied)
    template=p["production"]
    out=[]
    for cid,candidate in candidates.items():
        ident=content_digest([p["resource_id"],p["clock_contract"]["contract_sha256"],
                              template["operation_id"],cid])
        prep=copy.deepcopy(template["preparation"])
        for key in ("result_path","progress_path"):
            path=Path(prep[key])
            prep[key]=str(path.with_name(path.stem+"-"+ident[:24]+path.suffix))
        prep["parameter_updates"]={bounds[a["quantity_id"]]["name"]:
                format(a["value"],".17g")+("["+a["unit"]+"]" if a["unit"]!="1" else "")
                for a in candidate["assignments"]}
        prep["qoi_readbacks"]=copy.deepcopy(r["qois"])
        op=dict(template,operation_id="research-"+ident,run_id="native-"+ident,preparation=prep)
        out.append({"candidate":candidate,"operation":op})
    require(out, "no well-posed approved research candidate")
    return out


def operation_ids(p):
    return {x["operation_id"] for x in [*p["fixtures"],p["production"]]} | {
        t["operation"]["operation_id"] for t in planned_trials(p)}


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
                    # Report the original runner failure rather than hiding it
                    # behind the workflow classification. No claim release,
                    # retries or permission changes follow from diagnostics.
                    return {"status":"HOLD_ORIGINAL_NATIVE_OPERATION","case_id":case_id,
                            "operation_id":oid,"clock":clock.status(),"handoff":False,
                            "native_diagnostic":{k:result.get(k) for k in (
                                "job_id","native_run_id","status","error","stop",
                                "stop_errors","resource_released")}}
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

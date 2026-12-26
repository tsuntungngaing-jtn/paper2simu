"""Frozen paper queue. The native ledger remains the only submission authority."""
import json
import sqlite3
import time
from contextlib import closing
from pathlib import Path

from . import local_cases as local, science_workflow as wf
from .improve_case import history
from .round_events import describe


def decide(base, rows, result, now, *, doc=None):
    last = rows[-1] if rows else base
    start, end = base.get("first_submit_ns"), base.get("deadline_ns")
    out = dict(first_submit_ns=start, deadline_ns=end,
               remaining_s=max(0, end-now)/1e9 if end else None,
               operation=last.get("operation_id"), terminal=last.get("state"),
               stop_reason=last.get("stop_clock") or last.get("error"),
               complete=False, physical_pass=False, allow_skip=False)
    def pending(action, missing):
        return dict(out, action=action, missing=missing)
    from .windows_job import process_identity
    for row in [base, *rows]:
        if row["state"] not in ("FAILED","TIMEOUT","CLOSED"):
            return pending("OBSERVE_ORIGINAL","native exit")
        if (type(row.get("exit_code")) is not int or row.get("active_at_close") != 0
                or not row.get("empty_observed_ns") or not row.get("job_created")
                or not row.get("job_root_pid") or row.get("deadline_ns")!=end or row.get("first_submit_ns")!=start
                or process_identity(row["job_root_pid"]) == row["job_created"]):
            return pending("RECONCILE","exit, owner identity and empty Job observation")
    if not start or not end or end-start != local.FOUR_HOURS_NS:
        return pending("RECONCILE","original clock")
    follow = result.get("improvement") or {}
    state = follow.get("state") or result.get("verdict")
    out.update(reason=state, evidence=result.get("report"), next_review=follow.get("next_review"))
    if rows and result.get("report") and not follow.get("history"):
        journal = Path(result["report"]).with_name("improvement.json")
        if journal.exists():
            recorded = wf.read(journal)
            if recorded["state"] == state:
                follow = recorded
    trials = follow.get("history", [])
    if follow.get("research_summary"):
        out["research_summary"]=follow["research_summary"]
    verification=follow.get("verification") or result.get("verification")
    if verification:
        out["verification"]=verification
    elif doc is not None:
        out["numerical_status"]="NOT_RUN"
    if trials:
        out["rounds"] = [dict({k:t.get(k) for k in ("asset","decision","scores","trial_plan","test_result","axis","elapsed_s","reason","selected_after")},
                              **({"verification":t["verification"]} if t.get("verification") else {}),
                              reopen=t.get("events",{}).get("reopen"),
                              remaining_ns=max(0,end-t["finished_ns"]) if t.get("finished_ns") else None)
                         for t in trials]
    if state in ("PASS","CONDITIONAL_PASS") and last["state"]=="CLOSED":
        if verification or (doc is not None and "numerical_verification" in doc):
            from .numerical_verification import archive_matches
            if not archive_matches(doc,base,rows,verification):
                return pending("BLOCKED_REDIAGNOSE","unverified numerical evidence for selected native result")
        if (last["exit_code"]==0 and last.get("finished_ns",end+1)<=end
                and describe(last)["reopen"]=="VERIFIED"
                and (not rows or (len(trials)==len(rows)+1 and
                     trials[-1]["asset"]==last["input_sha256"]))):
            return dict(out, complete=True, physical_pass=True, action=state)
        return pending("RECONCILE","matching independently reopened score")
    if state in ("PASS","CONDITIONAL_PASS"):
        return pending("RECONCILE","unverified passing receipt")
    if now>=end and (last["state"]=="TIMEOUT" or state or last["state"]=="FAILED"):
        return dict(out, complete=True, action="EXPIRED_UNMET")
    if last["state"]=="FAILED":
        return pending("RECOVER_NUMERICS","same model convergence and verified restart")
    return pending("BLOCKED_REDIAGNOSE",follow.get("reason") or follow.get("actions") or
                   "Recheck saved fields, sections, units and averaging. Need a source-backed untried axis, predicted response and falsifier.")


def dispatch(run, mode, path, execute, observations, *, owner=None):
    if owner is not None and mode!="compare":
        if mode!="new":
            raise ValueError("invalid managed FYP mode")
        from .fyp_managed import dispatch as managed_dispatch
        return managed_dispatch(owner,run)
    path = Path(path).resolve()
    root = path.parent
    manifest = root/"fyp.json"
    dbfile = root/".fyp.sqlite3"
    if owner is not None:
        from .clinic_approval import sha
        if (not execute or owner.task!=path or owner.cfg.get("comparison_fyp_sha256")!=sha(manifest)
                or owner.cfg["action"]!="RUN_AND_REVIEW"):
            raise ValueError("unbound comparison enrollment")
    if not execute:
        return run(mode,path,execute,observations)
    from .fyp_managed import protect
    protect(root)
    doc = wf.read(path)
    identity = local.identity(doc)
    if not manifest.exists() and not dbfile.exists():
        if doc.get("fyp") or doc.get("level") in ("L1","L2") or any(x.startswith(("cand-","fyp")) for x in identity):
            raise ValueError("missing frozen fyp.json")
        return run(mode,path,execute,observations)
    frozen = wf.read(manifest)
    cases = frozen["cases"]
    if not cases or len({v["case_id"].casefold() for v in cases.values()})!=len(cases) or identity[:2]!=(frozen["paper"].casefold(),cases[path.name]["case_id"].casefold()):
        raise ValueError("frozen case mismatch")
    with closing(sqlite3.connect(dbfile,timeout=0)) as db:
        db.execute("CREATE TABLE IF NOT EXISTS journal(pin,name,event)")
        db.execute("BEGIN IMMEDIATE")
        pin = wf.digest([list(cases), frozen])
        done = {}
        for old,name,event in db.execute("SELECT * FROM journal ORDER BY rowid"):
            if pin!=old:
                raise ValueError("frozen register changed")
            done[name]=json.loads(event)
        current=next((k for k in cases if not done.get(k,{}).get("complete")),None)
        if current!=path.name:
            raise ValueError(f"no resubmission or skip, current={current}")
        def save(event):
            if owner is not None:
                event["owner"]=owner.key
            done[path.name]=event
            db.execute("INSERT INTO journal VALUES(?,?,?)",(pin,path.name,json.dumps(event)))
            db.commit()
            closed=all(done.get(k,{}).get("complete") for k in cases)
            return dict(case=event,workflow_complete=closed,
                        **({"state":event["action"]} if owner is not None else {}),
                        scientific_pass=closed and all(done[k]["physical_pass"] for k in cases),
                        remaining=[k for k in cases if not done.get(k,{}).get("complete")])
        case=cases[path.name]
        ref=case.get("reference")
        if not ref and case.get("reference_file"):
            evidence=root/case["reference_file"]
            if evidence.is_file() and wf.digest(wf.read(evidence))==case["reference_sha256"]:
                ref=wf.read(evidence)
        if not ref or ref.get("case_id")!=case["case_id"] or not ref.get("source") or not doc.get("metrics") or ref.get("metrics_sha256")!=wf.digest(doc["metrics"]):
            return save(dict(action="BLOCKED_REFERENCE",missing=case["case_id"],complete=False))
        try:
            if mode not in ("new","revise","compare"):
                raise ValueError("use new, compare or revise")
            plan,=local.selected(root/doc["plan"])
            if local.identity(plan)!=identity:
                raise ValueError("plan mismatch")
            from .version_comparison import HOME
            if mode=="compare":
                if (root.parent.name!=HOME or plan.get("experiment_id")!=root.name
                        or not doc.get("round_evidence") or observations is not None
                        or local.identity(dict(case,paper=frozen["paper"],
                            operation_id=case.get("operation_id",identity[2])))!=identity):
                    raise ValueError("unbound comparison experiment")
            elif "experiment_id" in plan or root.parent.name.casefold()==HOME:
                raise ValueError("independent version trials require compare")
            def ledger():
                return history(root,plan) if (root/".paper2simu-local/cases.sqlite3").exists() else (None,[])
            base,rows=ledger()
            if mode=="compare":
                from .case_flow import run as comparison
                if owner is None and run is not comparison:
                    raise ValueError("use the original comparison entry")
                if owner is not None:
                    from .managed_workflow import run as managed
                    if run is not managed:
                        raise ValueError("use the original managed comparison entry")
                if base:
                    if (base.get("plan_sha256")!=local.fr.content_digest(plan)
                            or any(r.get("workflow_owner")!=(owner.key if owner else None) for r in [base,*rows])):
                        raise ValueError("changed comparison plan or owner")
                    replay=comparison(mode,path,False,None)
                    if replay["state"]!="REPLAY":
                        raise ValueError("missing comparison registration")
                    check=decide(base,rows,{},time.time_ns())
                    if check["action"] in ("OBSERVE_ORIGINAL","RECONCILE"):
                        return save(check)
                if owner is not None:
                    result=run(owner)
                    verdict=dict(verdict=result["state"],improvement=result.get("correction"),verification=result.get("verification"),
                                 report=str(owner.folder/"report.md"))
                elif base:
                    report,folder=wf.run(path,False)
                    result=dict(replay,verdict=report["verdict"],verification=report.get("verification"),report=str(folder/"report.md"))
                    result["improvement"]=wf.continue_authorized(path,report,time.time_ns()<base["deadline_ns"])
                    verdict=result
                else:
                    result=comparison(mode,path,True,None)
                    verdict=result
                base,rows=ledger()
                if base and owner is not None:
                    from .fyp_managed import observe
                    status=observe(owner,[base,*rows])
                    if status and not (status=="EXPIRED_UNMET" and result["state"]==status):
                        verdict=dict(verdict=status)
                if not base:
                    return dict(save(dict(action="HOLD_PREPARATION",complete=False,
                                          missing=result.get("reason") or result["state"])),native=result)
                return dict(save(decide(base,rows,verdict,time.time_ns(),doc=doc)),native=result)
            if base:
                if base.get("plan_sha256")!=local.fr.content_digest(plan):
                    raise ValueError("changed original plan")
                check=decide(base,rows,{},time.time_ns())
                if check["action"] in ("OBSERVE_ORIGINAL","RECONCILE") or (
                        check["action"]=="EXPIRED_UNMET" and base["state"]!="CLOSED"):
                    return save(check)
                if mode=="new":
                    from .improve_case import run as improve
                    result=improve(path, time.time_ns()<base["deadline_ns"])
                    base,rows=ledger()
                    return dict(save(decide(base,rows,{"improvement":result},time.time_ns(),doc=doc)),native=result)
            elif mode!="new":
                raise ValueError("missing baseline")
            result=run(mode,path,execute,observations)
            base,rows=ledger()
            if not base:
                raise ValueError("missing receipt")
            event=decide(base,rows,result if mode=="new" else {"improvement":result},time.time_ns(),doc=doc)
            return dict(save(event),native=result)
        except Exception as exc:
            save(dict(action="BLOCKED_REVIEW",missing=str(exc),complete=False))
            raise

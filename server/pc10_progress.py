"""Read-only evidence-separated progress for the original PC10 production case.

Never open a new domain/clock, reserve a job, modify a case or certify an
independent scientific PASS. The bounded research lane's real retained QoIs
can support numerical comparisons, not unique identification of paper facts.
"""
import json
import math
import sqlite3
import time
from pathlib import Path

from .coordination import Coordinator
from .persistent_native_clock import PersistentNativeClock
from .pc10_native_policy import canonical, protected, require
from .review_authority import content_digest
from .pc10_research import planned_trials, consume_summary


def numeric_comparison(criteria, observed):
    """Separate six comparable finite values from strict numeric success."""
    if not isinstance(criteria,list) or len(criteria)!=6 or not isinstance(observed,dict):
        return {"comparable":False,"numeric_target":None,"errors":[]}
    checks=[]
    for q in criteria:
        obs=observed.get(q["id"])
        if not isinstance(obs,dict) or obs.get("unit")!=q["unit"]:
            return {"comparable":False,"numeric_target":None,"errors":checks}
        value=obs.get("value")
        if type(value) not in (float,int) or not math.isfinite(value):
            return {"comparable":False,"numeric_target":None,"errors":checks}
        e=abs(value-q["reference"])
        if q["metric"]=="relative_error":
            e/=abs(q["reference"])
        checks.append({"id":q["id"],"error":e,"tolerance":q["tolerance"]})
    return {"comparable":True,"numeric_target":all(c["error"]<c["tolerance"] for c in checks),"errors":checks}


def _pinned(policy,k,pin):
    path=protected(policy.data[k],policy.sid)
    st=path.stat()
    identity=json.loads(protected(policy.audit/pin,policy.sid).read_bytes())
    require(identity.get("path")==str(path) and identity.get("device")==st.st_dev
            and identity.get("inode")==st.st_ino and identity.get("resource_id")==policy.data["resource_id"],
            "original ledger identity changed")
    return path,identity


def progress(policy):
    p=policy.data
    case=p["clock_contract"]["case_id"]
    research=p.get("research")
    ops=[t["operation"] for t in planned_trials(p)] if research else [p["production"]]
    report={"schema":"pc10-production-progress/1","snapshot_ns":time.time_ns(),
            "case_id":case,"resource_id":p["resource_id"],"planned_operations":len(ops),
            "denominator":"exact production operations in original policy, excluding fixtures",
            "software_ci":"NOT_OBSERVED_BY_NATIVE_HOST",
            "deployment":getattr(policy,"deployment",{"status":"UNVERIFIED"}),
            "evidence_status":"UNVERIFIED","native_execution_authorized":False,
            "submission_window_expires_ns":None,
            "submission_window_state":"UNVERIFIED",
            "clock":None,"operations":[],"counts":None,
            "independent_scientific_acceptance":"NOT_ASSESSED_BY_THIS_PROJECTION"}
    errors=(ValueError,PermissionError,OSError,RuntimeError,KeyError,TypeError,AttributeError,sqlite3.Error)
    try:
        expiry=policy.effective_submission_window_ns()
        report.update(submission_window_expires_ns=expiry,
                      submission_window_state=("NO_SEPARATE_EXPIRY" if expiry is None
                                               else "OPEN" if time.time_ns()<expiry else "EXPIRED"))
        cpath,domain=_pinned(policy,"coordination_db","domain.json")
        c=Coordinator(cpath,p["resource_id"],read_only=True)
        require(set(c.roots())==set(policy.roots) and domain.get("roots")==sorted(str(x) for x in c.roots()),
                "original resource roots changed")
        clockpath,pin=_pinned(policy,"production_clock","production-clock.json")
        st=cpath.stat()
        contract=dict(p["clock_contract"],resource_id=c.resource_id,
            coordinator_identity=content_digest(dict(path=str(cpath),device=st.st_dev,inode=st.st_ino,resource_id=c.resource_id)))
        require(pin.get("contract_sha256")==content_digest(contract),"original clock contract changed")
        clock=PersistentNativeClock(clockpath,policy.authority(contract),read_only=True)
        timing=clock.status()
        rows=[]
        criteria=research["case_spec"]["acceptance_spec"]["criteria"] if research else None
        for op in ops:
            oid=op["operation_id"]
            row=c.get(operation_id=oid)
            cc,phases=clock.attempt(oid)
            require(cc==contract,"original native clock contract differs")
            phases=phases or {}
            item={"operation_id":oid,"job_id":row["job_id"] if row else None,
                  "submission":"NOT_RUN","native_terminal":"NOT_RUN",
                  "comparable_result":"NOT_RUN","numeric_target":"NOT_RUN",
                  "independent_scientific_acceptance":"NOT_ASSESSED"}
            if row is None:
                require(not phases,"clock operation has no original claim")
            else:
                require(row["kind"]=="native_solve" and row["request"].get("case_id")==case
                        and row["request"].get("native_run_id")==op["run_id"]
                        and row["request"].get("policy_sha256")==policy.sha
                        and row["request"].get("clock_path")==str(clockpath)
                        and row["request"].get("preparation")==op["preparation"],
                        "original operation request differs")
                item["submission"]="UNVERIFIED"
                item["native_terminal"]="UNVERIFIED"
                item["comparable_result"]="UNVERIFIED"
                item["numeric_target"]="UNVERIFIED"
                if phases:
                    reserve=phases["reserve"]
                    require(reserve.get("claim_id")==row["job_id"] and reserve.get("native_run_id")==op["run_id"]
                            and reserve.get("grant_sha256")==content_digest(row["request"]),
                            "clock reserve does not bind original operation")
                    if "start" in phases:
                        item["submission"]="OBSERVED"
                    elif "never_started" in phases and row["released"] and (row.get("proof") or {}).get("never_started") is True:
                        item["submission"]="NOT_RUN"
                    if "terminal" in phases and row["released"]:
                        proof=(row.get("proof") or {}).get("evidence")
                        require(isinstance(proof,dict) and proof.get("active_processes")==0
                                and proof.get("native_run_id")==op["run_id"]
                                and phases["terminal"].get("evidence_sha256")==content_digest(proof),
                                "terminal receipt does not bind owned exit")
                        item["native_terminal"]="OBSERVED"
                        if research:
                            try:
                                result,_ref=consume_summary(policy,c,clock,op)
                                if result["status"]=="OBSERVATION_COMPLETE":
                                    cmp=numeric_comparison(criteria,(result.get("saved") or {}).get("qoi_observations"))
                                    item["comparable_result"]="OBSERVED" if cmp["comparable"] else "UNVERIFIED"
                                    item["numeric_target"]=("MET" if cmp["numeric_target"] else "NOT_MET") if cmp["comparable"] else "UNVERIFIED"
                                    item["errors"]=cmp["errors"]
                            except errors as exc:
                                item["result_error"]=str(exc)
            rows.append(item)
        # Avoid using a moving clock snapshot as a current completed report.
        require(clock.status()==timing,"native clock changed during progress readback")
        report.update(evidence_status="ORIGINAL_LEDGER_READBACK",clock=timing,operations=rows,
            counts={"submitted_observed":sum(x["submission"]=="OBSERVED" for x in rows),
                    "native_terminal_observed":sum(x["native_terminal"]=="OBSERVED" for x in rows),
                    "comparable_results_observed":sum(x["comparable_result"]=="OBSERVED" for x in rows),
                    "strict_numeric_target_met":sum(x["numeric_target"]=="MET" for x in rows),
                    "independent_scientific_pass":None,
                    "unknown_submission":sum(x["submission"]=="UNVERIFIED" for x in rows),
                    "unknown_terminal":sum(x["native_terminal"]=="UNVERIFIED" for x in rows),
                    "unknown_results":sum(x["comparable_result"]=="UNVERIFIED" for x in rows)})
    except errors as exc:
        report["reason"]=str(exc)
    return report

"""Read-only draft migration and original resource enrollment resolution.

An elevated local administrator is the existing trust boundary. Deployment
identity can be observed; resource authority, history and window cannot be
inferred from a draft, a missing file, or an empty queue.
"""
from copy import deepcopy
import hashlib
import json
from pathlib import Path
import socket
import sys
import time

from .pc10_native_policy import (POLICY_FIELDS, OPTIONAL_POLICY_FIELDS, canonical,
                                 protected, require, sha_file, source_digest,
                                 read_ref, windows_admin, validate_policy, fixture_only, fixture_grant_digest,
                                 valid_fixture_plan, task_lifetime, approved_phase_method)
from .review_authority import content_digest
from .native_first import digest
from .native_solve_accounting import project

BINDINGS = ("executor_id","endpoint_id","coordination_db","production_clock",
            "audit_dir","enrollment","clock_enrollment")
MODES = ("enrollment","clock_enrollment")
DEPLOYMENT = ("worker_python","worker_python_sha256","source_sha256")
MISSING = (None, "")
ERRORS = (ValueError, PermissionError, OSError, RuntimeError, KeyError, TypeError, AttributeError)


def _text(v):
    return isinstance(v,str) and bool(v.strip())


def _refs(refs,sid):
    require(isinstance(refs,list) and bool(refs),"actual retained evidence required")
    for r in refs:
        require(isinstance(r,dict) and set(r)=={"path","sha256"} and digest(r["sha256"]),
                "exact original evidence reference required")
        path=protected(r["path"],sid)
        require(path.stat().st_size>0 and sha_file(path)==r["sha256"],"original evidence changed")


def window_scope(p):
    """Same immutable task, count, roots, resource and clock; not a runtime token."""
    return content_digest({k:v for k,v in p.items() if k not in
        {*DEPLOYMENT,"submission_window_expires_ns","window_authorization","phase_review"}})


def read_window(p,ref,sid,*,previous=None,require_current=True):
    r=read_ref(ref,sid)
    require(isinstance(r,dict) and set(r)=={
        "schema","scope_sha256","previous_expires_ns","expires_ns","authorized_at_ns","observations"}
        and r["schema"]=="pc10-submission-window/1"
        and r["scope_sha256"]==window_scope(p),"actual management window scope differs")
    require(all(type(r[k]) is int for k in ("previous_expires_ns","expires_ns","authorized_at_ns"))
            and 0<r["previous_expires_ns"]<r["expires_ns"]
            and 0<r["authorized_at_ns"]<=time.time_ns()
            and r["authorized_at_ns"]<r["expires_ns"],"invalid actual window authorization chronology")
    if previous is None:
        require(p["submission_window_expires_ns"]==r["expires_ns"],"approved window differs")
    else:
        require(previous==r["previous_expires_ns"] and (not require_current or time.time_ns()<r["expires_ns"]),
                "actual renewed window does not replace the original expired window")
    _refs(r["observations"],sid)
    return r


def resolve_binding(p,receipt,sid):
    """Return the proposed original bindings from actual protected disposition.

    Legacy full-contract bindings remain supported. A partial draft can consume
    an exact retained original clock contract, not derive history from balance.
    """
    require(isinstance(receipt,dict) and receipt.get("disposition")=="EXCLUSIVE_ADMITTED"
            and isinstance(receipt.get("host"),str)
            and receipt["host"].casefold()==p["host"].casefold()
            and receipt.get("administrator_sid")==sid
            and isinstance(receipt.get("roots"),list) and set(receipt["roots"])==set(p["roots"]),
            "actual resource receipt not applicable to original complete roots")
    require(_text(receipt.get("resource_id")),"actual resource identity absent")
    _refs(receipt.get("observations"),sid)
    b=receipt.get("enrollment_binding")
    require(isinstance(b,dict) and set(b) in (
        set(BINDINGS)|{"case_id","clock_contract_sha256","original_inventory"},
        set(BINDINGS)|{"case_id","clock_contract_sha256","original_inventory","clock_contract"}),
        "exact retained original resource/clock enrollment binding required")
    require(all(_text(b[k]) for k in BINDINGS) and all(b[k] in ("FIRST","RESTORE") for k in MODES),
            "actual enrollment identities and modes required")
    _refs(b["original_inventory"],sid)
    cc=b.get("clock_contract",p.get("clock_contract"))
    require(isinstance(cc,dict) and set(cc)=={"case_id","budget_seconds","contract_sha256","history"}
            and _text(cc["case_id"]) and cc["case_id"]==b["case_id"]
            and cc["budget_seconds"]==14400 and digest(cc["contract_sha256"])
            and isinstance(cc["history"],list) and content_digest(cc)==b["clock_contract_sha256"],
            "original frozen clock/history binding differs or incomplete")
    # FIRST must have a complete settled inventory. RESTORE may retain a
    # pending original attempt; read the original clock, never settle it here.
    view=project(case_id=cc["case_id"],budget_seconds=cc["budget_seconds"],
                 intervals=cc["history"],inventory_complete=True)
    if b["clock_enrollment"]=="FIRST":
        require(view["remaining_settled_ns"] is not None,"first clock history unresolved")
    return {"resource_id":receipt["resource_id"],**{k:b[k] for k in BINDINGS},
            "clock_contract":deepcopy(cc),"production.case_id":cc["case_id"]}


def prepare_registration(request, receipt_path=None, *, window_path=None):
    me=windows_admin()
    sid=me["sid"]
    path=canonical(request)
    raw=path.read_bytes()
    original=json.loads(raw)
    require(isinstance(original,dict) and original.get("schema")=="pc10-native-policy/1",
            "original local policy draft required")
    p=deepcopy(original)
    resolved={}
    blockers=[]
    def block(field,code,action):
        item={"field":field,"code":code,"action":action}
        if item not in blockers:
            blockers.append(item)
    def observe(field,callback,code):
        try:
            return callback()
        except ERRORS as exc:
            block(field,code,str(exc))
            return None
    def bind(k,v,origin,*,replace=False):
        old=p.get(k)
        if old!=v:
            if old in MISSING or replace:
                p[k]=deepcopy(v)
                resolved[k]={"previous":old,"observed":v,"source":origin}
            else:
                block(k,"ORIGINAL_BINDING_CONFLICT","Original binding conflicts with actual evidence")
    for k in sorted(POLICY_FIELDS-set(p)):
        p[k]=None
        block(k,"MISSING_SCHEMA_FIELD","Restore original draft field; verify retained contract")
    for k in sorted(set(p)-POLICY_FIELDS-OPTIONAL_POLICY_FIELDS):
        block(k,"UNKNOWN_SCHEMA_FIELD","Use supported original policy schema")
    if _text(p.get("host")) and p["host"].casefold()==socket.gethostname().casefold():
        pass
    else:
        bind("host",socket.gethostname(),"actual local host")
    bind("administrator_sid",sid,"actual elevated token")
    python=Path(sys.executable).resolve(strict=True)
    # Only these three observed deployment fields may change on upgrade.
    # The source file is read once and never written, even if it is a policy.
    bind("worker_python",str(python),"actual dedicated interpreter",replace=True)
    bind("worker_python_sha256",sha_file(python),"actual interpreter bytes",replace=True)
    bind("source_sha256",source_digest(),"actual loaded source",replace=True)
    if receipt_path is not None:
        def ref_for():
            rp=protected(receipt_path,sid)
            return {"path":str(rp),"sha256":sha_file(rp)}
        ref=observe("resource_receipt",ref_for,"RESOURCE_EVIDENCE_INVALID")
        if ref is not None:
            bind("resource_receipt",ref,"actual protected resource disposition")
    evidence=None
    actual_receipt=None
    if p.get("resource_receipt") in MISSING:
        block("resource_receipt","ACTUAL_RESOURCE_DISPOSITION_REQUIRED",
              "Use actual administrator resource/license/all-entry evidence; no inferred exclusivity")
    else:
        actual_receipt=observe("resource_receipt",lambda:read_ref(p["resource_receipt"],sid),
                               "RESOURCE_OR_ENROLLMENT_EVIDENCE_INVALID")
        if actual_receipt is not None:
            evidence=observe("resource_receipt",lambda:resolve_binding(
                p,actual_receipt,sid),"RESOURCE_OR_ENROLLMENT_EVIDENCE_INVALID")
    if evidence is not None:
        for k in ("resource_id",*BINDINGS):
            # FIRST/RESTORE in an unregistered draft is an unconfirmed choice,
            # resolved only by the protected exact binding and inventory.
            bind(k,evidence[k],"protected original enrollment evidence",replace=k in MODES)
        cc=p.get("clock_contract")
        if isinstance(cc,dict):
            for k,v in evidence["clock_contract"].items():
                old=cc.get(k)
                if old is None:
                    cc[k]=deepcopy(v)
                    resolved["clock_contract."+k]={"previous":old,"observed":v,
                        "source":"retained exact original clock contract"}
                elif old!=v:
                    block("clock_contract."+k,"ORIGINAL_BINDING_CONFLICT","Original clock contract must not change")
        else:
            block("clock_contract","ORIGINAL_CONTRACT_REQUIRED","Restore original contract object")
        if isinstance(p.get("production"),dict):
            old=p["production"].get("case_id")
            if old is None:
                p["production"]["case_id"]=evidence["production.case_id"]
                resolved["production.case_id"]={"previous":None,"observed":evidence["production.case_id"],
                    "source":"retained exact original case identity"}
            elif old!=evidence["production.case_id"]:
                block("production.case_id","ORIGINAL_BINDING_CONFLICT","Original production case differs")
    else:
        for k in MODES:
            block(k,"ENROLLMENT_MODE_UNVERIFIED","FIRST/RESTORE draft declaration is not proof; recover original inventory")
    for k in ("resource_id",*BINDINGS):
        if not _text(p.get(k)):
            block(k,"ORIGINAL_BINDING_REQUIRED","Recover exact original binding; do not invent identity or path")
    # Explicit checks for known nested schema and authorization fields. Null
    # history is unknown, not an empty inventory or a reset to zero.
    cc=p.get("clock_contract")
    if not isinstance(cc,dict):
        block("clock_contract","ORIGINAL_CONTRACT_REQUIRED","Exact frozen original case contract required")
    else:
        if not _text(cc.get("case_id")):
            block("clock_contract.case_id","ORIGINAL_CASE_REQUIRED","Recover actual original physical case ID")
        if type(cc.get("budget_seconds")) is not int or cc["budget_seconds"]!=14400:
            block("clock_contract.budget_seconds","ORIGINAL_BUDGET_REQUIRED","Preserve 14400-second original contract")
        if not digest(cc.get("contract_sha256")):
            block("clock_contract.contract_sha256","ORIGINAL_CONTRACT_HASH_REQUIRED","Recover actual frozen contract digest")
        if not isinstance(cc.get("history"),list):
            block("clock_contract.history","ORIGINAL_HISTORY_REQUIRED","Recover complete actual native interval inventory")
        elif _text(cc.get("case_id")) and cc.get("budget_seconds")==14400:
            observe("clock_contract.history",lambda:project(case_id=cc["case_id"],budget_seconds=14400,
                intervals=cc["history"],inventory_complete=True),"HISTORY_INVALID")
    prod=p.get("production")
    fixtures=p.get("fixtures")
    ops=[("production",prod)]
    if isinstance(fixtures,list):
        ops.extend(("fixtures."+str(i),o) for i,o in enumerate(fixtures))
        if not valid_fixture_plan(fixtures, require_both=True):
            block("fixtures","FIXTURE_SCOPE_INVALID","Preserve approved fixture scope and both production phase evidence modes")
    else:
        block("fixtures","FIXTURE_SCOPE_INVALID","Original fixture list required")
    from .pc10_native_policy import PREPARATION
    for label,o in ops:
        if not isinstance(o,dict):
            block(label,"OPERATION_REQUIRED","Original exact operation required")
            continue
        for k in ("mode","operation_id","run_id","case_id"):
            if not _text(o.get(k)):
                block(label+"."+k,"OPERATION_BINDING_REQUIRED","Original operation/run/case identity required")
        if type(o.get("cap_seconds")) is not int or not 0<o["cap_seconds"]<=86400:
            block(label+".cap_seconds","OPERATION_CAP_REQUIRED","Original bounded outer safety cap required")
        if "stop_seconds" not in o or (o.get("mode")=="stop" and (
            type(o["stop_seconds"]) is not int or type(o.get("cap_seconds")) is not int or not 0<o["stop_seconds"]<o["cap_seconds"])) or (
            o.get("mode")!="stop" and o.get("stop_seconds") is not None):
            block(label+".stop_seconds","STOP_SCOPE_INVALID","Preserve original separate stop semantics")
        pr=o.get("preparation")
        if not isinstance(pr,dict):
            block(label+".preparation","PREPARATION_REQUIRED","Original model preparation required")
        else:
            for k in sorted(PREPARATION):
                val=pr.get(k)
                valid=(digest(val) if k=="mph_sha256" else type(val) is int and val>0 if k=="cores" else _text(val))
                if not valid:
                    block(label+".preparation."+k,"PREPARATION_FIELD_INVALID","Recover exact original model/parameter binding")
    if isinstance(prod,dict) and isinstance(cc,dict) and _text(prod.get("case_id")) and _text(cc.get("case_id")) and prod["case_id"]!=cc["case_id"]:
        block("production.case_id","ORIGINAL_BINDING_CONFLICT","Production and clock must share original physical case")
    if p.get("execution_profile")!="BASELINE_SINGLE_WRITER" or p.get("execution_mode")!="UNATTENDED" or p.get("strict_required") is not False or p.get("review_requirement")!="ADVISORY" or p.get("human_hold") is not False or p.get("independent_veto") is not False:
        block("execution_profile","MANDATORY_GATE","Preserve strict or mandatory review; never downgrade")
    roots=p.get("roots")
    if not isinstance(roots,list) or not roots or not all(_text(x) for x in roots) or len(set(roots))!=len(roots) or p.get("output_root") not in roots:
        block("roots","RESOURCE_ROOTS_INVALID","Original complete participating roots required")
    count=p.get("historical_submission_count")
    ids=p.get("counted_job_ids")
    if type(count) is not int or count<0 or not isinstance(ids,list) or not all(_text(x) for x in ids) or len(set(ids))!=len(ids) or len(ids)>count:
        block("counted_job_ids","SUBMISSION_INVENTORY_INVALID","Preserve original historical submission inventory and count")
    limit=p.get("max_submissions")
    if limit is not None and (type(limit) is not int or limit<=0):
        block("max_submissions","SUBMISSION_LIMIT_INVALID","Preserve actual original quota")
    elif type(count) is int and limit is not None and count>=limit:
        block("max_submissions","TOTAL_SUBMISSION_LIMIT_REACHED","Original quota exhausted; no automatic reset")
    if type(p.get("legacy_migration")) is not bool or (p["legacy_migration"] and p.get("reconciliation_trust") is None):
        block("legacy_migration","HISTORICAL_TRUST_REQUIRED","Preserve original legacy migration trust")
    # Existing MCP process grants are scoped to that process, not transferable.
    # Only consume an actual applicable protected management authorization.
    # Only the actual authenticated issuer's explicit task lifetime can
    # replace the independent window. A draft null or expired value cannot.
    task_scope = False
    if evidence is not None:
        task_scope = observe("submission_window_expires_ns",
                             lambda:task_lifetime(p, actual_receipt),
                             "TASK_LIFETIME_SCOPE_INVALID")
    if task_scope:
        if window_path is not None:
            block("window_authorization","TASK_LIFETIME_HAS_NO_WINDOW",
                  "Use the original task lifetime, not a second management window")
    elif window_path is not None:
        def apply_window():
            rp=protected(window_path,sid)
            ref={"path":str(rp),"sha256":sha_file(rp)}
            old=p.get("submission_window_expires_ns")
            if p.get("window_authorization")==ref:
                read_window(p,ref,sid)
                return
            if p.get("window_authorization") is not None:
                read_window(p,p["window_authorization"],sid)
            record=read_window(p,ref,sid,previous=old)
            p["submission_window_expires_ns"]=record["expires_ns"]
            p["window_authorization"]=ref
            resolved["submission_window_expires_ns"]={"previous":old,"observed":record["expires_ns"],
                "source":"actual protected management window authorization"}
        observe("window_authorization",apply_window,"WINDOW_EVIDENCE_INVALID")
    elif p.get("window_authorization") is not None:
        observe("window_authorization",lambda:read_window(p,p["window_authorization"],sid),"WINDOW_EVIDENCE_INVALID")
    now=time.time_ns()
    window=p.get("submission_window_expires_ns")
    if not task_scope and (type(window) is not int or window<=now):
        block("submission_window_expires_ns","SUBMISSION_WINDOW_EXPIRED_OR_UNKNOWN",
              "Recover actual applicable management authorization; no automatic extension")
    expiry=p.get("authorization_expires_ns")
    if expiry is not None and (type(expiry) is not int or expiry<=now):
        block("authorization_expires_ns","TASK_AUTHORIZATION_EXPIRED","Recover actual applicable task authority")
    # Check existing ledger paths independently of unrelated blockers when
    # the genuine original binding is available. Do not create state.
    if evidence is not None:
        for k,mode,pin in (("coordination_db","enrollment","domain.json"),
                           ("production_clock","clock_enrollment","production-clock.json")):
            observe(k,lambda k=k,mode=mode,pin=pin:verify_ledger_path(p,sid,k,mode,pin),
                    "ORIGINAL_LEDGER_UNAVAILABLE_OR_CONFLICTING")
    if not blockers:
        observe("policy",lambda:validate_policy(p),"POLICY_VALIDATION_FAILED")
    if not blockers and actual_receipt is not None:
        observe("resource_receipt",lambda:verify_current_scope(p,actual_receipt,sid),
                "CURRENT_RESOURCE_SCOPE_INVALID")
        observe("resource_receipt",lambda:approved_phase_method(p,actual_receipt,sid),
                "PHASE_METHOD_SCOPE_INVALID")
    require(path.read_bytes()==raw,"original draft changed during read-only preparation")
    phase="DEFERRED_UNTIL_ORIGINAL_FIXTURE_OBSERVATIONS" if p.get("phase_review") is None else "REFERENCE_PRESENT_NOT_YET_VALIDATED"
    return {"status":"REGISTRATION_DRAFT_READY" if not blockers else "REGISTRATION_DRAFT_BLOCKED",
            "request_sha256":hashlib.sha256(raw).hexdigest(),"draft":p,"resolved":resolved,
            "blockers":blockers,"phase_review":phase,
            "enrollment_evidence":"RETAINED_BINDING_READ" if evidence is not None else "UNVERIFIED",
            "clock_balance":"UNVERIFIED","native_execution_authorized":False,
            "coordinator_initialized":False,"clock_initialized":False}


def verify_ledger_path(p,sid,k,mode,pin):
    roots=[canonical(x) for x in p["roots"]]
    audit=protected(p["audit_dir"],sid)
    require(audit.is_dir(),"existing private audit directory required")
    path=canonical(p[k],False)
    protected(path.parent,sid)
    require(not any(path.is_relative_to(root) for root in roots),"private ledger must be outside output roots")
    require(p[mode] in ("FIRST","RESTORE"),"actual enrollment mode required")
    if p[mode]=="RESTORE":
        require(path.is_file(),"original RESTORE ledger unavailable: "+k)
    if path.exists():
        protected(path,sid)
        # Never infer a FIRST creation from existing unexpected state.
        require(p[mode]=="RESTORE" or (audit/pin).exists(),"existing original ledger requires verified identity or RESTORE")
    if (audit/pin).exists():
        old=json.loads(protected(audit/pin,sid).read_bytes())
        require(path.is_file() and old.get("path")==str(path)
                and old.get("device")==path.stat().st_dev and old.get("inode")==path.stat().st_ino,
                "original pinned ledger missing or changed: "+k)
    elif not path.exists():
        require(p[mode]=="FIRST","original ledger unavailable; no replacement")
        if k=="coordination_db":
            require(not any(audit.glob("run-*")),"prior execution exists; no replacement Coordinator")


def verify_enrollment_paths(p,sid):
    for k,mode,pin in (("coordination_db","enrollment","domain.json"),
                       ("production_clock","clock_enrollment","production-clock.json")):
        verify_ledger_path(p,sid,k,mode,pin)


def verify_fixture_binding(p, receipt, sid):
    """Use an actual protected allocator decision tied to this test-only policy.

    The allocator certifies scope and the complete participating roots, including
    remote consumers. Token elevation or absence of a job is never that proof.
    """
    require(receipt.get("disposition") == "EXCLUSIVE_ADMITTED"
            and receipt.get("resource_id") == p["resource_id"]
            and receipt.get("administrator_sid") == sid
            and receipt.get("host", "").casefold() == p["host"].casefold()
            and set(receipt.get("roots", [])) == set(p["roots"]),
            "actual exclusive resource decision for these roots required")
    binding = receipt.get("independent_fixture_binding")
    require(isinstance(binding, dict) and set(binding) == {
            "scope_sha256", "allocation", "resource_inventory", "fencing_evidence", "test_authority"}
            and binding["scope_sha256"] == fixture_grant_digest(p)
            and binding["allocation"] == "INDEPENDENT_FIXTURES_ONLY",
            "protected decision must bind independent test resource, operations and budget")
    for field in ("resource_inventory", "fencing_evidence", "test_authority"):
        _refs(binding[field], sid)
    require(receipt.get("current_admission") is None,
            "test-only allocation cannot reinterpret disputed production history")


def verify_current_scope(p, receipt, sid):
    from types import SimpleNamespace
    from .current_resource_admission import validate_current_scope
    return validate_current_scope(SimpleNamespace(data=p, receipt=receipt, sid=sid))


def verify_registration_binding(p,sid):
    if fixture_only(p):
        verify_fixture_binding(p, read_ref(p["resource_receipt"], sid), sid)
        verify_ledger_path(p, sid, "coordination_db", "enrollment", "domain.json")
        return
    receipt=read_ref(p["resource_receipt"],sid)
    evidence=resolve_binding(p,receipt,sid)
    task_lifetime(p,receipt)
    verify_current_scope(p,receipt,sid)
    approved_phase_method(p,receipt,sid)
    require(all(p[k]==evidence[k] for k in ("resource_id",*BINDINGS,"clock_contract"))
            and p["production"]["case_id"]==evidence["production.case_id"],
            "registration differs from actual retained enrollment binding")
    verify_enrollment_paths(p,sid)
    if p.get("window_authorization") is not None:
        read_window(p,p["window_authorization"],sid)

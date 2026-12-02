"""Prepare an actual local registration without inventing missing authority.

Reuses the existing protected resource disposition; no second approval
service, no new resource identifier on recovery, no synthetic release or
submission-window renewal. Read-only preparation, followed by the existing
explicit administrator registration.
"""
from copy import deepcopy
import json
from pathlib import Path
import socket
import sys
import time

from .pc10_native_policy import (POLICY_FIELDS, canonical, protected, require,
                                 sha_file, source_digest, read_ref,
                                 windows_admin, validate_policy)
from .review_authority import content_digest

BINDINGS = ("executor_id","endpoint_id","coordination_db","production_clock",
            "audit_dir","enrollment","clock_enrollment")
MISSING = (None, "")


def prepare_registration(request, receipt_path=None):
    me=windows_admin()
    sid=me["sid"]
    path=canonical(request)
    p=json.loads(path.read_bytes())
    require(isinstance(p,dict) and set(p) in (POLICY_FIELDS,POLICY_FIELDS|{"research"})
            and p["schema"]=="pc10-native-policy/1","exact original policy draft required")
    p=deepcopy(p)
    resolved={}
    blockers=[]
    def bind(k,v,origin):
        if p[k] in MISSING:
            p[k]=v
            resolved[k]=origin
        else:
            require(p[k]==v,"original binding conflicts with actual evidence: "+k)
    bind("host",socket.gethostname(),"actual local host")
    bind("administrator_sid",sid,"actual elevated token")
    python=Path(sys.executable).resolve(strict=True)
    bind("worker_python",str(python),"actual dedicated interpreter")
    bind("worker_python_sha256",sha_file(python),"actual interpreter bytes")
    bind("source_sha256",source_digest(),"actual loaded source")
    # An explicit new candidate interpreter/source must be reflected in the
    # unregistered draft, never silently overwrite a prior approved policy.
    if receipt_path is not None:
        rp=protected(receipt_path,sid)
        bind("resource_receipt",{"path":str(rp),"sha256":sha_file(rp)},"actual protected resource disposition")
    if p["resource_receipt"] in MISSING:
        blockers.append({"field":"resource_receipt","code":"ACTUAL_RESOURCE_DISPOSITION_REQUIRED",
                         "action":"Use existing actual administrator resource/license/all-entry evidence; no inferred exclusivity."})
    else:
        receipt=read_ref(p["resource_receipt"],sid)
        require(receipt.get("disposition")=="EXCLUSIVE_ADMITTED"
                and receipt.get("host","").casefold()==p["host"].casefold()
                and receipt.get("administrator_sid")==sid
                and set(receipt.get("roots",[]))==set(p["roots"]),
                "actual resource receipt is not applicable to the original complete roots")
        resource=receipt.get("resource_id")
        require(isinstance(resource,str) and resource.strip(),"actual resource identity absent")
        bind("resource_id",resource,"original protected resource disposition")
        # Existing full drafts remain supported. Only fill missing domain
        # fields from an actual administrator's exact retained binding, never
        # from a guessed name, an empty search, or a hash of the output root.
        binding=receipt.get("enrollment_binding")
        if binding is not None:
            require(isinstance(binding,dict) and set(binding)==set(BINDINGS)|{
                "case_id","clock_contract_sha256","original_inventory"},
                "exact original resource enrollment binding required")
            require(binding["case_id"]==p["clock_contract"]["case_id"]
                    and binding["clock_contract_sha256"]==content_digest(p["clock_contract"]),
                    "original frozen clock/history binding differs")
            require(isinstance(binding["original_inventory"],list) and binding["original_inventory"],
                    "retain actual original domain/clock inventory evidence")
            for ref in binding["original_inventory"]:
                require(isinstance(ref,dict) and set(ref)=={"path","sha256"}
                        and sha_file(protected(ref["path"],sid))==ref["sha256"],
                        "original domain/clock inventory evidence changed")
            for k in BINDINGS:
                bind(k,binding[k],"actual protected original enrollment binding")
        for ref in receipt.get("observations",[]):
            require(sha_file(protected(ref["path"],sid))==ref["sha256"],
                    "actual resource observation changed")
        require(bool(receipt.get("observations")),"actual retained resource observations required")
    for k in ("resource_id",*BINDINGS):
        if p[k] in MISSING:
            blockers.append({"field":k,"code":"ORIGINAL_BINDING_REQUIRED",
                             "action":"Recover exact existing binding, or use actual approved first-enrollment binding with original inventory."})
    # phase_review intentionally optional at this stage. Independent fixture
    # observations precede the phase classification.
    if p.get("phase_review") is None:
        phase="DEFERRED_UNTIL_ORIGINAL_FIXTURE_OBSERVATIONS"
    else:
        phase="REFERENCE_PRESENT_NOT_YET_VALIDATED"
    now=time.time_ns()
    window=p["submission_window_expires_ns"]
    if type(window) is not int or window<=now:
        blockers.append({"field":"submission_window_expires_ns","code":"SUBMISSION_WINDOW_EXPIRED_OR_UNKNOWN",
                         "action":"Use actual current management authorization; do not extend or manufacture a new window."})
    if p["authorization_expires_ns"] is not None and (type(p["authorization_expires_ns"]) is not int
            or p["authorization_expires_ns"]<=now):
        blockers.append({"field":"authorization_expires_ns","code":"TASK_AUTHORIZATION_EXPIRED",
                         "action":"Recover applicable actual task authorization, not a replacement deadline."})
    if not blockers:
        validate_policy(p)
        verify_enrollment_paths(p,sid)
    return {"status":"REGISTRATION_DRAFT_READY" if not blockers else "REGISTRATION_DRAFT_BLOCKED",
            "request_sha256":sha_file(path),"draft":p,"resolved":resolved,"blockers":blockers,
            "phase_review":phase,"native_execution_authorized":False,
            "coordinator_initialized":False,"clock_initialized":False}


def verify_enrollment_paths(p,sid):
    """Check exact storage identities before publishing registration.

    FIRST permits only original approved first enrollment; RESTORE requires
    original ledgers. This is not permission to reserve, initialize or solve.
    Existing pin/claim checks in open_domain/open_clock remain authoritative.
    """
    roots=[canonical(x) for x in p["roots"]]
    audit=protected(p["audit_dir"],sid)
    require(audit.is_dir(),"existing private audit directory required")
    for k,mode,pin in (("coordination_db","enrollment","domain.json"),
                       ("production_clock","clock_enrollment","production-clock.json")):
        path=canonical(p[k],False)
        protected(path.parent,sid)
        require(not any(path.is_relative_to(root) for root in roots),
                "original private ledger must be outside output roots")
        if p[mode]=="RESTORE":
            require(path.is_file(),"original RESTORE ledger unavailable: "+k)
        if path.exists():
            protected(path,sid)
        if (audit/pin).exists():
            old=json.loads(protected(audit/pin,sid).read_bytes())
            require(path.is_file() and old.get("path")==str(path)
                    and old.get("device")==path.stat().st_dev and old.get("inode")==path.stat().st_ino,
                    "original pinned ledger missing or changed: "+k)
        elif not path.exists():
            require(p[mode]=="FIRST","original ledger unavailable; no replacement")
            if k=="coordination_db":
                require(not any(audit.glob("run-*")),"prior execution exists; no replacement Coordinator")
    # If original clock already exists, check it using the exact existing
    # clock verifier at run, not a reset from the reported historic balance.

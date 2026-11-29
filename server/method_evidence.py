"""Retained method evidence and independent operator-pinned approval.

A manifest hash is not proof of a probe. Verify the actual retained manual,
probe and readback bytes and their binding to the exact running instance.
The operator trust root must be protected outside agent-writable storage.
"""
import hashlib
import json
import os
from pathlib import Path
from .compatibility import capability_policy,load_pinned_evidence,HEX
from .review_authority import content_digest

def _load(root,record):
    if not isinstance(record,dict) or not isinstance(record.get("path"),str) or not isinstance(record.get("sha256"),str) or not HEX.fullmatch(record["sha256"]):
        raise ValueError("invalid evidence reference")
    path=Path(record["path"])
    if path.is_absolute() or ".." in path.parts:
        raise ValueError("evidence outside approved root")
    actual=(root/path).resolve(strict=True)
    if not actual.is_relative_to(root) or not actual.is_file():
        raise ValueError("evidence outside approved root")
    data=actual.read_bytes()
    if hashlib.sha256(data).hexdigest()!=record["sha256"]:
        raise ValueError("raw method evidence changed")
    return data

def verify_method(binding,method,manifest,approval,*,root,approved_digest):
    policy=capability_policy(binding,method,manifest)
    if policy["status"]!="PASS":
        return policy
    blocked=dict(policy,status="BLOCKED",capability_status="UNKNOWN",reason="RAW_METHOD_EVIDENCE_REQUIRED")
    if not isinstance(approval,dict) or not isinstance(approved_digest,str) or content_digest(approval)!=approved_digest:
        return blocked
    root=Path(root).resolve(strict=True)
    entry=manifest["methods"][method]
    refs=entry.get("artifacts")
    if not isinstance(refs,dict) or set(refs)!={"manual","native_probe","readback"}:
        return blocked
    expected={"binding":binding,"method":method,"manifest_sha256":content_digest(manifest),
              "artifacts_sha256":content_digest(refs)}
    approvals=approval.get("methods",{})
    a=approvals.get(method) if isinstance(approvals,dict) else None
    if not isinstance(a,dict) or a.get("binding")!=expected or a.get("decision")!="APPROVE_METHOD":
        return blocked
    producer,reviewer=a.get("producer_worker"),a.get("reviewer_worker")
    if (not all(isinstance(v,str) and v.strip() for v in (producer,reviewer)) or producer==reviewer
            or a.get("reviewer_role") not in {"A02","A03","A07"}):
        return blocked
    try:
        for kind in ("manual","native_probe","readback"):
            ref=refs[kind]
            if ref.get("sha256")!=entry[kind+"_sha256"]:
                raise ValueError("method evidence digest mismatch")
            data=_load(root,ref)
            if not data:
                raise ValueError("empty method evidence")
            if kind!="manual":
                obj=json.loads(data)
                if (not isinstance(obj,dict) or obj.get("binding")!=binding or obj.get("method")!=method
                        or obj.get("status")!="PASS" or obj.get("producer_worker")!=producer
                        or not isinstance(obj.get("observation"),dict) or not obj["observation"]):
                    raise ValueError("native observation does not prove method binding")
    except (OSError,ValueError,TypeError,AttributeError):
        return dict(blocked,reason="RAW_METHOD_EVIDENCE_MISMATCH")
    return dict(policy,raw_evidence_verified=True,approval_digest=approved_digest)

def live_method_policy(binding,method):
    manifest=load_pinned_evidence()
    policy=capability_policy(binding,method,manifest)
    if policy["status"]!="PASS":
        return policy
    root=os.getenv("PAPER2SIMU_CAPABILITY_EVIDENCE_ROOT")
    path=os.getenv("PAPER2SIMU_CAPABILITY_APPROVAL")
    digest=os.getenv("PAPER2SIMU_CAPABILITY_APPROVAL_SHA256")
    if not root or not path or not digest or not Path(root).is_absolute() or not Path(path).is_absolute():
        return dict(policy,status="BLOCKED",capability_status="UNKNOWN",reason="INDEPENDENT_RAW_EVIDENCE_APPROVAL_REQUIRED")
    try:
        approval=json.loads(Path(path).read_bytes())
        return verify_method(binding,method,manifest,approval,root=root,approved_digest=digest)
    except (OSError,ValueError,TypeError):
        return dict(policy,status="BLOCKED",capability_status="UNKNOWN",reason="RAW_METHOD_EVIDENCE_MISMATCH")

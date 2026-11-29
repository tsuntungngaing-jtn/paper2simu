"""Anchored cross-thread evidence and fencing observations.

A verified receipt chain is not a distributed lock. No native permission,
resource release, ownership transfer or process termination is performed.
"""
from .review_authority import content_digest,require_authority,require_verified
from .receipt_evidence import load_receipt
from .readonly_dispatch import _read,_file_identity,project,verify_historical_dispatch,KINDS
from .journal_anchor import require_anchor
from .revision_transactions import active_segment
from .round10_workflow import cross_host_review
import math
import time

def cross_thread_consumption(transaction,plan,*,root,index,authority,provider_receipts,history=None):
    """Count only explicit adopted handoffs in the active anchored journal.
    Actual provider IDs are mapped by separately retained authenticated receipts.
    """
    require_authority(plan,index,authority)
    anchor=transaction.anchor()
    raw,events=_read(transaction.journal)
    require_anchor(anchor,task_id=plan["task_id"],
                   genesis_sha256=history.initial_plan_sha256 if history else content_digest(plan),
                   raw=raw,events=events,identity=_file_identity(transaction.journal.stat()),authority=authority)
    if history:
        active=active_segment(history,events,root,index,authority)
        if active["active_plan_sha256"]!=content_digest(plan):
            raise ValueError("inactive TRACE revision")
        events=active["events"]
    elif any(e.get("event")=="revision_activated" for e in events):
        raise ValueError("TRACE revision history required")
    view=project(plan,events,require_bindings=True)
    intents={e["dispatch_id"]:e for e in events if e.get("event")=="dispatch_intent"}
    unique_ops={}
    for e in events:
        if e.get("event") in KINDS:
            op=e.get("operation_id")
            if not isinstance(op,str) or not op or (op in unique_ops and unique_ops[op]!=e["event_id"]):
                raise ValueError("reused TRACE operation identity")
            unique_ops[op]=e["event_id"]
    for e in events:
        if e.get("event") in KINDS:
            verify_historical_dispatch(plan,e,root,index,authority)
    used=[]
    seen=set()
    receipt_ids=set()
    for e in events:
        if e.get("event")!="handoff_adopted" or e["event_id"] in seen:
            continue
        seen.add(e["event_id"])
        if e["handoff_id"] not in view["handoffs"]:
            raise ValueError("handoff not in anchored projection")
        ids=(e["producer_dispatch_id"],e["dispatch_id"])
        pair=[]
        for ident in ids:
            intent=intents.get(ident)
            if intent is None:
                raise ValueError("missing original host intent")
            r=load_receipt(root,index,provider_receipts.get(ident))
            b=r.get("host_binding",{})
            if any(b.get(k)!=intent.get(k) for k in ("task_id","node_id","revision_binding","resource_domain",
                       "dispatch_id","worker_id","thread_id","plan_sha256","role","operation_id","host_id","host_enrollment_sha256")):
                raise ValueError("actual provider receipt not bound to intent")
            if not intent.get("host_enrollment_sha256") or r.get("enrollment_sha256")!=intent["host_enrollment_sha256"]:
                raise ValueError("missing original enrollment binding")
            actual=r.get("actual_identity")
            if not isinstance(actual,dict) or any(not isinstance(actual.get(k),str) or not actual[k].strip() for k in
                  ("provider_id","provider_instance","worker_id","thread_id","call_id")):
                raise ValueError("actual provider identities required")
            if r.get("call_id")!=actual["call_id"]:
                raise ValueError("call identity mismatch")
            require_verified(authority,"round11_actual_provider_receipt",r)
            pair.append(actual)
        if (pair[0]["worker_id"]==pair[1]["worker_id"] or pair[0]["thread_id"]==pair[1]["thread_id"]):
            raise ValueError("not an independent cross-thread handoff")
        if pair[0]["call_id"]==pair[1]["call_id"] and pair[0]["provider_instance"]==pair[1]["provider_instance"]:
            raise ValueError("same provider call reused")
        actual_reviewer=None
        for field in ("send_receipt_id","read_receipt_id","review_receipt_id"):
            ident=e[field]
            if ident in receipt_ids:
                raise ValueError("handoff receipt replay")
            receipt_ids.add(ident)
            r=load_receipt(root,index,ident)
            if r.get("actual_producer")!=pair[0] or r.get("actual_consumer")!=pair[1]:
                raise ValueError("handoff actual identity mismatch")
            reviewer=r.get("actual_reviewer")
            if not isinstance(reviewer,dict) or any(not isinstance(reviewer.get(k),str) or not reviewer[k].strip()
                   for k in ("worker_id","thread_id","call_id","provider_instance")) or reviewer["worker_id"] in {p["worker_id"] for p in pair}:
                raise ValueError("actual independent reviewer required")
            if actual_reviewer is not None and reviewer!=actual_reviewer:
                raise ValueError("inconsistent actual handoff reviewer")
            actual_reviewer=reviewer
            require_verified(authority,"round11_cross_thread_"+field,r)
        if e.get("impact_receipt_id"):
            impact_id=e["impact_receipt_id"]
            if impact_id in receipt_ids:
                raise ValueError("impact receipt replay")
            receipt_ids.add(impact_id)
            impact=load_receipt(root,index,impact_id)
            if impact.get("decision")!="MATERIAL_CONSUMPTION" or impact.get("binding",{}).get("artifact_sha256")!=e["artifact_sha256"]:
                raise ValueError("missing material consumption proof")
            require_verified(authority,"round13_actual_consumption_impact",impact)
        used.append({"handoff_id":e["handoff_id"],"artifact_sha256":e["artifact_sha256"],
                     "producer":pair[0],"consumer":pair[1]})
    if transaction.anchor()!=anchor or transaction.journal.read_bytes()!=raw:
        raise ValueError("TRACE journal changed during verification")
    return {"status":"VERIFIED_HANDOFF_RECEIPTS" if used else "NO_VERIFIED_HANDOFF",
            "used":used,"native_execution_authorized":False}

def fenced_transfer_observation(original,target,*,authority,coordinator=None,now=None):
    """Read a separately enrolled coordinator's current fencing observation.
    Even matching evidence is a candidate; native admission must enforce the
    token at the protected resource. This module cannot grant it.
    """
    prior=cross_host_review(original,target,authority=authority)
    if prior["status"]!="CANDIDATE_DISTRIBUTED_FENCING_REQUIRED":
        return prior
    if coordinator is None:
        return {"status":"BLOCKED_FENCING_PROVIDER","authorized":False}
    old_epoch=original.get("fencing_epoch")
    old_owner=original.get("host_id")
    owner=target.get("host_id")
    if (type(old_epoch) is not int or old_epoch<1 or not isinstance(old_owner,str) or not old_owner
            or not isinstance(owner,str) or not owner or owner==old_owner):
        raise ValueError("original and target owner identities required")
    request={k:original[k] for k in ("task_id","case_id","resource_domain","operation_id","job_id",
                                    "case_started_at_unix","deadline_at_unix","input_sha256")}
    request.update(previous_owner=old_owner,target_owner=owner,previous_epoch=old_epoch)
    require_verified(authority,"round11_fencing_observation_permission",request)
    observation=coordinator.observe_current(dict(request))
    if not isinstance(observation,dict) or observation.get("binding")!=request:
        raise ValueError("fence observation binding mismatch")
    require_verified(authority,"round11_external_fencing_observation",observation)
    epoch=observation.get("epoch")
    now=time.time() if now is None else now
    stamp=observation.get("observed_at")
    expires=observation.get("expires_at")
    if (type(epoch) is not int or epoch<=old_epoch or observation.get("owner")!=owner
            or type(stamp) not in (int,float) or type(expires) not in (int,float)
            or not math.isfinite(stamp) or not math.isfinite(expires)
            or not 0<=now-stamp<=30 or not now<expires<=original["deadline_at_unix"]):
        return {"status":"BLOCKED_STALE_OR_CONFLICTING_FENCE","authorized":False}
    return {"status":"FENCE_OBSERVED_RESOURCE_ENFORCEMENT_REQUIRED","epoch":epoch,"authorized":False}

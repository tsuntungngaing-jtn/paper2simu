"""Explicit historical WORK migration, not a reset or a scientific acceptance."""
from .review_authority import ReviewAuthority, content_digest, require_verified
from .receipt_evidence import load_receipt
from .task_liveness import verify_completion_receipt

def _ancestors(node, nodes):
    found=set()
    pending=list(nodes[node]["depends_on"])
    while pending:
        n=pending.pop()
        if n not in found:
            found.add(n)
            pending.extend(nodes[n]["depends_on"])
    return found

def migrate_work(old,new,events,activation,*,root,index,authority):
    """Recheck every historical work projection and require a reviewed mapping
    from active blockers to new independent A03 gates. No completion is copied.
    All old transitive dependents must still wait for their mapped review.
    """
    kinds={"work_blocked","work_completed","work_unblocked"}
    work=[e for e in events if e["event"] in kinds]
    if not work:
        return None
    ident=activation.get("work_migration_receipt_id")
    if not ident or ident==activation.get("approval_receipt_id"):
        raise ValueError("historical work review migration required")
    receipt=load_receipt(root,index,ident)
    binding={"task_id":old["task_id"],"previous_plan_sha256":content_digest(old),
             "next_plan_sha256":content_digest(new),"historical_work_sha256":content_digest(work),
             "activation_id":activation["event_id"]}
    if receipt.get("binding")!=binding or receipt.get("decision")!="REVIEW_HISTORY_NO_CARRY_COMPLETION":
        raise ValueError("historical work migration binding mismatch")
    producer,reviewer=receipt.get("producer_worker"),receipt.get("reviewer_worker")
    if (not all(isinstance(v,str) and v.strip() for v in (producer,reviewer))
            or producer==reviewer or receipt.get("reviewer_role") not in {"A03","A07"}):
        raise ValueError("independent historical migration reviewer required")
    require_verified(authority,"round11_historical_review_migration",receipt)
    before={n["id"]:n for n in old["work_nodes"]}
    after={n["id"]:n for n in new["work_nodes"]}
    evidence=receipt.get("event_receipts")
    if not isinstance(evidence,dict) or set(evidence)!={e["event_id"] for e in work} or len(set(evidence.values()))!=len(work):
        raise ValueError("each historical WORK event requires distinct reviewed projection")
    if ident in evidence.values() or activation.get("approval_receipt_id") in evidence.values():
        raise ValueError("migration approval and historical projections must be distinct")
    old_authority=ReviewAuthority(content_digest(old),content_digest(index),authority.verify)
    blockers={}
    for event in work:
        node=event.get("node_id")
        if (node not in before or event.get("task_id")!=old["task_id"]
                or event.get("plan_sha256")!=content_digest(old)
                or event.get("revision_binding")!=before[node]["revision_binding"]
                or not event.get("evidence_refs")):
            raise ValueError("unbound historical work event")
        part=load_receipt(root,index,evidence[event["event_id"]])
        if part.get("event_projection")!=event:
            raise ValueError("historical WORK projection mismatch")
        require_verified(authority,"round11_historical_work_event",part)
        if event["event"]=="work_completed":
            verify_completion_receipt(old,event,root,index,old_authority)
        elif event["event"]=="work_blocked":
            blockers[node]=event
        else:
            if node not in blockers:
                raise ValueError("historical unblock without blocker")
            blockers.pop(node)
    # Recheck old graph semantics including independent completion receipts.
    from scripts.research_resume import work_progress
    work_progress(old,work,[],False,review_context=(root,index,old_authority),state_only=True)
    mapping=receipt.get("new_review_nodes")
    if not isinstance(mapping,dict) or set(mapping)!=set(blockers):
        raise ValueError("all active old blockers require explicit review gates")
    for node,gate in mapping.items():
        if gate not in after or after[gate]["owner_role"]!="A03" or after[gate]["operation_scope"]!="independent_review":
            raise ValueError("new independent A03 gate required")
        affected={i for i in before if i==node or node in _ancestors(i,before)}
        for i in affected-{gate}:
            if gate not in _ancestors(i,after):
                raise ValueError("new graph bypasses historical blocker")
    return {"status":"HISTORICAL_REVIEW_RETAINED_NEW_A03_REQUIRED",
            "receipt_id":ident,"old_work_event_ids":[e["event_id"] for e in work],
            "new_review_nodes":mapping,"completion_carried":False,"veto_cleared":False}

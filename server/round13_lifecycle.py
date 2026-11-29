"""Advance the original journal one independently authorized stage at a time.

No fabricated grants, no new journal, no inferred scientific completion.
The operator stages and independently approves each event projection and
operation grant. A gateway receipt proves provider observation, not approval.
"""
import hashlib
import json
from .review_authority import require_authority,require_verified,content_digest
from .receipt_evidence import load_receipt,load_retained_bytes
from .host_enrollment import request_binding
from .gateway_integration import gateway_authority
from .readonly_dispatch import _read,_file_identity,_append_checked,project
from .revision_transactions import active_segment
from .journal_anchor import require_anchor
from .task_liveness import verify_completion_receipt
from .round12_host_review import verified_worker_receipt,handoff_candidate,rereview_candidate

def _context(tx,plan,root,index,authority,history):
    tx.candidates(plan,root=root,index=index,authority=authority,history=history)
    anchor=tx.anchor()
    raw,events=_read(tx.journal)
    require_anchor(anchor,task_id=plan["task_id"],genesis_sha256=history.initial_plan_sha256 if history else content_digest(plan),
                   raw=raw,events=events,identity=_file_identity(tx.journal.stat()),authority=authority)
    segment=active_segment(history,events,root,index,authority)["events"] if history else events
    return anchor,segment

def _original(tx,plan,receipt_id,*,root,index,authority,gateway,history=None):
    authority=gateway_authority(authority,gateway)
    require_authority(plan,index,authority)
    anchor,segment=_context(tx,plan,root,index,authority,history)
    r=load_receipt(root,index,receipt_id)
    if not gateway.verify_receipt(r):
        raise ValueError("durable gateway receipt authentication failed")
    require_verified(authority,"round11_actual_provider_receipt",r)
    b=r["host_binding"]
    matches=[e for e in segment if e.get("event")=="dispatch_intent" and e.get("dispatch_id")==b.get("dispatch_id")]
    if len(matches)!=1:
        raise ValueError("unique canonical intent required")
    intent=matches[0]
    node=next(n for n in plan["work_nodes"] if n["id"]==intent["node_id"])
    if request_binding(intent,node,gateway.as_host())!=b:
        raise ValueError("gateway receipt not bound to canonical intent")
    actual=r["actual_identity"]
    obs=r["provider_observation"]
    life=r.get("lifecycle",{})
    start=life.get("start_intent",{})
    if (start.get("binding")!=b or start.get("thread_id")!=actual["thread_id"]
            or start.get("provider_instance")!=actual["provider_instance"]
            or start.get("input_sha256")!=obs.get("input_sha256")
            or obs.get("thread_id")!=actual["thread_id"] or obs.get("turn_id")!=actual["call_id"]
            or obs.get("status") not in {"completed","failed","interrupted"}):
        raise ValueError("original terminal/start evidence mismatch")
    view=project(plan,segment,require_bindings=True)["dispatches"][node["id"]]
    return authority,anchor,segment,intent,node,r,view

def _check_start(receipt,authority):
    life=receipt["lifecycle"]
    actual=receipt["actual_identity"]
    obs=receipt["provider_observation"]
    accepted=life.get("accepted")
    if (isinstance(accepted,dict) and accepted.get("thread_id")==actual["thread_id"]
            and accepted.get("turn_id")==actual["call_id"] and accepted.get("input_sha256")==obs["input_sha256"]
            and accepted.get("status") in {"inProgress","completed","failed","interrupted"}):
        return accepted
    recovered=life.get("recovered")
    if (isinstance(recovered,dict) and recovered.get("original_start_intent")==life["start_intent"]
            and recovered.get("provider_readback",{}).get("thread_id")==actual["thread_id"]
            and recovered["provider_readback"].get("turn_id")==actual["call_id"]
            and recovered["provider_readback"].get("input_sha256")==obs["input_sha256"]):
        require_verified(authority,"round13_thread_only_binding",recovered)
        return recovered["provider_readback"]
    raise ValueError("original provider accepted/start evidence unavailable")

def lifecycle_proposal(tx,plan,receipt_id,*,root,index,authority,gateway,history=None,artifacts=None):
    authority,anchor,segment,intent,node,r,view=_original(tx,plan,receipt_id,root=root,index=index,authority=authority,gateway=gateway,history=history)
    _check_start(r,authority)
    state=view["state"]
    kinds={"INTENT":"dispatch_ack","DISPATCHED":"dispatch_claim","CLAIMED":"dispatch_running",
           "OUTCOME_UNKNOWN":"dispatch_reconciled"}
    if state in {"OUTPUT_RECORDED","FAILED"}:
        return {"status":"TERMINAL_ALREADY_RECORDED","native_execution_authorized":False}
    terminal=r["provider_observation"]["status"]
    kind=("dispatch_output" if terminal=="completed" else "dispatch_failed") if state=="RUNNING" else kinds[state]
    key_material={"intent":intent["event_id"],"dispatch":intent["dispatch_id"],"stage":kind}
    if kind=="dispatch_reconciled":
        key_material["unknown_event_id"]=next(e["event_id"] for e in reversed(segment) if e.get("event")=="dispatch_unknown" and e.get("dispatch_id")==intent["dispatch_id"])
    key=content_digest(key_material)
    event={k:intent[k] for k in ("task_id","node_id","revision_binding","resource_domain","role","worker_id",
                  "thread_id","dispatch_id","plan_sha256","action")}
    event.update(event=kind,event_id="r13-"+key,receipt_id="r13-event-"+key,grant_id="r13-grant-"+key,
                 operation_id="r13-op-"+key,provider_receipt_id=receipt_id,actual_identity=r["actual_identity"])
    if kind=="dispatch_reconciled":
        event["restored_state"]=view["previous_state"]
    if kind=="dispatch_running":
        # Never synthesize a running observation from a terminal status.
        require_verified(authority,"round13_actual_started",{"intent":intent,"receipt":r})
    if kind=="dispatch_output":
        if not isinstance(artifacts,dict) or not artifacts:
            return {"status":"BLOCKED_OUTPUT_ARTIFACT_BINDING","native_execution_authorized":False}
        outputs=[x["text"].encode("utf-8") for x in r["provider_observation"]["outputs"]]
        for ident,digest in artifacts.items():
            raw=load_retained_bytes(root,index,ident)
            if hashlib.sha256(raw).hexdigest()!=digest or raw not in outputs:
                raise ValueError("artifact not exact actual gateway output")
        event["artifacts"]=dict(artifacts)
    if kind=="dispatch_failed":
        event["provider_terminal_status"]=terminal
    return {"status":"INDEPENDENT_STAGE_GRANT_AND_RECEIPT_REQUIRED","event":event,
            "journal_sha256":anchor.journal_sha256,"native_execution_authorized":False}

def append_lifecycle(tx,plan,event,*,gateway,root,index,authority,authenticate,ready_check,history=None):
    proposal=lifecycle_proposal(tx,plan,event["provider_receipt_id"],root=root,index=index,authority=authority,
                               gateway=gateway,history=history,artifacts=event.get("artifacts"))
    if proposal.get("event")!=event:
        raise ValueError("stage differs from original verified lifecycle projection")
    authority=gateway_authority(authority,gateway)
    require_verified(authority,"round13_stage_admission",event)
    if tx.anchor().journal_sha256!=proposal["journal_sha256"]:
        return {"status":"STALE_JOURNAL","native_execution_authorized":False}
    return tx.append(plan,event,root=root,approved_index=index,authority=authority,
                     authenticate=authenticate,ready_check=ready_check,revision_history=history)

def complete_work(tx,plan,event,*,root,index,authority,gateway,producer_id,reviewer_id,history=None):
    """Append independently reviewed completion to the SAME anchored journal."""
    if event.get("event")!="work_completed":
        raise ValueError("work completion event required")
    authority,anchor,segment,intent,node,p,view=_original(tx,plan,producer_id,root=root,index=index,
                                                         authority=authority,gateway=gateway,history=history)
    _,_,_,_,_,v,_=_original(tx,plan,reviewer_id,root=root,index=index,authority=authority,gateway=gateway,history=history)
    if (v["provider_observation"]["status"]!="completed" or view["state"]!="OUTPUT_RECORDED" or p["provider_observation"]["status"]!="completed"
            or p["actual_identity"]["worker_id"]==v["actual_identity"]["worker_id"]
            or p["actual_identity"]["thread_id"]==v["actual_identity"]["thread_id"]
            or v["host_binding"].get("role") not in {"A03","A05","A07"}
            or v["host_binding"].get("task_id")!=plan["task_id"] or v["host_binding"].get("plan_sha256")!=content_digest(plan)
            or event.get("node_id")!=node["id"] or event.get("task_id")!=plan["task_id"]):
        raise ValueError("independent actual review of current recorded output required")
    verify_completion_receipt(plan,event,root,index,authority)
    approval=load_receipt(root,index,event["review_receipt"])
    if (approval.get("producer_worker")!=p["actual_identity"]["worker_id"]
            or approval.get("reviewer_worker")!=v["actual_identity"]["worker_id"]
            or approval.get("reviewer_role")!=v["host_binding"]["role"]
            or approval.get("provider_receipts")!={"producer":producer_id,"reviewer":reviewer_id}
            or approval.get("artifact_sha256")!=view["artifacts"]):
        raise ValueError("completion approval does not bind actual identities and recorded artifacts")
    expected={"decision":"ACCEPT_COMPLETION","producer_receipt":producer_id,"node_id":node["id"],
              "plan_sha256":content_digest(plan),"artifact_sha256":view["artifacts"]}
    outputs=v["provider_observation"]["outputs"]
    if len(outputs)!=1 or json.loads(outputs[0]["text"])!=expected:
        raise ValueError("actual reviewer did not accept exact recorded artifacts")
    for ref in view["artifacts"]:
        if not gateway.prompt_contains(v["host_binding"],load_retained_bytes(root,index,ref).decode("utf-8")):
            raise ValueError("reviewer original input omits recorded artifact")
    if history:
        migration=active_segment(history,_read(tx.journal)[1],root,index,authority)
        if node["id"] in migration["migration_review_gates"]:
            veto=approval.get("previous_veto_artifact_id")
            candidate=rereview_candidate(plan,node["id"],producer_id,root=root,index=index,authority=authority,gateway=gateway,previous_veto_artifact_id=veto)
            require_verified(authority,"round13_review_migration_completion",{"candidate":candidate,"approval":approval})
    require_verified(authority,"round13_actual_completion",{"event":event,"approval":approval})
    from scripts.research_resume import work_progress
    def validate(events,raw,identity):
        require_anchor(anchor,task_id=plan["task_id"],genesis_sha256=history.initial_plan_sha256 if history else content_digest(plan),
                       raw=raw,events=events,identity=identity,authority=authority)
        if any(e.get("event_id")==event.get("event_id") for e in events):
            raise ValueError("completion event already used")
        current=active_segment(history,events,root,index,authority)["events"] if history else events
        before=work_progress(plan,current,[],False,review_context=(root,index,authority),state_only=True)
        if node["id"] not in before["ready"]:
            raise ValueError("work completion node not READY")
        after=work_progress(plan,current+[event],[],False,review_context=(root,index,authority),state_only=True)
        if node["id"] not in after["completed"]:
            raise ValueError("completion not independently accepted")
    return _append_checked(tx.journal,event,anchor.journal_sha256,validate,checkpoint_store=tx.store,journal_anchor=anchor)

def append_handoff(tx,plan,event,*,root,index,authority,gateway,producer_id,consumer_id,reviewer_id,authenticate,ready_check,history=None):
    authority=gateway_authority(authority,gateway)
    require_authority(plan,index,authority)
    anchor,segment=_context(tx,plan,root,index,authority,history)
    if event.get("event")!="handoff_adopted":
        raise ValueError("canonical handoff required")
    candidate=handoff_candidate(root=root,index=index,authority=authority,gateway=gateway,producer_id=producer_id,
                                consumer_id=consumer_id,reviewer_id=reviewer_id,artifact_id=event["artifact_id"])
    p,c,v=[_original(tx,plan,i,root=root,index=index,authority=authority,gateway=gateway,history=history)[5] for i in (producer_id,consumer_id,reviewer_id)]
    if (candidate["artifact_sha256"]!=event.get("artifact_sha256")
            or p["host_binding"]["dispatch_id"]!=event.get("producer_dispatch_id")
            or c["host_binding"]["dispatch_id"]!=event.get("dispatch_id")
            or p["host_binding"]["revision_binding"]!=event.get("producer_revision_binding")
            or c["host_binding"]["revision_binding"]!=event.get("revision_binding")
            or p["host_binding"]["plan_sha256"]!=content_digest(plan)
            or c["host_binding"]["plan_sha256"]!=content_digest(plan)):
        raise ValueError("candidate differs from canonical handoff")
    used_ids={e.get(k) for e in segment if e.get("event")=="handoff_adopted" for k in ("send_receipt_id","read_receipt_id","review_receipt_id")}
    for kind in ("send_receipt_id","read_receipt_id","review_receipt_id"):
        if event[kind] in used_ids:
            raise ValueError("cross-edge receipt replay")
        r=load_receipt(root,index,event[kind])
        if any(r.get("actual_"+k)!=candidate["actual_"+k] for k in ("producer","consumer","reviewer")):
            raise ValueError("handoff provider identity mismatch")
        require_verified(authority,"round11_cross_thread_"+kind,r)
    impact_id=event.get("impact_receipt_id")
    if not impact_id or impact_id in used_ids or impact_id in {event[k] for k in ("receipt_id","send_receipt_id","read_receipt_id","review_receipt_id")} or any(e.get("impact_receipt_id")==impact_id for e in segment):
        raise ValueError("distinct unreplayed impact receipt required")
    impact=load_receipt(root,index,impact_id)
    expected={"artifact_sha256":candidate["artifact_sha256"],"consumer_receipt":consumer_id,
              "consumer_output_sha256":content_digest(c["provider_observation"]["outputs"]),
              "reviewer_receipt":reviewer_id}
    if impact.get("binding")!=expected or impact.get("decision")!="MATERIAL_CONSUMPTION" or not isinstance(impact.get("reason"),str) or not impact["reason"].strip():
        raise ValueError("independent evidence of impact on downstream conclusion required")
    require_verified(authority,"round13_actual_consumption_impact",impact)
    require_verified(authority,"round13_canonical_handoff",{"candidate":candidate,"event":event,"impact":impact})
    if tx.anchor()!=anchor:
        return {"status":"STALE_JOURNAL","native_execution_authorized":False}
    return tx.append(plan,event,root=root,approved_index=index,authority=authority,
                     authenticate=authenticate,ready_check=ready_check,revision_history=history)

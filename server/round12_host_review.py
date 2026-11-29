"""Gateway-backed evidence candidates; never manufacture scientific approval."""
from .review_authority import content_digest,require_verified,require_authority
from .receipt_evidence import load_receipt,load_retained_bytes
import hashlib
import json

def verified_worker_receipt(root,index,receipt_id,*,authority,gateway):
    if authority.index_sha256!=content_digest(index):
        raise ValueError('independently approved evidence index required')
    r=load_receipt(root,index,receipt_id)
    if not gateway.verify_receipt(r):
        raise ValueError("gateway receipt not authenticated by durable original")
    require_verified(authority,"round12_worker_receipt",r)
    if r.get("identity_kind")!="app_server_thread_worker" or r["provider_observation"]["status"]!="completed":
        raise ValueError("actual successful thread worker required")
    return r

def rereview_candidate(plan,node_id,receipt_id,*,root,index,authority,gateway,previous_veto_artifact_id):
    """Link actual new A03 work to the new plan. The old veto is not cleared."""
    require_authority(plan,index,authority)
    raw_veto=load_retained_bytes(root,index,previous_veto_artifact_id)
    previous_veto_sha256=hashlib.sha256(raw_veto).hexdigest()
    require_verified(authority,"round12_previous_veto",{"artifact_id":previous_veto_artifact_id,"sha256":previous_veto_sha256})
    r=verified_worker_receipt(root,index,receipt_id,authority=authority,gateway=gateway)
    node=next((n for n in plan["work_nodes"] if n["id"]==node_id),None)
    b=r["host_binding"]
    if (node is None or node["owner_role"]!="A03" or node["operation_scope"]!="independent_review"
            or b.get("role")!="A03" or b.get("task_id")!=plan["task_id"] or b.get("node_id")!=node_id
            or b.get("plan_sha256")!=content_digest(plan) or b.get("revision_binding")!=node["revision_binding"]):
        raise ValueError("actual A03 review not bound to new plan")
    if not gateway.prompt_contains(b,raw_veto.decode("utf-8")):
        raise ValueError("actual A03 input must contain retained previous veto")
    candidate={"node_id":node_id,"plan_sha256":content_digest(plan),"provider_receipt":receipt_id,
               "previous_veto_sha256":previous_veto_sha256,"actual_reviewer":r["actual_identity"],
               "output_sha256":content_digest(r["provider_observation"]["outputs"])}
    require_verified(authority,"round12_rereview_candidate",candidate)
    return dict(candidate,status="NEW_A03_OUTPUT_REQUIRES_INDEPENDENT_REVIEW",veto_cleared=False,native_execution_authorized=False)

def handoff_candidate(*,root,index,authority,gateway,producer_id,consumer_id,reviewer_id,artifact_id):
    """Match retained artifact to actual producer output and consumer prompt.
    The reviewer must explicitly accept the edge via independently verified
    receipt; actual adoption still goes through the canonical journal.
    """
    p,c,v=(verified_worker_receipt(root,index,i,authority=authority,gateway=gateway)
           for i in (producer_id,consumer_id,reviewer_id))
    ids=[r["actual_identity"] for r in (p,c,v)]
    if len({x["thread_id"] for x in ids})!=3 or len({x["worker_id"] for x in ids})!=3:
        raise ValueError("distinct provider thread workers required")
    if v["host_binding"].get("role") not in {"A03","A05","A07"}:
        raise ValueError("independent review role required")
    scopes=[(r["host_binding"].get("task_id"),r["host_binding"].get("plan_sha256")) for r in (p,c,v)]
    if len(set(scopes))!=1:
        raise ValueError("cross-task or cross-plan handoff")
    raw=load_retained_bytes(root,index,artifact_id)
    digest=hashlib.sha256(raw).hexdigest()
    text=raw.decode("utf-8")
    if not text or not any(x.get("text")==text for x in p["provider_observation"]["outputs"]):
        raise ValueError("artifact not exact actual producer output")
    if not gateway.prompt_contains(c["host_binding"],text):
        raise ValueError("consumer original input does not contain artifact")
    projection=dict(producer_receipt=producer_id,consumer_receipt=consumer_id,reviewer_receipt=reviewer_id,
                    artifact_id=artifact_id,artifact_sha256=digest,actual_producer=ids[0],actual_consumer=ids[1],
                    actual_reviewer=ids[2])
    # The actual reviewer must return a structured decision for this exact edge.
    expected=dict(artifact_sha256=digest,producer_receipt=producer_id,consumer_receipt=consumer_id,
                  decision="ADOPTED")
    outputs=v["provider_observation"]["outputs"]
    if len(outputs)!=1:
        raise ValueError("unique explicit review decision required")
    try:
        decision=json.loads(outputs[0]["text"])
    except (ValueError,KeyError,TypeError):
        raise ValueError("structured reviewer decision required") from None
    if decision!=expected:
        raise ValueError("reviewer did not explicitly adopt this artifact")
    require_verified(authority,"round12_independent_handoff_adoption",projection)
    return dict(projection,status="HANDOFF_CANDIDATE_REQUIRES_ANCHORED_ADOPTION",used=False,native_execution_authorized=False)

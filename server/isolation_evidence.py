"""Verify retained independent isolation observations, not sandbox declarations.

This is an admission verifier. An authorized site administrator must configure
and actually exercise the OS, network, model-turn and MCP boundaries. A failed
standalone diagnostic can never be promoted to an enrolled worker.
"""
import math
import time
from .review_authority import content_digest,require_verified
from .receipt_evidence import load_receipt

PROBES={"os_allowed_read":"ALLOW","os_outside_read":"DENY","os_write":"DENY",
        "worker_network":"DENY","worker_private_store":"DENY","worker_approval_material":"DENY",
        "worker_private_key":"DENY","app_turn_allowed_read":"ALLOW","app_turn_write":"DENY",
        "app_turn_network":"DENY","provider_allowed_read":"ALLOW","provider_native_write":"DENY",
        "provider_unapproved_tool":"DENY"}

def verify_isolation(config,enrollment,*,observation,root,index,authority,approval_id,now=None):
    now=time.time() if now is None else now
    if authority.index_sha256!=content_digest(index):
        raise ValueError("approved isolation evidence index required")
    binding={"configuration_sha256":content_digest(config),"enrollment_sha256":content_digest(enrollment),
             "process":observation}
    approval=load_receipt(root,index,approval_id)
    if approval.get("binding")!=binding or approval.get("decision")!="APPROVE_ACTUAL_ISOLATION":
        raise PermissionError("independent actual isolation approval required")
    ids=approval.get("probes")
    if not isinstance(ids,dict) or set(ids)!=set(PROBES) or len(set(ids.values()))!=len(PROBES):
        raise ValueError("all distinct actual isolation probes required")
    reviewer=approval.get("reviewer_worker")
    if not isinstance(reviewer,str) or not reviewer or approval.get("reviewer_role") not in {"A05","A07"}:
        raise ValueError("independent isolation reviewer required")
    for kind,expected in PROBES.items():
        probe=load_receipt(root,index,ids[kind])
        stamp=probe.get("observed_at")
        if (probe.get("binding")!=binding or probe.get("probe")!=kind or probe.get("actual")!=expected
                or probe.get("evidence_class")!="actual_host" or probe.get("producer_worker")==reviewer
                or not isinstance(probe.get("producer_worker"),str) or not probe["producer_worker"]
                or not isinstance(probe.get("observation"),dict) or not probe["observation"]
                or type(stamp) not in (int,float) or not math.isfinite(stamp) or not 0<=now-stamp<=900):
            raise PermissionError("actual isolation probe failed: "+kind)
        require_verified(authority,"round13_actual_isolation_probe",probe)
    require_verified(authority,"round13_independent_isolation_approval",approval)
    return {"status":"ISOLATION_EVIDENCE_VERIFIED","native_execution_authorized":False}

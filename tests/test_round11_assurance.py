"""Offline assurance fixtures: no actual provider or native resources."""
import json
import pytest
from types import SimpleNamespace
from server.compatibility import capability_policy
from server.round11_assurance import fenced_transfer_observation
from server.host_enrollment import authorize, validate_reply, EnrolledHost, request_binding
from server.review_authority import ReviewAuthority,content_digest

def auth():
    return ReviewAuthority("a"*64,"b"*64,lambda k,v:True)

def test_fluent_method_capability_is_version_independent():
    b=dict(solver_family="fluent",solver_build="future",instance_id="x",provider_id="official",
           provider_build="build",execution_mode="session")
    e=dict(binding=b,methods={"read":dict(state="SUPPORTED",manual="actual manual",
           manual_sha256="a"*64,native_probe_sha256="b"*64,readback_sha256="c"*64,
           native_probe="PASS",readback="PASS"),"stop":{"state":"UNSUPPORTED"}})
    assert capability_policy(b,"read",e)["status"]=="PASS"
    assert capability_policy(b,"stop",e)["capability_status"]=="UNSUPPORTED"
    assert capability_policy(b,"solve",e)["capability_status"]=="UNKNOWN"
    assert capability_policy(dict(b,instance_id="y"),"read",e)["status"]=="BLOCKED"

def test_host_actual_ids_and_permission():
    e=dict(host_id="host",provider_id="provider",provider_instance="instance",
           deployment_receipt_id="dep",acl_receipt_id="acl",roles=["A01"],
           native_writes=False,provider_acl="READ_ONLY_ENFORCED",expires_at=1000)
    h=EnrolledHost(e,lambda b:None,lambda b:None)
    event=dict(task_id="t",node_id="n",revision_binding="r",resource_domain="local",
               dispatch_id="d",worker_id="logical-w",thread_id="logical-t",plan_sha256="a"*64,
               role="A01",operation_id="op",host_id="host",host_enrollment_sha256=content_digest(e))
    b=request_binding(event,{"operation_scope":"read_only"},h)
    authorize(h,b,auth(),now=1)
    with pytest.raises(ValueError): authorize(h,dict(b,role="A04"),auth(),now=1)
    with pytest.raises(ValueError): authorize(h,b,auth(),now=1000)
    with pytest.raises(ValueError): request_binding(dict(event,host_id="other"),{"operation_scope":"read_only"},h)
    with pytest.raises(ValueError,match="identities"):
        validate_reply(h,b,json.dumps(dict(host_binding=b,call_id="call")).encode(),auth())
    r=dict(host_binding=b,call_id="call",receipt_id="receipt",enrollment_sha256=content_digest(e),
           actual_identity=dict(provider_id="provider",provider_instance="instance",
                                worker_id="actual-w",thread_id="actual-t",call_id="call"))
    assert validate_reply(h,b,json.dumps(r).encode(),auth())["actual_identity"]["thread_id"]=="actual-t"

def test_fence_never_grants_write():
    o=dict(task_id="t",case_id="c",resource_domain="solver",operation_id="op",job_id="job",
           deadline_at_unix=14500,case_started_at_unix=100,input_sha256="a"*64,
           native_stop_verified=True,resource_released=True,host_id="old",fencing_epoch=3)
    t=dict(o,host_id="new")
    assert fenced_transfer_observation(o,t,authority=auth())["status"]=="BLOCKED_FENCING_PROVIDER"
    c=SimpleNamespace(observe_current=lambda b:dict(binding=b,epoch=4,owner="new",observed_at=120,expires_at=180))
    r=fenced_transfer_observation(o,t,authority=auth(),coordinator=c,now=125)
    assert r["status"]=="FENCE_OBSERVED_RESOURCE_ENFORCEMENT_REQUIRED" and not r["authorized"]
    c.observe_current=lambda b:dict(binding=b,epoch=3,owner="new",observed_at=120,expires_at=180)
    assert fenced_transfer_observation(o,t,authority=auth(),coordinator=c,now=125)["status"]=="BLOCKED_STALE_OR_CONFLICTING_FENCE"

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


def test_anchored_cross_thread_real_identity_mapping(tmp_path):
    # Synthetic provider fixture, real retained bytes and original journal replay.
    import hashlib
    from test_readonly_dispatch import node,event,store,receipt,fixture_anchor
    from server.round11_assurance import cross_thread_consumption
    p=dict(task_id="t",work_schema="work-nodes/2",work_nodes=[node("n"),node("m","A03")])
    sha=content_digest(p)
    idx={}
    data=b"synthetic extracted source"
    store(tmp_path,idx,"artifact",data)
    digest=hashlib.sha256(data).hexdigest()
    events=[]
    actual=[]
    refs={}
    for i,(n,role) in enumerate((("n","A01"),("m","A03"))):
        common=dict(node_id=n,role=role,worker_id="logical-w"+str(i),thread_id="logical-t"+str(i),
                    dispatch_id="d"+str(i),plan_sha256=sha)
        host=dict(host_id="host",host_enrollment_sha256="f"*64)
        a=dict(provider_id="provider",provider_instance="instance",worker_id="worker"+str(i),
               thread_id="thread"+str(i),call_id="call"+str(i))
        actual.append(a)
        for k,kind in enumerate(("dispatch_intent","dispatch_ack","dispatch_claim","dispatch_running")):
            e=event(kind,n+str(k),**common,**(host if k==0 else {}))
            events.append(e)
            receipt(tmp_path,idx,e)
            if k==0:
                rid="provider-"+n
                refs[e["dispatch_id"]]=rid
                fields=("task_id","node_id","revision_binding","resource_domain","dispatch_id","worker_id",
                        "thread_id","plan_sha256","role","operation_id","host_id","host_enrollment_sha256")
                store(tmp_path,idx,rid,dict(receipt_id=rid,host_binding={k:e[k] for k in fields},
                      enrollment_sha256="f"*64,actual_identity=a,call_id=a["call_id"]))
        if i==0:
            e=event("dispatch_output","out",**common,artifacts={"artifact":digest})
            events.append(e)
            receipt(tmp_path,idx,e)
    common=dict(node_id="m",role="A03",worker_id="logical-w1",thread_id="logical-t1",
                dispatch_id="d1",plan_sha256=sha)
    e=event("handoff_adopted","handoff",**common,handoff_id="h",producer_node_id="n",
            producer_dispatch_id="d0",producer_worker_id="logical-w0",producer_thread_id="logical-t0",
            producer_revision_binding="r",producer_plan_sha256=sha,artifact_id="artifact",artifact_sha256=digest,
            consumer_input_sha256=digest,disposition="ADOPTED",reviewer_worker_id="logical-review",
            send_receipt_id="send",read_receipt_id="read",review_receipt_id="review")
    receipt(tmp_path,idx,e)
    fields=("handoff_id","task_id","revision_binding","plan_sha256","producer_revision_binding","producer_plan_sha256",
            "producer_dispatch_id","dispatch_id","artifact_id","artifact_sha256","producer_worker_id",
            "producer_thread_id","worker_id","thread_id","reviewer_worker_id")
    reviewer=dict(worker_id="reviewer",thread_id="reviewer-thread",call_id="reviewer-call",provider_instance="instance")
    for field in ("send_receipt_id","read_receipt_id","review_receipt_id"):
        rid=e[field]
        store(tmp_path,idx,rid,dict(receipt_id=rid,receipt_kind=field,handoff_binding={k:e[k] for k in fields},
              actual_producer=actual[0],actual_consumer=actual[1],actual_reviewer=reviewer))
    events.append(e)
    j=tmp_path/"journal"
    j.write_text("".join(json.dumps(v)+"\n" for v in events),encoding="utf-8")
    anchor=fixture_anchor(j,p)
    tx=SimpleNamespace(journal=j,anchor=lambda:anchor)
    def authority():
        return ReviewAuthority(sha,content_digest(idx),lambda k,v:True)
    def verify():
        return cross_thread_consumption(tx,p,root=tmp_path,index=idx,authority=authority(),provider_receipts=refs)
    result=verify()
    assert len(result["used"])==1 and result["used"][0]["consumer"]["thread_id"]=="thread1"
    # Even a permissive fixture verifier cannot paper over mismatched identity.
    r=json.loads((tmp_path/"read").read_bytes())
    r["actual_consumer"]=dict(actual[1],thread_id="impostor")
    store(tmp_path,idx,"read",r)
    with pytest.raises(ValueError,match="actual identity mismatch"):
        verify()


def test_isolated_candidate_matches_only_fresh_separate_identity(tmp_path, monkeypatch):
    # Exercise the archived round-11 contract with its matching runtime.
    import server
    monkeypatch.setattr(server, "__version__", "0.6.4-dev")
    import hashlib
    from server.deployment_identity import verify_isolated_candidate,REQUIRED
    p=tmp_path/"source"
    p.write_bytes(b"fixture")
    groups={g:{"source":hashlib.sha256(p.read_bytes()).hexdigest()} for g in REQUIRED}
    from server import __version__
    live=dict(runtime_id="candidate",runtime_source_sha256="a"*64,paper2simu_version=__version__,
              provider="fixture",transport="stdio",solver_build="NOT_INSTALLED",
              execution_contract="read-only",role_bundle_sha256="b"*64,skill_sha256="c"*64)
    candidate=dict(host_id="host",process_birth_id="pid-birth",endpoint_id="isolated-endpoint",
                   profile_id="profile",workspace_id="workspace",production_runtime_id="production",production_access=False)
    m=dict(display_version="0.6.4-dev",commit="a"*40,groups=groups,live_runtime=live,isolated_candidate=candidate)
    obs=dict(live,isolated_candidate=candidate,observed_at_unix=10)
    assert verify_isolated_candidate(m,tmp_path,"a"*40,obs,authority=auth(),now=11)["status"]=="ISOLATED_CANDIDATE_IDENTITY_MATCH"
    with pytest.raises(ValueError,match="stale"):
        verify_isolated_candidate(m,tmp_path,"a"*40,obs,authority=auth(),now=100)
    assert verify_isolated_candidate(m,tmp_path,"a"*40,dict(obs,runtime_id="production"),authority=auth(),now=11)["status"]=="LIVE_RUNTIME_MISMATCH"

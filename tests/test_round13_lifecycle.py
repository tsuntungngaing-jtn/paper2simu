"""Canonical lifecycle regression with an explicit synthetic provider/authority."""
import hashlib
import json
import time
from server.host_gateway import HostGateway
from server.host_enrollment import EnrolledHost,request_binding
from server.review_authority import ReviewAuthority,content_digest
from server.research_transaction import ResearchTransaction
from server.checkpoint_store import CheckpointStore
from server.dynamic_evidence import approve_delta
from test_readonly_dispatch import node,event,receipt,store,fixture_anchor

class FixtureClient:
    def __init__(self):
        self.threads={}
        self.count=0
    def start_thread(self,cwd):
        self.count+=1
        return "fixture-thread-"+str(self.count)
    def start_turn(self,t,p):
        self.threads[t]=p
        return t+"-turn"
    def start_observation(self,t,v):
        return dict(thread_id=t,turn_id=v,status="inProgress",input_sha256=hashlib.sha256(self.threads[t].encode()).hexdigest())
    def read_turn(self,t,v):
        p=self.threads[t]
        text="producer evidence" if p=="produce" else p.split("\n",1)[1]
        return dict(thread_id=t,turn_id=v,status="completed",input_sha256=hashlib.sha256(p.encode()).hexdigest(),
                    outputs=[{"id":"fixture-output","text":text}])

def test_gateway_lifecycle_and_independent_completion(tmp_path):
    p=dict(task_id="t",work_schema="work-nodes/2",work_nodes=[node("n"),node("review",role="A07",operation_scope="independent_review",required_artifacts=["review-artifact"])])
    sha=content_digest(p)
    journal=tmp_path/"journal"
    journal.write_bytes(b"")
    idx={}
    store_obj=CheckpointStore.initialize(tmp_path/"checkpoint.sqlite",fixture_anchor(journal,p),ReviewAuthority(sha,content_digest(idx),lambda k,v:True))
    tx=ResearchTransaction(journal,store_obj)
    def auth():
        return ReviewAuthority(sha,content_digest(idx),lambda k,v:store_obj.verify_checkpoint(v) if k=="journal_checkpoint" else True)
    e=dict(host_id="h",provider_id="codex-app-server",provider_instance="fixture-provider",roles=["A01","A07"],
           deployment_receipt_id="dep",acl_receipt_id="acl",native_writes=False,provider_acl="READ_ONLY_ENFORCED",expires_at=time.time()+1000)
    placeholder=EnrolledHost(e,lambda b:None,lambda b:None)
    def intent(ident,n,role,scope):
        return event("dispatch_intent",ident,node_id=n,role=role,worker_id="w-"+n,thread_id="th-"+n,
            dispatch_id="d-"+n,plan_sha256=sha,action=scope,host_id="h",host_enrollment_sha256=content_digest(e))
    a=intent("intent-a","n","A01","read_only")
    b=intent("intent-b","review","A07","independent_review")
    binding_a=request_binding(a,p["work_nodes"][0],placeholder)
    binding_b=request_binding(b,p["work_nodes"][1],placeholder)
    cwd=tmp_path/"worker"
    cwd.mkdir()
    g=HostGateway(tmp_path/"gateway.db",enrollment=e,roster={binding_a["idempotency_key"]:dict(binding=binding_a,prompt="produce")},
                  authority=auth(),client=FixtureClient(),cwd=cwd,receipt_key=b"f"*32)
    def append_kw():
        return dict(root=tmp_path,approved_index=idx,authenticate=lambda e,r:True,ready_check=lambda p,es,n:True,authority=auth())
    def dispatch(i):
        receipt(tmp_path,idx,i)
        result=tx.dispatch_gateway(p,i,gateway=g,**append_kw())
        assert result["status"]=="HOST_REPLY_REQUIRES_STAGING_AND_REVIEW"
        delta=result["staged_delta"]
        approval=dict(binding=dict(old_index_sha256=content_digest(idx),delta_sha256=content_digest(delta),
             new_index_sha256=content_digest(dict(idx,**delta)),plan_sha256=sha),decision="APPROVE_INDEX_DELTA",
             producer_worker="source",reviewer_worker="independent",reviewer_role="A07")
        idx.update(approve_delta(tmp_path,idx,delta,approval,auth())["index"])
        return next(iter(delta))
    producer=dispatch(a)
    unknown=event("dispatch_unknown","unknown",**{k:a[k] for k in ("node_id","role","worker_id","thread_id","dispatch_id","plan_sha256","action")})
    receipt(tmp_path,idx,unknown)
    assert tx.append(p,unknown,**append_kw())["status"]=="RECORDED"
    store(tmp_path,idx,"artifact",b"producer evidence")
    def advance(r,artifacts):
        events=[]
        while True:
            proposal=tx.gateway_lifecycle_proposal(p,r,root=tmp_path,index=idx,authority=auth(),gateway=g,artifacts=artifacts)
            if proposal["status"]=="TERMINAL_ALREADY_RECORDED":
                return events
            ev=proposal["event"]
            receipt(tmp_path,idx,ev)
            result=tx.append_gateway_lifecycle(p,ev,root=tmp_path,index=idx,authority=auth(),gateway=g,
                     authenticate=lambda e,r:True,ready_check=lambda p,es,n:True)
            assert result["status"]=="RECORDED"
            events.append(ev["event"])
    artifacts={"artifact":idx["artifact"]["sha256"]}
    assert advance(producer,artifacts)==["dispatch_reconciled","dispatch_ack","dispatch_claim","dispatch_running","dispatch_output"]
    decision=dict(decision="ACCEPT_COMPLETION",producer_receipt=producer,node_id="n",plan_sha256=sha,artifact_sha256=artifacts)
    prompt="producer evidence\n"+json.dumps(decision)
    assert g.extend_roster({binding_b["idempotency_key"]:dict(binding=binding_b,prompt=prompt)},new_authority=auth())["status"]=="APPROVED_ADDITIVE_ROSTER"
    reviewer=dispatch(b)
    store(tmp_path,idx,"review-artifact",json.dumps(decision).encode())
    assert advance(reviewer,{"review-artifact":idx["review-artifact"]["sha256"]})[-1]=="dispatch_output"
    pa=json.loads(g.lookup_original(binding_a));rv=json.loads(g.lookup_original(binding_b))
    complete=dict(event="work_completed",event_id="work-a",task_id="t",node_id="n",plan_sha256=sha,revision_binding="r",
                  evidence_refs=["artifact"],review_receipt="review-proof")
    proof=dict(receipt_id="review-proof",task_id="t",node_id="n",plan_sha256=sha,revision_binding="r",decision="ACCEPT_COMPLETION",
               evidence_refs=["artifact"],artifact_sha256=artifacts,producer_role="A01",reviewer_role="A07",
               producer_worker=pa["actual_identity"]["worker_id"],reviewer_worker=rv["actual_identity"]["worker_id"],
               provider_receipts={"producer":producer,"reviewer":reviewer})
    store(tmp_path,idx,"review-proof",proof)
    assert tx.complete_gateway_work(p,complete,root=tmp_path,index=idx,authority=auth(),gateway=g,producer_id=producer,reviewer_id=reviewer)["status"]=="RECORDED"
    assert tx.anchor().sequence==13
    assert g.client.count==2
    assert tx.candidates(p,root=tmp_path,index=idx,authority=auth())["candidates"]==[]

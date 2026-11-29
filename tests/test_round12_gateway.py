"""Protocol/gateway fixtures; no actual login or commercial solver."""
import json
import hashlib
import time
from types import SimpleNamespace
import pytest
from server.host_gateway import HostGateway
from server.review_authority import ReviewAuthority,content_digest

def fixture(tmp_path,client):
    cwd=tmp_path/"worker"
    cwd.mkdir()
    e=dict(host_id="h",provider_id="codex-app-server",provider_instance="p",roles=["A01"],
           native_writes=False,provider_acl="READ_ONLY_ENFORCED",expires_at=time.time()+1000)
    roster={}
    bindings=[]
    for i in range(5):
        b=dict(task_id="t",plan_sha256="a"*64,dispatch_id="d"+str(i),operation_id="op"+str(i),
               host_id="h",host_enrollment_sha256=content_digest(e),role="A01",scope="read_only")
        k=content_digest({x:b[x] for x in ("task_id","plan_sha256","dispatch_id","operation_id","host_id")})
        b["idempotency_key"]=k
        roster[k]=dict(binding=b,prompt="Read isolated fixture")
        bindings.append(b)
    auth=ReviewAuthority("a"*64,"b"*64,lambda k,v:True)
    g=HostGateway(tmp_path/"gateway.db",enrollment=e,roster=roster,authority=auth,
                  client=client,cwd=cwd,receipt_key=b"x"*32)
    return g,bindings

def test_original_lookup_no_replay_and_authenticated_receipt(tmp_path):
    calls=[]
    terminal=[False]
    def start(cwd):
        calls.append("thread")
        return "provider-thread"
    def turn(t,p):
        calls.append("turn")
        return "provider-turn"
    def read(t,v):
        calls.append("read")
        return dict(thread_id=t,turn_id=v,status="completed" if terminal[0] else "inProgress",outputs=[],input_sha256=hashlib.sha256(b"Read isolated fixture").hexdigest())
    g,b=fixture(tmp_path,SimpleNamespace(start_thread=start,start_turn=turn,read_turn=read))
    with pytest.raises(ValueError,match="not terminal"):
        g.invoke_readonly(b[0])
    terminal[0]=True
    r=json.loads(g.lookup_original(b[0]))
    assert g.verify_receipt(r)
    assert r["actual_identity"]["call_id"]=="provider-turn"
    assert calls==["thread","turn","read","read"]
    with pytest.raises(ValueError,match="lookup only"):
        g.invoke_readonly(b[0])
    assert not g.verify_receipt(dict(r,call_id="fake"))
    with pytest.raises(PermissionError):
        g.invoke_readonly(dict(b[1],role="A04"))

def test_unknown_retains_slot_and_fourth_denied(tmp_path):
    calls=[]
    def lost(cwd):
        calls.append(1)
        raise OSError("lost start reply")
    g,b=fixture(tmp_path,SimpleNamespace(start_thread=lost))
    for x in b[:3]:
        with pytest.raises(OSError):
            g.invoke_readonly(x)
    with pytest.raises(PermissionError,match="three outstanding"):
        g.invoke_readonly(b[3])
    with pytest.raises(ValueError,match="unresolved"):
        g.lookup_original(b[0])
    assert len(calls)==3

def test_thread_only_original_lookup(tmp_path):
    attempts=[]
    observed=dict(thread_id="thread-original",turn_id="turn-original",status="completed",outputs=[],
                  input_sha256=hashlib.sha256(b"Read isolated fixture").hexdigest())
    def lost(thread,prompt):
        attempts.append((thread,prompt))
        raise OSError("lost actual start response")
    g,b=fixture(tmp_path,SimpleNamespace(start_thread=lambda cwd:"thread-original",start_turn=lost,
            discover_original_turn=lambda thread:dict(observed),read_turn=lambda t,v:dict(observed)))
    with pytest.raises(OSError):
        g.invoke_readonly(b[0])
    # Wrong input must not bind; independent approval must also succeed.
    g.client.discover_original_turn=lambda thread:dict(observed,input_sha256="bad")
    with pytest.raises(ValueError,match="unique original"):
        g.lookup_original(b[0])
    g.client.discover_original_turn=lambda thread:dict(observed)
    old=g.authority
    g.authority=ReviewAuthority(old.plan_sha256,old.index_sha256,lambda k,v:k!="round13_thread_only_binding")
    with pytest.raises(ValueError,match="binding"):
        g.lookup_original(b[0])
    g.authority=old
    r=json.loads(g.lookup_original(b[0]))
    assert g.verify_receipt(r) and r["lifecycle"]["recovered"]["provider_readback"]==observed
    assert r["actual_identity"]["call_id"]=="turn-original" and len(attempts)==1

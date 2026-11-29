"""Offline host adapter and resource routing only."""
import asyncio
import time
import pytest
from types import SimpleNamespace
from server.native_readonly_provider import inspect_method
from server.fenced_resource import FencedResource
from server.fixture_fence_service import route
from server.review_authority import ReviewAuthority

def test_native_write_and_unproven_method_blocked(tmp_path):
    auth=ReviewAuthority("p","i",lambda k,v:True)
    kw=dict(session=None,binding={"solver_family":"fluent","solver_build":"any"},arguments={},manifest=None,
            approval=None,root=tmp_path,approved_digest="",authority=auth,observe_session=lambda s:None,request_id="one")
    with pytest.raises(PermissionError):
        asyncio.run(inspect_method(method="run_code",**kw))
    result=asyncio.run(inspect_method(method="get_state",**kw))
    assert result["status"]=="BLOCKED" and not result["execution_performed"]

def test_fixture_transfer_lookup_after_lost_reply(tmp_path):
    auth=ReviewAuthority("p","i",lambda k,v:True)
    f=FencedResource(tmp_path/"store.sqlite",authority=auth,resource_domain="fixture:one")
    now=time.time()
    b=dict(task_id="t",case_id="c",resource_domain="fixture:one",operation_id="op",job_id="job",
           case_started_at_unix=now-1,deadline_at_unix=now+100,input_sha256="a"*64)
    old=f.create(b,"a",now+50)
    terminal=dict(binding=dict(binding=b,owner="a",epoch=1),terminal_verified=True,resource_released=True)
    request=dict(binding=b,previous_owner="a",previous_epoch=1,expires=now+80,terminal_receipt=terminal,request_id="transfer-1")
    token=route(f,"b","transfer",request)
    assert route(f,"b","transfer",request)==token
    assert route(f,"b","lookup",dict(binding=b,request_id="transfer-1"))["token"]==token
    with pytest.raises(PermissionError):
        route(f,"a","lookup",dict(binding=b,request_id="transfer-1"))
    with pytest.raises(PermissionError):
        route(f,"a","write",dict(token=old,request_id="stale",value=1))
    assert route(f,"b","write",dict(token=token,request_id="fresh",value=1))["status"]=="FIXTURE_WRITE_RECORDED"
    with pytest.raises(PermissionError):
        route(f,"b","run_code",{})

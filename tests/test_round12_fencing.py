import time
from concurrent.futures import ThreadPoolExecutor
import pytest
from server.fenced_resource import FencedResource
from server.review_authority import ReviewAuthority

def test_atomic_fence_transfer_and_stale_write(tmp_path):
    auth=ReviewAuthority("a"*64,"b"*64,lambda k,v:True)
    f=FencedResource(tmp_path/"private.db",authority=auth,resource_domain="fixture:one")
    now=time.time()
    b=dict(task_id="t",case_id="c",resource_domain="fixture:one",operation_id="op",job_id="job",
           case_started_at_unix=now-10,deadline_at_unix=now+100,input_sha256="a"*64)
    token=f.create(b,"host-a",now+50)
    assert f.write_fixture(token,actor="host-a",request_id="one",value="test")["status"]=="FIXTURE_WRITE_RECORDED"
    assert f.write_fixture(token,actor="host-a",request_id="one",value="test")["status"]=="ALREADY_RECORDED"
    with pytest.raises(ValueError):
        f.write_fixture(token,actor="host-a",request_id="one",value="different")
    receipt=dict(binding=dict(binding=b,owner="host-a",epoch=1),terminal_verified=True,resource_released=True)
    def contend(owner):
        try:
            return f.transfer(b,previous_owner="host-a",previous_epoch=1,target_owner=owner,
                              expires=now+80,terminal_receipt=receipt)
        except PermissionError:
            return None
    with ThreadPoolExecutor(max_workers=2) as pool:
        tokens=list(pool.map(contend,["host-b","host-c"]))
    winners=[t for t in tokens if t]
    assert len(winners)==1 and winners[0]["epoch"]==2
    with pytest.raises(PermissionError):
        f.write_fixture(token,actor="host-a",request_id="stale",value=1)
    assert f.write_fixture(winners[0],actor=winners[0]["owner"],request_id="fresh",value=2)["status"]=="FIXTURE_WRITE_RECORDED"
    with pytest.raises(ValueError):
        f.transfer(dict(b,deadline_at_unix=now+200),previous_owner="host-a",previous_epoch=1,
                   target_owner="host-d",expires=now+80,terminal_receipt=receipt)
    with pytest.raises(ValueError):
        FencedResource(tmp_path/"other.db",authority=auth,resource_domain="production")

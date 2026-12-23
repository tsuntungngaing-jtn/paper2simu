import copy
import time

import pytest

from server import unreleased_revision as u


@pytest.fixture
def build(tmp_path,monkeypatch):
    folder=tmp_path/".paper2simu-local"/"revision-test"
    folder.mkdir(parents=True)
    start=time.time_ns()-1000
    end=start+14400*10**9
    base=dict(paper="p",case_id="c",operation_id="op",solver="comsol",
              workflow_owner="owner",workflow_boot={"started_ns":1},
              first_submit_ns=start, deadline_ns=end,watch_end_tick=100,
              input_sha256="abc",state="CLOSED",submissions=1,job_root_pid=1,job_created=1.0)
    proof=dict(reason="DISARMED",token="a"*32,pid=9,end_tick=90,deadline_ns=end)
    u.files.publish(folder/("guard-"+proof["token"]+".json"),proof)
    source=folder/"NativeRecipe.java"
    source.write_bytes(b"revision")
    stamp=u.files._hash(source)
    u.files.publish(folder/"plan.json",dict(case_sha256=stamp))
    row=dict(base,folder=str(folder),revision_of="abc",input_sha256=stamp,
             evidence={"parent_job":[1,1.0]},guard=dict(proof,state="DISARMED",receipt=proof,job_root_pid=2),
             job_root_pid=2,job_created=2.0,submissions=0,state="FAILED",active_at_close=0,
             exit_code=1,save_receipt_present=False,started_ns=start+1,
             empty_observed_ns=start+2,finished_ns=start+3)
    monkeypatch.setattr(u.windows_job,"process_identity",lambda pid: None)
    return base,row,folder


def test_preserve_raw_history_and_clock(tmp_path,build):
    base,row,_=build
    assert u.submitted(tmp_path,[base,row])==[base,row]
    u.seal(row)
    later=dict(base,input_sha256="new",job_root_pid=3)
    raw=[base,row,later]
    frozen=copy.deepcopy(raw)
    assert u.submitted(tmp_path,raw)==[base,later]
    assert raw==frozen


@pytest.mark.parametrize("field,value",[("submissions",1),("workflow_owner","other"),("active_at_close",1),
    ("stop_requested_ns",10),("watch_end_tick",101),("deadline_ns",999),("save_receipt_present",True),
    ("ready",{}),("exit_code",0)])
def test_inconsistent_preparation(tmp_path,build,field,value):
    base,row,_=build
    row[field]=value
    u.seal(row)
    if "unreleased_sha256" not in row:
        assert u.submitted(tmp_path,[base,row])==[base,row]
    else:
        with pytest.raises(ValueError):
            u.submitted(tmp_path,[base,row])


@pytest.mark.parametrize("name",["release.json","ready.json","NativeRecipe.java","plan.json","unreleased-revision.json"])
def test_changed_receipt(tmp_path,build,name):
    base,row,folder=build
    u.seal(row)
    (folder/name).write_bytes(b"{}")
    with pytest.raises((ValueError,KeyError)):
        u.submitted(tmp_path,[base,row])


def test_live_worker(tmp_path,build,monkeypatch):
    base,row,_=build
    u.seal(row)
    monkeypatch.setattr(u.windows_job,"process_identity",lambda pid:2.0)
    with pytest.raises(ValueError):
        u.submitted(tmp_path,[base,row])

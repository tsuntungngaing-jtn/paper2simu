"""Fault injection on the ordinary queue, with a real temporary coordinator."""
from pathlib import Path
import pytest
from test_dt020_unattended_history import local_history, release_original, start_runtime


def test_dead_reserved_submitter_does_not_stall_second_enrolled_root(local_history):
    import json
    import subprocess
    import sys

    root, coordinator, old, _, _ = local_history
    release_original(coordinator, old, "terminal")
    peer = root.parent / "peer"
    peer.mkdir()
    coordinator.register_root(peer)
    script = """
import json, sys
from concurrent.futures import Future
from unittest.mock import patch
from server.runtime import Runtime
runtime = Runtime(output_root=sys.argv[1])
with patch.object(runtime.executor, 'submit', return_value=Future()):
    print(json.dumps(runtime.submit_study('std1','m',operation_id='child-op',task_case_id='child-case')))
"""
    child = subprocess.run([sys.executable, "-c", script, str(root)],
                           check=True, capture_output=True, text=True, timeout=30)
    first = json.loads(child.stdout)
    assert first["success"], first
    original = root / "job-manifests" / (first["job_id"] + ".json")
    raw = original.read_bytes()
    assert not coordinator.get(operation_id="child-op")["released"]
    calls = []
    runtime = start_runtime(peer, calls)
    try:
        result = runtime.submit_study("std1","m",operation_id="peer-op",task_case_id="peer-case")
        assert result["success"], result
    finally:
        runtime.executor.shutdown()
    assert calls == ["std1"]
    assert coordinator.get(operation_id="child-op")["proof"]["never_started"] is True
    assert original.read_bytes() == raw


@pytest.mark.parametrize("fault", ["write", "replace", "shutdown", "enqueue_then_raise"])
def test_dispatch_refusal_releases_only_unstarted_claim(local_history, monkeypatch, fault):
    root, c, old_claim, path, _ = local_history
    release_original(c, old_claim, "terminal")
    calls = []
    rt = start_runtime(root, calls)
    submit = rt.executor.submit
    def refuse(fn):
        submit(fn)
        raise RuntimeError("lost submit response")
    with monkeypatch.context() as m:
        if fault == "write":
            m.setattr(rt, "_persist", lambda jid: (_ for _ in ()).throw(OSError("write")))
        elif fault == "replace":
            m.setattr(Path, "replace", lambda *args: (_ for _ in ()).throw(OSError("replace")))
        elif fault == "shutdown":
            rt.executor.shutdown()
        else:
            m.setattr(rt.executor, "submit", refuse)
        outcome = rt.submit_study("std1", "m", operation_id="dispatch", task_case_id="new-case")
    rt.executor.shutdown()
    assert not outcome["success"] and not calls
    row = c.get(operation_id="dispatch")
    assert row["released"] and row["proof"]["never_started"] is True
    again = start_runtime(root, calls)
    try:
        retry = again.submit_study("std1","m",operation_id="dispatch",task_case_id="new-case")
        assert retry.get("existing_job") and retry["status"] == "failed"
        result = again.submit_study("std1","m",operation_id="next",task_case_id="new-case")
        assert result["success"],result
    finally:
        again.executor.shutdown()
    assert calls == ["std1"]

@pytest.mark.parametrize("point", ["before_manifest", "before_submit", "after_enqueue", "inside_native"])
def test_owner_process_exit(local_history, point):
    import subprocess
    import sys
    root, c, old, path, _ = local_history
    release_original(c, old, "terminal")
    script = """
import os,sys
from pathlib import Path
sys.path.insert(0,'tests')
from test_dt020_unattended_history import start_runtime
root=Path(sys.argv[1])
rt=start_runtime(root,[])
def crash(*args, **kwargs): os._exit(73)
point=sys.argv[2]
if point=='before_manifest': rt._persist=crash
elif point=='before_submit': rt.executor.submit=crash
elif point=='after_enqueue':
    submit=rt.executor.submit
    def enqueue_then_die(fn):
        submit(fn)
        crash()
    rt.executor.submit=enqueue_then_die
else: rt.manager.get_model(None).solve=crash
rt.submit_study('std1','m',operation_id='interrupted',task_case_id='new-case')
rt.executor.shutdown()
"""
    child = subprocess.run([sys.executable,"-c",script,str(root),point],timeout=20)
    assert child.returncode == 73
    row = c.get(operation_id="interrupted")
    assert not row["released"]
    assert row["state"] == ("running" if point=="inside_native" else "reserved")
    calls=[]
    again=start_runtime(root,calls)
    try:
        result=again.submit_study("std1","m",operation_id="next",task_case_id="another-case")
    finally:
        again.executor.shutdown()
    safe=point!="inside_native"
    assert result["success"] == safe,result
    assert c.get(operation_id="interrupted")["released"] == safe
    assert calls == (["std1"] if safe else [])


def test_same_case_new_operation_preserves_bound_clock(local_history):
    from server.case_clock import CaseClock
    root,c,old,path,_=local_history
    clock_path=root.parent/"original-clock.sqlite"
    clock=CaseClock(clock_path)
    state=clock.start("case-A",14400,300,1200,3600,False)
    c.bind_case("case-A",clock_path,state)
    release_original(c,old,"terminal")
    first=start_runtime(root,[])
    persist=first._persist
    def fail_final_publish(jid):
        if first.jobs[jid]["status"]=="completed":
            raise OSError("lost final callback")
        persist(jid)
    first._persist=fail_final_publish
    accepted=first.submit_study("std1","m",operation_id="first",task_case_id="case-A")
    first.executor.shutdown()
    path=root/"job-manifests"/(accepted["job_id"]+".json")
    raw=path.read_bytes()
    calls=[]
    rt=start_runtime(root,calls)
    try:
        original=rt.submit_study("std1","m",operation_id="first",task_case_id="case-A")
        assert original["existing_job"] and calls==[]
        result=rt.submit_study("std1","m",operation_id="continue",task_case_id="case-A")
        assert result["success"],result
    finally:
        rt.executor.shutdown()
    assert calls==["std1"] and raw==path.read_bytes()
    after=clock.status("case-A")
    for field in ("started_at_unix","deadline_at_unix","new_work_cutoff_unix","solve_limit_seconds"):
        assert state[field]==after[field]

def test_callback_write_loss_does_not_relaunch_completed_job(local_history, monkeypatch):
    root,c,old,_,_=local_history
    release_original(c,old,"terminal")
    calls=[]
    rt=start_runtime(root,calls)
    persist=rt._persist
    def lose_final_write(jid):
        if rt.jobs[jid]["status"] == "completed":
            raise OSError("lost final callback publication")
        persist(jid)
    monkeypatch.setattr(rt,"_persist",lose_final_write)
    result=rt.submit_study("std1","m",operation_id="one",task_case_id="new-case")
    rt.executor.shutdown()
    assert calls==["std1"] and c.get(operation_id="one")["released"]
    assert rt.jobs[result["job_id"]]["persistence_error"]
    again=start_runtime(root,calls)
    try:
        replay=again.submit_study("std1","m",operation_id="one",task_case_id="new-case")
        assert replay["existing_job"] and replay["status"]=="recovery_pending"
    finally:
        again.executor.shutdown()
    assert calls==["std1"]

@pytest.mark.parametrize("owner_state", ["live", "legacy", "foreign"])
def test_manifest_absence_is_not_exit_evidence(local_history,owner_state):
    from server.queue_owner import local_owner
    from server.shared_guard import recover_reserved_dispatch
    root,c,old,_,_=local_history
    release_original(c,old,"terminal")
    request={"native_job_id":"absent","output_root":str(root)}
    if owner_state!="legacy":
        request["dispatch_owner_v1"]=local_owner()
        assert request["dispatch_owner_v1"]
        if owner_state=="foreign":
            request["dispatch_owner_v1"]["host"]="other-machine"
    row=c.reserve("absent",request,"original-runtime","shared_job")
    rt=start_runtime(root,[])
    try:
        recover_reserved_dispatch(rt)
        assert not c.get(job_id=row["job_id"])["released"]
    finally:
        rt.executor.shutdown()

def test_reserved_worker_cannot_enter_without_original_coordinator(local_history,monkeypatch):
    from server import shared_guard
    root,c,claim,_,_=local_history
    calls=[]
    rt=start_runtime(root,calls)
    try:
        monkeypatch.setattr(shared_guard,"coordinator",lambda *args,**kw: None)
        result=shared_guard.invoke(rt,lambda: calls.append("native"),claim=claim)
        assert result["status"]=="BLOCKED" and not calls
        assert c.get(job_id=claim["job_id"])["state"]=="reserved"
    finally:
        rt.executor.shutdown()

def test_owner_observer_replacement_retains_unknown_and_releases_only_exited_child(local_history, monkeypatch):
    import json
    import subprocess
    import sys
    from server import queue_owner, shared_guard

    root, coordinator, old, _, _ = local_history
    release_original(coordinator, old, "terminal")
    command = "import json; from server.queue_owner import local_owner; print(json.dumps(local_owner()))"
    child = subprocess.run([sys.executable, "-c", command], check=True, capture_output=True, timeout=20)
    observed = json.loads(child.stdout)
    assert observed and queue_owner.owner_exited(observed)
    claim = coordinator.reserve("tracked-child",
            {"native_job_id": "never-published", "output_root": str(root), "dispatch_owner_v1": observed},
            "tracked-runtime", "shared_job")
    rt = start_runtime(root, [])
    try:
        with monkeypatch.context() as override:
            override.setattr(queue_owner, "owner_exited", lambda owner: False)
            shared_guard.recover_reserved_dispatch(rt)
        assert not coordinator.get(job_id=claim["job_id"])["released"]
        shared_guard.recover_reserved_dispatch(rt)
        assert coordinator.get(job_id=claim["job_id"])["proof"]["never_started"]
    finally:
        rt.executor.shutdown()

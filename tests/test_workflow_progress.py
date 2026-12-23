"""Synthetic only. Exercise the registered tools and durable request across services."""
import asyncio
from contextlib import nullcontext
import json
from types import SimpleNamespace

import pytest

from scripts import managed_queue as runner
from server import managed_workflow as managed, workflow_progress as progress



def enrolled(tmp_path,monkeypatch):
    profile=tmp_path/"host.json"
    profile.write_text(json.dumps(dict(operation_id="op")))
    owner=SimpleNamespace(key=managed.sha(profile),folder=tmp_path,root=tmp_path,
                          task=tmp_path/"task",identity=("paper","s020","op"),
                          cfg=dict(action="RUN_AND_REVIEW"),check_binding=lambda row,parent:None)
    rows=[]
    monkeypatch.setattr(managed,"enrolled",lambda *args:nullcontext(owner))
    monkeypatch.setattr(managed.standalone,"exclusive",nullcontext)
    monkeypatch.setattr(managed.campaign,"ledger_rows",lambda task:rows)
    return profile,owner,rows


def test_progress(tmp_path,monkeypatch):
    pytest.importorskip("mcp")
    file,owner,rows=enrolled(tmp_path,monkeypatch)
    args=dict(operation_id="op",enrollment_sha256=owner.key)
    calls=[]
    def dispatch(self,case):
        calls.append(case)
        if len(calls)==1:
            raise PermissionError("Unexpected license problem; exiting")
        return dict(state="REVIEW",missing=["frozen temperature window"])
    monkeypatch.setattr(managed.Service,"dispatch",dispatch)
    def tool(service,name):
        return json.loads(asyncio.run(managed.create(service).call_tool(name,args))[0].text)
    first=managed.Service(file,owner.key)
    assert not tool(first,"workflow_status")["managed_invocation_observed"]
    assert not progress.path(owner).exists() and not calls
    assert tool(first,"workflow_run")["state"]=="QUEUED_ONLY"
    first.disconnect()
    second=managed.Service(file,owner.key)
    recovered=tool(second,"workflow_status")
    assert recovered["request"]["control"]["step"]=="HOLD_LICENSE"
    assert recovered["request"]["failure"]["errors"][0]["message"]=="Unexpected license problem; exiting"
    assert not recovered["case_complete"] and recovered["observation"]["submissions"]==0
    assert len(calls)==1
    assert tool(second,"workflow_run")["state"]=="QUEUED_ONLY"
    second.disconnect()
    assert len(calls)==2 and not second.future.result()["case_complete"]
    assert progress.receipt(owner)["control"]["dependency"]==["frozen temperature window"]


@pytest.mark.parametrize("state",["PRECHECK","PLAN","MODEL_READY","NO_LOCAL_REQUEST",
    "DIAGNOSE","EXHAUSTED","REVIEW","PAIR_PENDING","PAIR_SCORED","PASS"])
def test_no_release_no_completion(state):
    assert not progress.action(dict(state=state),dict(phase="NO_SUBMISSION"))["case_complete"]


def test_live_and_residual(tmp_path,monkeypatch):
    file,owner,rows=enrolled(tmp_path,monkeypatch)
    folder=tmp_path/".paper2simu-local"/"run-1"
    folder.mkdir(parents=True)
    monkeypatch.setattr(progress.windows_job,"process_identity",lambda pid:45)
    row=dict(workflow_owner=owner.key,supervisor_pid=999,supervisor_birth=45,operation_id="op",paper="paper",case_id="S020",
             job_root_pid=123,job_created=45,submissions=0,state="PREPARING",folder=str(folder))
    rows.append(row)
    preparing=progress.observe(owner,rows)
    assert preparing["phase"]=="PREPARING" and preparing["submissions"]==0
    assert preparing["first_submit_ns"] is preparing["deadline_ns"] is None
    start=progress.time.time_ns()-10**9
    row.update(state="SUBMITTED",submissions=1,first_submit_ns=start,
               deadline_ns=start+managed.lc.FOUR_HOURS_NS,
               watch_end_tick=progress.time.perf_counter_ns()+managed.lc.FOUR_HOURS_NS)
    row.update(guard=dict(state="ARMED",job_root_pid=123,deadline_ns=row["deadline_ns"],
                          end_tick=row["watch_end_tick"]))
    (folder/"release.json").write_text(json.dumps(dict(operation_id="op",deadline_ns=row["deadline_ns"])))
    service=managed.Service(file,owner.key)
    assert service.call("op",owner.key,False)["state"]=="RUNNING"
    assert service.call("op",owner.key,True)["state"]=="QUEUED_ONLY"
    assert service.future.result()["state"]=="RUNNING"
    monkeypatch.setattr(progress.windows_job,"process_identity",lambda pid:None)
    assert service.call("op",owner.key,False)["state"]=="HOLD_RECONCILE"
    row.update(state="CLOSED",active_at_close=1,exit_code=0,empty_observed_ns=start+1,finished_ns=start+2)
    with pytest.raises(ValueError,match="RESIDUE"):
        progress.observe(owner,rows)
    row.update(active_at_close=0,operation_id="op-old")
    with pytest.raises(ValueError,match="FOREIGN_OPERATION"):
        progress.observe(owner,rows)
    service.disconnect()


def test_supervisor_rechecks_expiry_then_advances(tmp_path,monkeypatch):
    import sqlite3
    from contextlib import closing
    file=tmp_path/"fyp.json"
    profiles=[]
    names=["Re300","Re100"]
    file.write_text(json.dumps(dict(cases={n:dict(operation_id=n) for n in names})))
    pin=managed.sha(file)
    for name in names:
        p=tmp_path/(name+".json")
        p.write_text(json.dumps(dict(root=str(tmp_path/name),fyp_sha256=pin,operation_id=name)))
        profiles.append((p,managed.sha(p)))
    calls=[]
    clock=SimpleNamespace(now=1)
    monkeypatch.setattr(runner,"time",SimpleNamespace(time_ns=lambda:clock.now))
    async def sleep(seconds):
        clock.now+=round(seconds*1e9)
    monkeypatch.setattr(runner.asyncio,"sleep",sleep)
    async def invoke(profile,digest,operation):
        calls.append(operation)
        if clock.now<101:
            return dict(state="BLOCKED_REDIAGNOSE",control=dict(step="HOLD_EVIDENCE",
                        reason="NO_FURTHER_SUPPORTED_CONTROL",deadline_ns=101))
        if operation=="Re100":
            return dict(state="HOLD_APPROVAL")
        with closing(sqlite3.connect(tmp_path/".fyp.sqlite3")) as db,db:
            db.execute("CREATE TABLE journal(pin,name,event)")
            db.execute("INSERT INTO journal VALUES(?,?,?)",(pin,operation,json.dumps(dict(
                    owner=digest,complete=True,physical_pass=False,action="EXPIRED_UNMET"))))
        return dict(state="EXPIRED_UNMET")
    monkeypatch.setattr(runner,"invoke",invoke)
    with pytest.raises(ValueError):
        runner.selection(profiles[1:])
    assert asyncio.run(runner.supervise(profiles[::-1]))==3
    assert calls==["Re300","Re300","Re100"] and clock.now==101


def test_real_stdio_rejects_foreign_operation(tmp_path):
    pytest.importorskip("mcp")
    profile=tmp_path/"host.json"
    profile.write_text(json.dumps(dict(operation_id="a")))
    result=asyncio.run(runner.invoke(profile,managed.sha(profile),"a-suffix"))
    assert result==dict(state="WRONG_IDENTITY")
    assert list(tmp_path.iterdir())==[profile]


def test_failed_worker_preserves_license_reason_and_no_clock(tmp_path):
    from server.case_revision import _failure_evidence
    message="Unexpected license problem; exiting"
    (tmp_path/"solve-error.log").write_text(message)
    failed=_failure_evidence(dict(folder=str(tmp_path),exit_code=1,active_at_close=0),
                             RuntimeError("worker incomplete"))
    result=progress.action(dict(state="FAILED"),dict(phase="FAILED",submissions=0,
                           latest=dict(failure=failed,error="worker incomplete")))
    assert result["step"]=="HOLD_LICENSE" and not result["case_complete"]
    assert result["deadline_ns"] is None and result["dependency"]["worker_errors"]["solve"]==message


def test_failed_expiry_requires_real_terminal_and_empty_job(tmp_path,monkeypatch):
    from test_fyp_migration import legacy, probes, PATTERN, NOW, old, put
    probes(monkeypatch)
    task,_=legacy(tmp_path/"case",PATTERN[0])
    row=managed.campaign.ledger_rows(task)[-1]
    storage=task.parent/".paper2simu-local"
    terminal=storage/str(row["job_root_pid"])/"terminal-c2.json"
    row.update(state="FAILED",error="solver failed",exit_code=1,workflow_owner="fixture",
               empty_observed_ns=row["finished_ns"])
    row.pop("terminal_sha256")
    put(terminal,row)
    row["terminal_sha256"]=old.sha(terminal)
    def verify(now):
        return old.terminal(row,storage,None,now,managed_failure=True)
    with pytest.raises(ValueError):
        verify(row["deadline_ns"]-1)
    assert verify(NOW)["classification"]=="FAILED_EXPIRED"
    row["active_at_close"]=1
    with pytest.raises(ValueError):
        verify(NOW)
    row["active_at_close"]=0
    terminal.write_text("{}")
    with pytest.raises(ValueError):
        verify(NOW)

"""Offline only. Real Windows Job, MCP SDK and SQLite, two synthetic child processes."""
from pathlib import Path
import asyncio,json,sys
import pytest
import test_improve_case as fx
from server import managed_workflow as m

READER="""import os,pathlib
assert input()=='READ'
pathlib.Path('independent.tsv').write_text(str(os.getpid())+'\\nmean_temperature_K\\t300\\n')
"""
CHILD=fx.fx.BOOT+"""
from server import managed_job
import subprocess
v=float(Path("NativeRecipe.java").read_text().split("*/")[1].split(";")[0])
temp=str(220-200*v)
sys.argv[2]=sys.argv[2].replace("300,300",temp+","+temp)
sys.argv[3]=sys.argv[3].replace("300",temp)
original=subprocess.Popen
reopen=managed_job.reopen
def reader(cmd,**kwargs):
    return original([sys._base_executable,'-I','-c',sys.argv[3]],**kwargs)
def fake_reopen(native):
    with patch('scripts.check_comsol_java.tools',return_value=Path.cwd()),patch('subprocess.Popen',side_effect=reader):
        reopen(native)
with patch('server.local_research.discover',return_value=Path.cwd()),patch(
        'server.comsol_java.compile_worker',return_value=[sys.executable,'-I','-B','-u','-c',sys.argv[2],'ok']),patch(
        'server.managed_job.compile_reader',return_value=None),patch('server.managed_job.reopen',side_effect=fake_reopen):
    w.worker('independent')
"""

@pytest.mark.parametrize("legacy",[False,True,"reboot","close","closed_after_release","explicit","archive"])
def test_loop(tmp_path,monkeypatch,request,legacy):
    if legacy=="archive":
        import os
        if os.environ.get("P2S_TEST_LOCAL_ARCHIVE")!="1":
            pytest.skip("optional isolated app-server event test")
    from server import java_study_stop
    from test_case_revision import synthetic_stop
    t=fx.Loop()
    t.setUp()
    request.addfinalizer(t.doCleanups)
    root=t.f.root
    t.doc["improvement"]["trial_policy"]="response-v1"
    t.doc["ordinary_recovery"]=not legacy
    t.doc["revision"]["stop_receipt"]="stop-drill/stop.json"
    t.task.write_text(json.dumps(t.doc))
    t.f.write(dict(case_id="A",recipe="recipe.java",root=str(root)))
    t.proof["route"]=str(root)
    original_ensure=java_study_stop.ensure
    def drill(path):
        base,=m.lc.run(t.f.path,status=True)
        folder=root/"stop-drill"
        folder.mkdir()
        synthetic_stop(folder,base,t.proof)
        (folder/"proof.json").rename(folder/"stop.json")
    monkeypatch.setattr(java_study_stop,"ensure",drill)
    monkeypatch.setattr(m.standalone,"discover",lambda path:root)
    monkeypatch.setattr(m.standalone,"version",lambda path:(6,3,0,0))
    cmd=[sys.executable,"-I","-B","-c",CHILD,str(fx.fx.ROOT),fx.fx.JAVA,READER]
    monkeypatch.setattr(m.lc,"command",lambda mode:cmd)
    m.wf.run(t.task,False,True)
    file=tmp_path/"host.json"
    key=m.prepare(t.task,file,drill=True)
    service=m.Service(file,key,enable_stop=legacy in ("explicit","archive"))
    if legacy in ("close","closed_after_release","explicit","archive"):
        import time
        marker=tmp_path/"running"
        child="from pathlib import Path;import sys,time;Path(sys.argv[1]).touch();time.sleep(60)"
        if legacy!="close":
            child="""
import json,os,time,sys
from pathlib import Path
import subprocess
proc=subprocess.Popen([sys.executable,'-I','-c','import time;time.sleep(60)'])
Path('ready.tmp').write_text(json.dumps(dict(pid=os.getpid(),java_pid=proc.pid,folder=str(Path.cwd()))))
Path('ready.tmp').rename('ready.json')
while not Path('release.json').exists():time.sleep(.01)
Path(sys.argv[1]).touch()
time.sleep(60)
"""
        monkeypatch.setattr(m.lc,"command",lambda mode:[sys._base_executable,"-I","-c",child,str(marker)])
        accepted=service.call("a",key,True)
        assert accepted["state"]=="QUEUED_ONLY"
        try:
            for _ in range(500):
                if marker.exists():
                    break
                time.sleep(.01)
            assert marker.exists()
            if legacy in ("explicit","archive"):
                token=accepted["stop_token"]
                assert service.stop("a",key,"forged")["state"]=="WRONG_IDENTITY"
                assert service.stop("b",key,token)["state"]=="WRONG_IDENTITY"
                assert service.call("a",key,False)==dict(state="IN_PROGRESS")
                api=m.create(service)
                args=dict(operation_id="a",enrollment_sha256=key,stop_token=token)
                if legacy=="archive":
                    from isolated_archive import exercise
                    def stop(**kwargs):
                        assert kwargs==args
                        response=asyncio.run(api.call_tool("workflow_stop",kwargs))
                        assert "STOP_REQUESTED" in str(response)
                        return json.loads(response[0].text)
                    exercise(tmp_path,accepted,key,stop)
                else:
                    assert "STOP_REQUESTED" in str(asyncio.run(api.call_tool("workflow_stop",args)))
                result=service.future.result(timeout=10)
                assert result["state"]=="OPERATION_STOPPED",result
                assert service.stop("a",key,token)==service.call("a",key,False)==result
                base,=m.campaign.ledger_rows(t.task)
                assert base["active_at_close"]==0 and base["error"]=="OPERATION_STOP"
                assert result["deadline_ns"]-base["first_submit_ns"]==m.lc.FOUR_HOURS_NS
                return
        finally:
            service.close()
        assert service.future.result(timeout=10)["state"]=="HOST_CLOSED"
        assert service.call("a",key,True)["state"]=="HOST_CLOSED"
        base,=m.campaign.ledger_rows(t.task)
        assert base["submissions"]==int(legacy!="close")
        assert base["active_at_close"]==0
        if legacy!="close":
            assert base["deadline_ns"]-base["first_submit_ns"]==m.lc.FOUR_HOURS_NS
            assert base["state"]=="FAILED" and "HOST_CLOSED" in base["error"]
        return
    if legacy:
        # Reproduce the previous owner's terminal schema at seal time in this fixture only.
        old=tmp_path/"original.json"
        old.write_text(json.dumps(dict(m.wf.read(file),approved_action="S09_ONLY",
                       comsol_root=str(root),base_artifacts={})))
        supervise=m.lc.supervise
        def previous(job,folder,row,persist):
            supervise(job,folder,row,persist)
            row.pop("workflow_owner")
            row.pop("workflow_boot")
            row["s09_profile"]=m.sha(old)
        with monkeypatch.context() as patch:
            patch.setattr(m.lc,"supervise",previous)
            with m.enrolled(file,key,"a") as owner:
                owner.boot=m.boot_marker()
                token=m.managed_job.binding.set(owner)
                try:
                    baseline,_=m.wf.run(t.task,True,False)
                    assert baseline["verdict"]=="REVIEW"
                finally:
                    m.managed_job.binding.reset(token)
        assert service.work("a")["reason"]=="WRONG_ORIGINAL_OWNER"
        with pytest.raises(ValueError,match="STOP_DRILL_NOT_ENROLLED"):
            original_ensure(t.task)
        assert not (root/"stop-drill").exists()
        file=tmp_path/"resume.json"
        key=m.prepare(t.task,file,original=old,drill=True)
        service=m.Service(file,key)
        base,=m.campaign.ledger_rows(t.task)
        with monkeypatch.context() as patch:
            patch.setattr(m,"boot_marker",lambda:dict(record=42,started_ns=base["first_submit_ns"]+1))
            assert service.work("a")==dict(state="HOLD_RECONCILE",reason="BOOT_OVERLAPS_JOB")
            assert not (root/"stop-drill").exists()
        def unavailable():
            raise ValueError("BOOT_EVIDENCE_UNAVAILABLE")
        with monkeypatch.context() as patch:
            patch.setattr(m,"boot_marker",unavailable)
            assert service.work("a")["reason"]=="BOOT_EVIDENCE_UNAVAILABLE"
            assert not (root/"stop-drill").exists()
        disabled=tmp_path/"no-drill.json"
        disabled_key=m.prepare(t.task,disabled,original=old)
        assert m.Service(disabled,disabled_key).work("a")["state"]=="STOP_DRILL_NOT_ENROLLED"
        with monkeypatch.context() as patch:
            patch.setattr(m,"expired",lambda row:True)
            assert service.work("a")["state"]=="EXPIRED"
        assert len(m.campaign.ledger_rows(t.task))==1
        if legacy=="reboot":
            boot=dict(record=43,started_ns=base["finished_ns"]+1)
            monkeypatch.setattr(m,"boot_marker",lambda:boot)
            monkeypatch.setattr(m,"uptime_ns",lambda:10**8)
            monkeypatch.setattr(java_study_stop,"ensure",original_ensure)
            monkeypatch.setattr(m.lc,"command",lambda mode:cmd if mode=="independent" else
                                [sys._base_executable,"-I","-c",DRILL])
            (root/"stop-drill").mkdir()
            (root/"stop-drill"/"stop.json").write_text("{}")
            from server import improve_case, research_agent
            calls=[]
            def read_only(payload,until,**kw):
                calls.append(payload["role"])
                return dict.fromkeys(kw["schema"]["required"],"synthetic")
            with monkeypatch.context() as patch:
                patch.setattr(improve_case,"run",lambda path,execute:dict(state="DIAGNOSE",new_submissions=0))
                patch.setattr(research_agent,"consult",read_only)
                diagnostic=service.work("a")
                assert diagnostic["clock"]=="RECONCILED_AFTER_BOOT"
                assert diagnostic["correction"]["next_review"]["research"]["state"]=="REVIEWED"
                assert calls==["propose","review"]
                assert len(m.campaign.ledger_rows(t.task))==1
                assert not list(root.glob("stop-drill-*"))
    pytest.importorskip("mcp")
    api=m.create(service)
    assert {tool.name for tool in asyncio.run(api.list_tools())}=={"workflow_run","workflow_status"}
    assert service.call("wrong",key,True)["state"]=="WRONG_IDENTITY"
    args=dict(operation_id="a",enrollment_sha256=key)
    assert "QUEUED_ONLY" in str(asyncio.run(api.call_tool("workflow_run",args)))
    assert service.call("a",key,True)["state"]!="QUEUED_ONLY"
    result=service.future.result()
    assert result["state"]=="CONDITIONAL_PASS",result
    rows=m.campaign.ledger_rows(t.task)
    if legacy=="reboot":
        assert result["clock"]=="RECONCILED_AFTER_BOOT"
        assert all(row["watch_end_tick"]==result["end_tick"] for row in rows[1:])
        assert all(row["workflow_boot"]==boot for row in rows[1:])
        assert rows[0]==base
        proof,=root.glob("stop-drill-*/stop.json")
        assert m.wf.read(proof)["fixture"]["exit_code"]==124
        with m.enrolled(file,key,"a") as owner:
            owner.boot=boot
            m.reconcile_boot(owner,rows)
            token=m.managed_job.binding.set(owner)
            try:
                with monkeypatch.context() as patch:
                    patch.setattr(java_study_stop,"_approval",lambda *args:lambda:"different")
                    with pytest.raises(ValueError,match="changed stop authorization"):
                        java_study_stop.verify_recovery_stop(proof,m.wf.read(proof),base)
                native=proof.parent/"NativeRecipe.java"
                original=native.read_bytes()
                native.write_bytes(b"changed")
                with pytest.raises(ValueError,match="changed drill evidence"):
                    java_study_stop.verify_recovery_stop(proof,m.wf.read(proof),base)
                native.write_bytes(original)
            finally:
                m.managed_job.binding.reset(token)
    assert len(rows)>1 and all(x["independent_pid"] for x in rows)
    assert result["parent_job"]==rows[0]["job_root_pid"]
    assert result["correction"]["best"]["point"]=={"r":0.6}
    assert len({x["deadline_ns"] for x in rows})==1
    again=service.work("a")
    assert again["correction"]["new_submissions"]==0,again
    assert len(m.campaign.ledger_rows(t.task))==len(rows)
    from server.next_review import archive
    before={f:f.read_bytes() for f in root.rglob("*.json")}
    archived=archive(t.task)
    assert archived["jobs"]==[r["job_root_pid"] for r in rows]
    assert archived["retained"]==result["correction"]["best"]["asset"]
    assert not archived["execution_authorized"]
    assert before=={f:f.read_bytes() for f in root.rglob("*.json")}
    t.recipe.write_bytes(b"changed")
    assert service.work("a")["reason"]=="CHANGED_INPUT"

def test_pending_is_poll_only_until_an_explicit_request(tmp_path,monkeypatch):
    file=tmp_path/"host.json"
    file.write_text(json.dumps(dict(operation_id="a")))
    service=m.Service(file,m.sha(file))
    states=iter(["HOLD_APPROVAL","REVIEW"])
    monkeypatch.setattr(service,"work",lambda op:dict(state=next(states)))
    for expected in ("HOLD_APPROVAL","REVIEW"):
        assert service.call("a",service.key,True)["state"]=="QUEUED_ONLY"
        service.future.result()
        assert service.call("a",service.key,False)["state"]==expected
    assert service.call("a",service.key,True)["state"]=="REVIEW"


def test_reader_must_belong_to_same_job(tmp_path):
    from types import SimpleNamespace
    (tmp_path/"reader-ready.json").write_text(json.dumps(dict(pid=33)))
    row=dict(ready=dict(java_pid=22),deadline_ns=10**20)
    job=SimpleNamespace(pid=11,member_pids=lambda:[11,22])
    with pytest.raises(ValueError,match="READER_OUTSIDE_JOB"):
        m.managed_job.admit_reader(row,tmp_path,job,SimpleNamespace(verify=lambda:None))
    assert not (tmp_path/"reader-member.json").exists()


def test_reader_evidence_must_match_every_quantity(tmp_path):
    folder=tmp_path/"reader"
    folder.mkdir()
    row=dict(folder=str(tmp_path),ready=dict(folder=str(folder),java_pid=22),
             job_root_pid=11,independent_pid=33,
             readback=dict(quantities=dict(a=dict(computed=1),b=dict(computed=2))))
    data=folder/"independent.tsv"
    for bad in ("22\na\t1\nb\t2", "33\na\t1", "33\na\t1\nb\t3", "33\na\t1\na\t1"):
        data.write_text(bad)
        with pytest.raises(ValueError):
            m.managed_job.verify_reader(row)


def test_boot_clock_separation(monkeypatch):
    hour=3600*10**9
    old=dict(record=1,started_ns=hour)
    row=dict(first_submit_ns=100*hour,deadline_ns=104*hour,watch_end_tick=71*hour)
    from types import SimpleNamespace
    clock=SimpleNamespace(time_ns=lambda:103*hour,perf_counter_ns=lambda:2*hour)
    monkeypatch.setattr(m,"time",clock)
    assert not m.expired(row)
    with pytest.raises(ValueError,match="BOOT_CHANGED"):
        m.check_generation(row,dict(record=2,started_ns=101*hour))
    with pytest.raises(ValueError,match="CLOCK_DISCONTINUITY"):
        m.check_generation(row,old)
    clock.perf_counter_ns=lambda:70*hour
    m.check_generation(row,old)
    with pytest.raises(ValueError,match="BOOT_CHANGED"):
        m.check_generation(dict(row,workflow_boot=old),dict(old,record=3))
    clock.time_ns=lambda:104*hour
    assert m.expired(row)
    clock.time_ns=lambda:103*hour
    clock.perf_counter_ns=lambda:71*hour
    assert m.expired(row)

DRILL=r"""
import json,os,pathlib,subprocess,sys,time
p=pathlib.Path
d=p.cwd()/"test-worker"
d.mkdir()
proc=subprocess.Popen([sys.executable,"-I","-c","import time;time.sleep(60)"])
p("ready.tmp").write_text(json.dumps(dict(pid=os.getpid(),java_pid=proc.pid,folder=str(d))))
p("ready.tmp").rename("ready.json")
while not p("release.json").exists():time.sleep(.02)
(d/"progress.log").write_text("1 0.01 1e-2 4\n7 0.02 1e-3 4\n")
proc.wait()
"""


def test_reboot_preserves_ceiling_and_refuses_ambiguous_history(monkeypatch,tmp_path):
    from types import SimpleNamespace
    hour=3600*10**9
    base=dict(solver="comsol",first_submit_ns=hour,finished_ns=hour+1,
              deadline_ns=5*hour,terminal_sha256="parent",watch_end_tick=71*hour)
    boot=dict(record=2,started_ns=2*hour)
    owner=SimpleNamespace(folder=tmp_path,key="key",boot=boot)
    clock=SimpleNamespace(time_ns=lambda:4*hour,perf_counter_ns=lambda:2*hour)
    monkeypatch.setattr(m,"time",clock)
    monkeypatch.setattr(m,"uptime_ns",lambda:2*hour)
    m.reconcile_boot(owner,[base])
    assert owner.recovery["end_tick"]==3*hour
    clock.perf_counter_ns=lambda:2*hour+100
    m.reconcile_boot(owner,[base])
    assert owner.recovery["end_tick"]==3*hour
    clock.time_ns=lambda:4*hour-1
    with pytest.raises(ValueError,match="CHANGED_RECOVERY_CLOCK"):
        m.reconcile_boot(owner,[base])
    clock.time_ns=lambda:4*hour
    with pytest.raises(ValueError,match="UNBOUND_RECOVERED_JOB"):
        m.reconcile_boot(owner,[base,dict(finished_ns=3*hour,revision_submit_ns=hour)])
    monkeypatch.setattr(m,"uptime_ns",lambda:3*hour)
    with pytest.raises(TimeoutError,match="EXPIRED"):
        m.reconcile_boot(owner,[base])
    folder=tmp_path/".paper2simu-local"/"revision-x"
    folder.mkdir(parents=True)
    with pytest.raises(ValueError,match="RECONCILE_ONLY"):
        m.audit(dict(folder=str(folder),state="SUBMITTED",terminal_sha256="x"),tmp_path)

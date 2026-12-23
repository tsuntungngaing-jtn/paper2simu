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


def test_pending_is_poll_only_until_an_explicit_request(tmp_path,monkeypatch):
    file=tmp_path/"host.json"
    file.write_text(json.dumps(dict(operation_id="a")))
    service=m.Service(file,m.sha(file))
    states=iter(["HOLD_APPROVAL","REVIEW","DIAGNOSE","HOLD_RECONCILE"])
    monkeypatch.setattr(service,"work",lambda op:dict(state=next(states)))
    for expected in ("HOLD_APPROVAL","REVIEW","DIAGNOSE","HOLD_RECONCILE"):
        assert service.call("a",service.key,True)["state"]=="QUEUED_ONLY"
        service.future.result()
        assert service.call("a",service.key,False)["state"]==expected
    service.disconnect()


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

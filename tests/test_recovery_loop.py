"""Real local Job and ledger. Only vendor APIs and the stop proof are simulated."""
import io
import json
import os
import sys
from contextlib import redirect_stdout
from pathlib import Path
from unittest.mock import patch

import pytest
import test_improve_case as fixtures
import test_local_cases as fx
from test_case_revision import synthetic_stop
from server import local_cases as local, improve_case as loop, science_workflow as wf
from server import case_revision, failed_diagnosis
from test_failed_diagnosis import VOLUME, fixture, invoke

pytestmark = pytest.mark.skipif(os.name!="nt",reason="Windows supervisor")


@pytest.mark.parametrize("reverse",[.1,.1000000001])
def test_cancel(tmp_path,reverse):
    fixture(tmp_path)
    v = dict(VOLUME,mass_kg_s=dict(inlet=1e-10,outlet=-1e-10),directional=dict(
        VOLUME["directional"],forwardm=-.1,reversem=reverse))
    obs=tmp_path/"obs.json"
    obs.write_text(json.dumps(dict(volume=v,binding=invoke(tmp_path)["binding"])))
    assert invoke(tmp_path,"--observations",obs,code=2)["auto_retry"] is False


@pytest.fixture
def task(request):
    t=fixtures.Loop("test_java")
    t.setUp()
    try:
        t.f.write(dict(t.f.plan,case_id="A"))
        t.doc["metrics"]["bulk"]=t.doc["metrics"].pop("mean_temperature_K")
        t.proof.update(transport="pyfluent-ownedjob",route="24.2",solver="fluent")
        script=fx.FLUENT.replace("session.rp_vars.return_value=12",'''
session.rp_vars.side_effect=[0,3] if sys.argv[2]=="solve" else [3,3]
def register(cb):
    session.settings.solution.run_calculation.iterate.side_effect=lambda **kwargs: cb("! 3 solution is converged")
    return 1
session.transcript.register_callback.side_effect=register
v=Path("current.cas.h5").read_text()
value=float("nan") if v in ("mock","bad") else float(v)
''').replace('{"bulk":[298]}','{"bulk":[value]}')
        t.cmd=[sys.executable,"-B","-I","-c",script,str(fx.ROOT),"solve",script]
        t.pool=[]
        archive=getattr(request,"param",None)=="archive"
        if archive:
            (t.f.root/"new.cas.h5").write_text("155")
        parent=local.fr._hash(t.f.root/"new.cas.h5")
        for i,x in enumerate(["140","bad","170","104"]):
            p=t.f.root/("model%d.cas.h5"%i)
            p.write_text(x)
            t.pool.append(dict(case=p.name,sha256=local.fr._hash(p),parent_sha256=parent,
                          source="mock setup repair %d"%i,origin="NEW_FROM_PAPER",domain="metric"))
        if archive:
            t.pool=[t.pool[0],t.pool[2]]
            t.doc["improvement"]["trial_policy"]="response-v1"
        t.doc["improvement"].update(corrections=t.pool)
        if getattr(request,"param",None)=="short":
            costs={item["sha256"]:dict(elapsed_s=1200 if i==3 else 5940,source="timed fixture",
                prediction="recover defined report",falsifier="unchanged error")
                for i,item in enumerate(t.pool)}
            t.doc["improvement"].update(trial_policy="response-v1",trial_costs=costs)
        t.write()
        with patch.object(local,"command",return_value=t.cmd):
            report,t.folder=wf.run(t.task,True,True)
        assert report["native_state"]==("CLOSED" if archive else "FAILED")
        t.base,_=loop.history(t.f.root,local.selected(t.f.path)[0])
        assert t.base["submissions"]==1 and t.base["active_at_close"]==0
        synthetic_stop(t.f.root,t.base,t.proof)
        yield t
    finally:
        t.doCleanups()


def test_recover(task):
    t=task
    before=(t.folder/"submitted.json").read_bytes()
    assert loop.run(t.task)["state"]=="CORRECTION_PROPOSED"
    with patch.object(local,"command",return_value=t.cmd) as launch:
        buf=io.StringIO()
        with redirect_stdout(buf):
            code=wf.main([str(t.task),"--built","--execute"])
        assert code==0,buf.getvalue()
        r=wf.read(t.folder/"improvement.json")
        assert r["state"]=="CONDITIONAL_PASS" and r["new_submissions"]==4
        assert [x["decision"] for x in r["history"]]==["INVALID","KEEP","INVALID","REVERT","KEEP"]
        assert r["history"][3]["selected_after"]==t.pool[0]["sha256"]
        assert r["best"]["asset"]==t.pool[3]["sha256"]
        assert loop.run(t.task,True)["new_submissions"]==0 and launch.call_count==4
    base,rows=loop.history(t.f.root,local.selected(t.f.path)[0])
    assert base==t.base and (t.folder/"submitted.json").read_bytes()==before
    assert len(rows)==4 and all(x["parent_state"]=="FAILED" and x["submissions"]==1
        and x["deadline_ns"]==base["deadline_ns"] and x["first_submit_ns"]==base["first_submit_ns"]
        and x["active_at_close"]==0 for x in rows)
    with pytest.raises(ValueError,match="not cleanly CLOSED"):
        case_revision.run(t.f.path,False,t.task)


def test_guards(task):
    t=task
    with patch.object(local,"command",side_effect=AssertionError):
        with patch.object(loop.time,"time_ns",return_value=t.base["deadline_ns"]+1):
            assert loop.run(t.task,True)["state"]=="EXPIRED"
        t.doc["revision"]["authorized"]=False
        t.write()
        assert loop.run(t.task,True)["state"]=="NO_REVISION_AUTHORITY"
        t.doc["revision"]["authorized"]=True
        t.proof["exit_code"]=0
        t.write()
        assert loop.run(t.task,True)["state"]=="CORRECTION_REVIEW"
        (Path(t.base["folder"])/"result.dat.h5").write_bytes(b"corrupt")
        assert "checkpoint" in loop.run(t.task,True)["reason"]


def test_restart_and_budget(task):
    t=task
    t.doc["improvement"]["max_revisions"]=3
    t.task.write_text(json.dumps(t.doc))
    original=case_revision.run
    def interrupt(*a,**kw):
        original(*a,**kw)
        raise KeyboardInterrupt
    with patch.object(local,"command",return_value=t.cmd) as launch:
        with patch.object(case_revision,"run",side_effect=interrupt),pytest.raises(KeyboardInterrupt):
            loop.run(t.task,True)
        r=loop.run(t.task,True)
        assert r["state"]=="BUDGET_EXHAUSTED" and r["new_submissions"]==2
        assert r["best"]["asset"]==t.pool[0]["sha256"] and launch.call_count==3
        assert Path(r["best"]["folder"],"result.dat.h5").is_file()

def test_fluent_changed_pair_and_receipt(task):
    t=task
    root=Path(t.base["folder"])
    pair=wf.read(root/"saved.json")
    assert pair == t.base["failed_checkpoint"]
    (root/"result.dat.h5").write_bytes(b"unrelated")
    pair["result.dat.h5"]=local.fr._hash(root/"result.dat.h5")
    (root/"saved.json").write_text(json.dumps(pair))
    with patch.object(local,"command",side_effect=AssertionError):
        result=loop.run(t.task,True)
        assert result["new_submissions"]==0 and "checkpoint" in result["reason"]


@pytest.mark.parametrize("tamper",[False,True])
def test_java_saved_failure(tamper):
    t=fixtures.Loop("test_java")
    t.setUp()
    try:
        t.write()
        bad=fx.JAVA.replace('pathlib.Path("model.mph").write_bytes(b"MOCK only")',
                 'pathlib.Path("solved-before-results.mph").write_bytes(b"MOCK"); sys.exit(7)')
        with patch.object(local,"command",return_value=[*t.cmd[:-1],bad]):
            report,folder=wf.run(t.task,True,True)
        assert report["native_state"]=="FAILED"
        base,_=loop.history(t.f.root,local.selected(t.f.path)[0])
        if tamper:
            (Path(base["ready"]["folder"])/"solved-before-results.mph").write_bytes(b"unrelated")
        synthetic_stop(t.f.root,base,t.proof)
        item=t.f.root/"fix.java"
        item.write_bytes(b"double r=/*p2s:r*/0.4; /* corrected expression */")
        t.doc["improvement"]["corrections"]=[dict(recipe=item.name,sha256=local.fr._hash(item),
          source="mock corrected expression",domain="metric",origin="NEW_FROM_PAPER",
          parent_sha256=base["input_sha256"])]
        t.task.write_text(json.dumps(t.doc))
        with patch.object(local,"command",return_value=[*t.cmd[:-1],fx.JAVA.replace("300,300","140,140")]) as call:
            result=loop.run(t.task,True)
            if tamper:
                assert call.call_count==0 and "checkpoint" in result["reason"]
                return
            assert result["state"]=="EXHAUSTED",result.get("reason")
            assert result["best"]["scores"]["mean_temperature_K"]["actual"]==140
            assert loop.run(t.task,True)["new_submissions"]==0
            assert call.call_count==1
    finally:
        t.doCleanups()


def test_bad_parameter_attempt_continues():
    t=fixtures.Loop("test_java")
    t.setUp()
    try:
        t.baseline()
        fail=fx.JAVA.replace('print("P2S RETURNED "+key,flush=True)','sys.exit(7)')
        count=[]
        def choose(mode):
            count.append(mode)
            return [*t.cmd[:-1],fail] if len(count)==1 else t.cmd
        with patch.object(local,"command",side_effect=choose):
            r=loop.run(t.task,True)
            assert r["state"]=="CONDITIONAL_PASS",r
            assert r["history"][1]["decision"]=="INVALID"
            assert r["history"][1]["selected_after"]==r["history"][0]["asset"]
            assert r["best"]["point"]=={"r":.6}
            assert len(count)==3
    finally:
        t.doCleanups()


@pytest.mark.parametrize("task",["short"],indirect=True)
def test_frozen_shorter_trial_keeps_parent_deadline(task,monkeypatch):
    from server import managed_job
    t=task
    monkeypatch.setattr(managed_job,"remaining",lambda end:2940*10**9)
    with patch.object(local,"command",return_value=t.cmd) as launch:
        result=loop.run(t.task,True)
        assert result["state"]=="CONDITIONAL_PASS",result
        assert launch.call_count==1
        assert result["estimated_with_reserve_s"]==1200
    base,rows=loop.history(t.f.root,local.selected(t.f.path)[0])
    assert base==t.base and len(rows)==1
    assert rows[0]["input_sha256"]==t.pool[3]["sha256"]
    assert rows[0]["deadline_ns"]==base["deadline_ns"]


@pytest.mark.parametrize("task",["archive"],indirect=True)
def test_read_only_review_after_fluent_rollback(task):
    from server.next_review import archive
    with patch.object(local,"command",return_value=task.cmd):
        result=loop.run(task.task,True)
    assert result["state"]=="EXHAUSTED"
    assert result["next_review"]["prior_outcome"]=="NO_IMPROVEMENT_IN_PROTECTED_OBJECTIVE"
    with patch.object(local,"command",side_effect=AssertionError):
        replay=archive(task.task)
    assert replay["retained"]==task.pool[0]["sha256"]
    assert replay["attempts"][-1]["decision"]=="REVERT"
    assert replay["execution_authorized"] is False and len(replay["jobs"])==3

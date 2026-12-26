"""Synthetic time-series, worker pipe and workflow tests. No vendor invocation."""
import io
import json
import sqlite3
import time
from types import SimpleNamespace
import pytest

from server import transient as tx, local_workers, science_workflow as wf
import test_science_workflow as fixture


def plan():
    return dict(solver="comsol",case_sha256="a"*64,version="6.4",paper="heat",
                case_id="A",operation_id="a",recipe="NativeRecipe.java",
                transient=dict(method="bdf",mode="maximum",target_s=15,output_s=5,internal_s=.5,
                               checkpoint_s=10,context="synthetic-A",mapping="BDF bound, not fixed",
                               physics=["phase_change","natural_convection","cht"],
                               paper=dict(source="synthetic table",initial_s=None,maximum_s=None,
                                          chosen_s=.5,tested_s=[.25,.5,1],output_s=None,method=None,
                                          nonlinear=None,coupling=None,tolerances=None,mesh=None)))


@pytest.mark.parametrize("change",[dict(internal_s=5),dict(internal_s=True),dict(target_s=6),
                                   dict(output_s=0),dict(checkpoint_s=-1),dict(method="other"),
                                   dict(physics=["unknown"]),dict(mode="manual",internal_s=.3,deviation="test")])
def test_invalid(change):
    p=plan()
    p["transient"].update(change)
    with pytest.raises(ValueError):
        tx.contract(p)


def test_rates():
    c=dict(tx.contract(plan()),target_s=600)
    d=tx.diagnose(c,(18,0,0,None),(18.212,3600,5000,None),3600)
    assert d["eta_s"]/3600==pytest.approx(2744,abs=1)
    assert d["reject_rate"] is None and d["action"]=="SAVE_AND_DIAGNOSE"
    assert {"front resolution","initial fields","interface heat balance"}<=set(d["axes"])
    d=tx.diagnose(c,(0,0,0,0),(1.654,1,5000,50),1000)
    assert d["mean_step_s"]==pytest.approx(1.654/5000)
    assert d["reject_rate"]==pytest.approx(50/5050)
    assert tx.diagnose(c,(1,0,0,0),(1,2,0,1),10)["eta_s"] is None
    assert tx.next_end(c,10,1,10000)==20
    assert tx.next_end(c,10,1,1)==15
    assert tx.next_end(dict(c,wall_checkpoint_s=3),10,1,10000)==15
    with pytest.raises(TimeoutError):
        tx.next_end(c,10,1,0)


def test_tail(tmp_path):
    t=tx.Monitor(tmp_path,tx.contract(plan()),time.time_ns()+10**13)
    log=tmp_path/"progress.log"
    log.write_bytes(b"Step Time Stepsize Res Tfail NLfail\n1 1 .1 1 0 0\n2 1.1")
    t.poll()
    with log.open("ab") as f:
        f.write(b" .01 3 2 1\n3 1.11 .001 4 8 1\n")
    t.poll()
    item=json.loads((tmp_path/"transient.jsonl").read_bytes())
    assert t.risk and item["reject_rate"] is None and item["shrinking_steps"]==2


@pytest.mark.parametrize("restore",[False,True])
def test_worker(tmp_path,restore):
    p=plan()
    native=tmp_path/"comsol-test"
    native.mkdir()
    (tmp_path/"plan.json").write_text(json.dumps(p))
    c=tx.contract(p)
    proc=SimpleNamespace(stdin=io.BytesIO())
    worker=object.__new__(local_workers.LocalJava)
    worker.key="k"
    worker.process=proc
    worker.folder=native
    c["resume_from_point"]=restore
    (tmp_path/"plan.json").write_text(json.dumps(p))
    worker.transient=c
    worker.send("PREPARE")
    worker.recheck=lambda:None
    def reply(msg):
        if msg.startswith("POINT"):
            (native/("point-"+msg.split()[1]+".mph")).write_bytes(b"fake field")
        else:
            assert msg=="RETURNED"
    worker.receive=reply
    deadline=time.time_ns()+14400*10**9
    last=tx.advance(worker,p,deadline)
    assert proc.stdin.getvalue().splitlines()==[b"PREPARE_TIME k",(b"maximum 0.5 5 15 restore default 0 0 0 0.5" if restore else b"maximum 0.5 5 15 live default 0 0 0 0.5"),
                                              b"SOLVE k",b"ADVANCE k 10 0.5",b"ADVANCE k 15 0.5"]
    row=dict(ready=dict(folder=str(native)),folder=str(tmp_path),deadline_ns=deadline,
             input_sha256=p["case_sha256"],time_contract=wf.digest(c),
             returned=dict(transient=last),operation_id="a")
    tx.check_final(row,tmp_path)
    assert row["transient"]["reopened_s"]==15
    assert last["source"]==("verified_copy" if restore else "live")
    (native/"point-2.mph").write_bytes(b"changed")
    with pytest.raises(ValueError):
        tx.check_final(row,tmp_path)
    assert tx.latest_point(row,c)["reopened_s"]==10
    assert tx.latest_point(dict(row,deadline_ns=deadline+1),c) is None


def test_workflow():
    f=fixture.Workflow()
    f.setUp()
    try:
        p=plan()
        f.doc["analysis_type"]="transient"
        with pytest.raises(ValueError,match="numerical plan"):
            f.go(False)
        p.pop("case_sha256")
        f.write("plan.json",p)
        result=f.go(built=True)
        assert result["binding"]["transient"]["internal_s"]==.5
        assert result["verdict"]!="PASS" and result["numerical_first"]
        f.row.update(time_contract=wf.digest(p["transient"]),
                     transient=dict(contract=wf.digest(p["transient"]),reopened_s=15))
        assert f.go()["verdict"]=="PASS"
        p["transient"]["internal_s"]=.25
        p["transient"]["deviation"]="alternate"
        f.write("plan.json",p)
        assert f.go()["verdict"]!="PASS"
    finally:
        f.doCleanups()


def test_sealed_history(tmp_path):
    p=plan()
    root=tmp_path/".paper2simu-local"
    run=root/"run-x"
    folder=run/"comsol-x"
    folder.mkdir(parents=True)
    mph=folder/"model.mph"
    mph.write_bytes(b"synthetic")
    (run/"plan.json").write_text(json.dumps(p))
    row=dict(p,state="CLOSED",input_sha256=p["case_sha256"],exit_code=0,active_at_close=0,
             submissions=1,readback=dict(folder=str(folder),mph_sha256=tx._hash(mph)),
             transient=dict(contract=wf.digest(p["transient"]),reopened_s=15))
    file=run/"terminal-c2.json"
    file.write_text(json.dumps(row))
    assert not tx.history(tmp_path,p)
    with sqlite3.connect(root/"cases.sqlite3") as db:
        db.execute("CREATE TABLE cases(data TEXT)")
        db.execute("INSERT INTO cases VALUES(?)",(json.dumps(dict(terminal_sha256=tx._hash(file))),))
    assert tx.history(tmp_path,p)[0]["achieved_s"]==15
    assert not tx.history(tmp_path,dict(p,version="6.3"))
    mph.write_bytes(b"altered")
    assert not tx.history(tmp_path,p)


@pytest.mark.parametrize("interrupt",[False,True])
def test_ordinary_job(interrupt):
    import os
    import sys
    from unittest.mock import patch
    import test_local_cases as fx
    if os.name!="nt":
        pytest.skip("Windows Job")
    t=fx.Ordinary()
    t.setUp()
    try:
        c=plan()["transient"]
        t.write(dict(case_id="heat",recipe="recipe.java",transient=c))
        child=fx.JAVA.replace('assert input()=="PREPARE "+key',
            'assert input()=="PREPARE_TIME "+key\nassert input()=="maximum 0.5 5 15 live default 0 0 0 0.5"')
        child=child.replace('if mode=="failure": sys.exit(9)',f"""
for i,end in enumerate([10,15],1):
    assert input()==f"ADVANCE {{key}} {{end}} 0.5"
    if i==2 and {interrupt}: sys.exit(9)
    pathlib.Path(f"point-{{i}}.mph").write_bytes(b"field")
    print(f"P2S POINT {{i}} {{key}}",flush=True)
""")
        cmd=[sys.executable,"-B","-I","-c",fx.COMSOL,str(fx.ROOT),child]
        with patch.object(fx.local,"command",return_value=cmd) as launch:
            code,rows=t.invoke()
            row=rows[0]
            assert row["state"]==("FAILED" if interrupt else "CLOSED"),row.get("error")
            assert row["active_at_close"]==0 and row["submissions"]==1
            assert row["deadline_ns"]-row["first_submit_ns"]==14400*10**9
            if interrupt:
                assert tx.latest_point(row,c)["reopened_s"]==10 and "transient" not in row
            else:
                assert row["transient"]["reopened_s"]==15 and code==0
            assert t.invoke()[1][0]["deadline_ns"]==row["deadline_ns"]
            launch.assert_called_once()
    finally:
        t.doCleanups()

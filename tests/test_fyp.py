import json
import sqlite3
import time
from unittest.mock import Mock
import pytest
from server import case_flow, fyp


def setup(root, names, missing=False):
    cases={}
    for name in names:
        metrics={"JF":1.18} if name=="D-M1" else {"Nu":100}
        doc=dict(case_id=name,paper="FYP",metrics=metrics,plan=name+".json")
        (root/doc["plan"]).write_text(json.dumps(doc))
        cases[doc["plan"]]=dict(case_id=name,reference=dict(
            case_id="e015-Re1000" if missing else name,source="fixture",
            metrics_sha256=fyp.wf.digest(metrics)))
    (root/"fyp.json").write_text(json.dumps(dict(paper="FYP",cases=cases)))


def entry(root,name,capsys):
    code=case_flow.main(["new",str(root/(name+".json")),"--execute"])
    result=json.loads(capsys.readouterr().out)
    with capsys.disabled():
        print(name,code,result)
    return code,result


def test_009(tmp_path,capsys):
    name="RECT-E010-P040-RE0500"
    setup(tmp_path,[name],True)
    assert entry(tmp_path,name,capsys)[1]["case"]["action"]=="BLOCKED_REFERENCE"


@pytest.mark.parametrize("state",["RUNNING","TIMEOUT","NO_EXIT","DIAGNOSE","EXHAUSTED","CONDITIONAL_PASS","FAILED"])
def test_queue(tmp_path,capsys,monkeypatch,state):
    if __import__("os").name!="nt":
        from server import windows_job
        monkeypatch.setattr(windows_job,"process_identity",lambda pid: None if pid==99999999 else pytest.fail("unknown fixture PID"))
    name="D-M1" if state=="CONDITIONAL_PASS" else "CMC-V384"
    setup(tmp_path,[name,"D-M2","D-M3"])
    start=time.time_ns()-(14401 if state=="TIMEOUT" else 100)*10**9
    row=dict(paper="FYP",case_id=name,solver="fluent",state=state if state in ("RUNNING","TIMEOUT","FAILED") else "CLOSED",
             first_submit_ns=start,deadline_ns=start+14400*10**9,finished_ns=start+1,
             exit_code=None if state=="NO_EXIT" else 0,job_created=1,active_at_close=0,
             empty_observed_ns=start+2,input_sha256="fixture")
    row.update(job_root_pid=99999999,plan_sha256=fyp.local.fr.content_digest(
        fyp.local.selected(tmp_path/(name+".json"))[0]))
    folder=tmp_path/".paper2simu-local"
    folder.mkdir()
    with sqlite3.connect(folder/"cases.sqlite3") as db:
        db.execute("create table cases(paper,id,op,data)")
        db.execute("insert into cases values(?,?,?,?)",("fyp",name.lower(),name.lower(),json.dumps(row)))
    monkeypatch.setattr(fyp,"describe",lambda r:dict(reopen="VERIFIED"))
    resume=Mock(return_value=dict(state=state,new_submissions=0))
    monkeypatch.setattr("server.improve_case.run",resume)
    code,data=entry(tmp_path,name,capsys)
    assert code and not data["workflow_complete"] and not data["scientific_pass"]
    expected=dict(RUNNING="OBSERVE_ORIGINAL",TIMEOUT="EXPIRED_UNMET",NO_EXIT="RECONCILE",
                  FAILED="RECOVER_NUMERICS",CONDITIONAL_PASS="CONDITIONAL_PASS")
    assert data["case"]["action"]==expected.get(state,"BLOCKED_REDIAGNOSE")
    assert data["case"]["first_submit_ns"]==start
    if state in ("TIMEOUT","CONDITIONAL_PASS"):
        assert entry(tmp_path,name,capsys)[0]==2
        assert entry(tmp_path,"D-M3",capsys)[0]==2
    if state in ("RUNNING","NO_EXIT","TIMEOUT"):
        assert not resume.called

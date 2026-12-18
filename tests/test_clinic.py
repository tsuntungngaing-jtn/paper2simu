import json,sys,hashlib
from pathlib import Path
from unittest.mock import patch
import pytest
import test_local_cases as fx
from server import online_admission as oa,local_cases as lc

@pytest.mark.parametrize("host,version,ok",[
 ("LAB-FLUENT231","23.1",True),("LAB-FLUENT242","24.2",True),
 ("LAB-FLUENT231","24.2",False),("LAB-FLUENT242","23.1",False),
 ("LAB-FLUENT231","23.1.0",False)])
def test_registration(tmp_path,monkeypatch,host,version,ok):
    monkeypatch.setattr(oa,"LEGACY_HOST_SHA256",hashlib.sha256(b"LAB-FLUENT231").hexdigest())
    monkeypatch.setenv("LOCALAPPDATA",str(tmp_path))
    task,p,plan,case=[tmp_path/x for x in ("batch","task","plan","test.cas.h5")]
    case.write_bytes(b"mock")
    (tmp_path/"reproduction-task.md").write_text("offline")
    task.write_text(json.dumps(dict(crosscheck=dict(host=host,sources=dict(PC7="a",PC8="b",PC10="c")))))
    row=dict(paper="p",case_id="c",operation_id="o",plan="plan")
    p.write_text(json.dumps(row))
    plan.write_text(json.dumps(dict(row,solver="fluent",case=case.name,version=version,case_sha256=hashlib.sha256(b"mock").hexdigest())))
    def run():
        oa.admit(task,[p],lambda f:json.loads(f.read_bytes()),True)
    with patch.object(oa,"socket") as sock:
        sock.gethostname.return_value=host
        if not ok:
            with pytest.raises(ValueError,match="wrong native version"):run()
            return
        run()
        with pytest.raises(ValueError,match="PRIOR_RESERVATION_HOLD"):run()
        case.write_bytes(b"changed")
        with pytest.raises(ValueError,match="case changed"):run()

BODY=fx.BOOT+"""
import json
api=MagicMock()
api.__version__="0.37.0" if legacy else "0.43.0"
session=api.launch_fluent.return_value
session.get_fluent_version.return_value=version
session.rp_vars.side_effect=[0,3] if sys.argv[2]=="solve" else [3,3]
session.settings.solution.report_definitions.compute.return_value=[{"bulk":[298]}]
def save(file_name):
    Path(file_name).write_bytes(b"case")
    Path("result.dat.h5").write_bytes(b"data")
session.settings.file.write_case_data.side_effect=save
mods={"ansys":MagicMock(),"ansys.fluent":MagicMock(),"ansys.fluent.core":api}
mods["ansys"].fluent.core=api
def command(mode):
    return [sys.executable,"-I","-B","-c",sys.argv[3],sys.argv[1],mode,sys.argv[3]]
with patch.dict(sys.modules,mods),patch.object(w,"command",command),patch.object(w.fr,"command",command):
    w.worker(sys.argv[2])
    assert api.launch_fluent.call_args.kwargs["ui_mode"]==("hidden_gui" if legacy else "no_gui")
    assert session.settings.file.read_case_data.call_count==int(sys.argv[2]=="reopen")
    assert session.settings.solution.run_calculation.iterate.call_count==int(sys.argv[2]=="solve")
"""
@pytest.mark.parametrize("v",["23.1","23.1.0","24.2"])
def test_worker(v):
    t=fx.Ordinary()
    t.setUp()
    try:
        t.write(dict(t.plan,version=v))
        script=f"version={v!r}\nlegacy={v!='24.2'}\n"+BODY
        cmd=[sys.executable,"-B","-I","-c",script,str(fx.ROOT),"solve",script]
        with patch.object(lc,"command",return_value=cmd) as launch:
            code,(r,)=t.invoke()
            assert code==0 and r["state"]=="CLOSED",r
            assert r["returned"]["iteration_delta"]==3 < r["returned"]["iteration_limit"]
            assert r["readback"]["iterations_before"]==r["readback"]["iterations_after"]==3
            assert r["readback"]["pid"]!=r["ready"]["pid"]
            assert len(r["saved"])==2 and r["readback"]["additional_iterations"]==0
            assert t.invoke()[1][0]["reused"] and launch.call_count==1
    finally:t.doCleanups()

@pytest.mark.parametrize("change",["ok","self","domain","quantity","tamper","stale","blocked","missing"])
def test_review(tmp_path,change):
    from server.uncertainty_plan import review_gate
    def sha(p):return hashlib.sha256(p.read_bytes()).hexdigest()
    f=tmp_path/"source"
    f.write_text("Fig.3")
    issue=dict(field="baseline",domain="metric",question="pressure")
    if change=="blocked":issue.update(field="geometry",blocked=True)
    plan=dict(key="k",paper_sha256=sha(f),rows=[dict(request=dict(issue=issue))])
    p=tmp_path/"r4-k.json"
    p.write_text(json.dumps(plan))
    c=dict(issue,locator="p6",basis="area",unit="Pa",alternative="mass",falsifier="tap",
           next_check="compare",quantity="static",window="steady",source_type="CFD",target_type="CFD",
           status="APPROVED",evidence="source",sha256=sha(f))
    a=dict(checks=[c],executor="A04",reviewer="A03",plan_sha256=sha(p))
    if change=="self":a["reviewer"]="A04"
    if change=="domain":c["source_type"]="experiment"
    if change=="quantity":c["quantity"]=""
    if change=="tamper":f.write_text("changed")
    if change=="stale":p.write_text("{}")
    r=tmp_path/"review-k.json"
    if change!="missing":r.write_text(json.dumps(a))
    def run():return review_gate(tmp_path,tmp_path,dict(paper_file="source"),plan)
    if change=="ok":assert run()==sha(r)
    else:
        with pytest.raises(ValueError,match="R4 REVIEW"):run()

@pytest.mark.parametrize("state",["SUBMITTED","UNKNOWN","FAILED","RUNNING"])
def test_hold(tmp_path,state):
    row=dict(state=state,deadline_ns=1,plan_sha256=lc.fr.content_digest({}))
    r=lc.replay_receipt(tmp_path,{},row)
    assert r["state"]==state and r["deadline_elapsed"] and not r["retry_authorized"]
    assert r["reconciliation"]=="HOLD_RECONCILE" and not r["execution_performed"]

def test_draft(tmp_path):
    from scripts.clinic_review import draft
    p=tmp_path/"r4-key.json"
    p.write_text(json.dumps(dict(key="key",state="RECORDED",rows=[dict(request=dict(issue=dict(field="x",question="x",domain="geometry")))])))
    d=draft(p)
    assert json.loads(d.read_bytes())["checks"][0]["status"]=="REVIEW"
    with pytest.raises(FileExistsError):draft(p)

def test_bad_draft(tmp_path):
    from scripts.clinic_review import draft
    p=tmp_path/"r4-key.json"
    p.write_text('{"state":"PENDING"}')
    with pytest.raises(ValueError):draft(p)

"""C2: synthetic vendor; actual Windows jobs, disconnected owner, and ephemeral test keys."""
import os,sys,time,json,subprocess,sqlite3,copy
from pathlib import Path
from unittest.mock import MagicMock,patch
import pytest
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from server import clinic_urf as u,clinic_approval as a,clinic_reconcile as rec
from server import local_cases as lc,uncertainty_plan as research,science_workflow as wf
from server.windows_job import OwnedJob
from server.clinic_guard import Guard
import test_channel_revision as fixture
import test_local_cases as fx


@pytest.mark.parametrize("bad",["node","key","inactive","no_count","advanced","api","version","range","mismatch","write","solve"])
def test_reject_urf(bad):
    s=MagicMock()
    s.get_fluent_version.return_value="24.2" if bad=="version" else "23.1.0"
    s.rp_vars.side_effect=[None if bad=="no_count" else 0,int(bad=="advanced")]
    ctrl=s.settings.solution.controls
    ctrl.get_active_child_names.return_value=[] if bad=="node" else ["under_relaxation"]
    g=ctrl.under_relaxation
    g.get_object_names.return_value=[] if bad=="key" else ["pressure"]
    n=g["pressure"]
    n.is_active.return_value=bad!="inactive"
    n.get_state.return_value=.1 if bad=="mismatch" else .3
    if bad=="write":n.set_state.side_effect=RuntimeError("write failed")
    cfg=dict(solver="fluent",solve=bad=="solve",version="23.1",urf=dict(node="under_relaxation",
        values=dict(pressure=2 if bad=="range" else .3),basis="synthetic"))
    update=MagicMock()
    with pytest.raises((ValueError,RuntimeError)):
        u.apply(s,cfg,"0.43.0" if bad=="api" else "0.37.0",update)
    assert update.call_args.args[0]=="HOLD_URF"
    assert n.set_state.call_count==int(bad in ("advanced","mismatch","write"))
    assert not ctrl.relaxation_factor.set_state.called and not s.settings.solution.run_calculation.iterate.called

SLEEP="import subprocess,time,sys;subprocess.Popen([sys.executable,'-I','-c','import time;time.sleep(30)']);time.sleep(30)"


def sign(req,private,expire=None):
    body=dict(request=req,expires_ns=expire if expire is not None else time.time_ns()+10**11)
    return dict(body,signature=private.sign(a.encode(body)).hex())

@pytest.mark.parametrize("bad",["valid","key","tamper","expiry","identity","wrong_stage","scope"])
def test_signed(bad):
    private=Ed25519PrivateKey.generate()
    request=dict(stage="SOLVE",asset="a",reviewer="A03",executor="A04")
    signed=sign(copy.deepcopy(request),private,1 if bad=="expiry" else None)
    if bad=="key":private=Ed25519PrivateKey.generate()
    if bad=="tamper":signed["expires_ns"]+=1
    if bad=="identity":request["executor"]="A03"
    if bad=="wrong_stage":request["stage"]="BUILD"
    if bad=="scope":request["asset"]="b"
    def check():a.verify(request,signed,private.public_key().public_bytes_raw())
    if bad=="valid":check()
    else:
        with pytest.raises(ValueError,match="HOLD_APPROVAL"):check()

def test_unsigned_direct(tmp_path,monkeypatch):
    monkeypatch.setenv("P2S_R4","1")
    p=tmp_path/"plan.json"
    p.write_text('{"case_id":"demo"}')
    with pytest.raises(ValueError,match="signed workflow"):lc.run(p)
    assert not (tmp_path/".paper2simu-local").exists()

def test_write_block(tmp_path):
    with patch.object(Path,"open",side_effect=PermissionError("denied")):
        with pytest.raises(ValueError,match="HOLD_APPROVAL_IO"):a.issue(tmp_path,{},b"")


@pytest.mark.parametrize("state",["PREPARING","SUBMITTED","RUNNING","SAVING","UNKNOWN","TIMEOUT","FAILED"])
def test_no_second_owner(tmp_path,state):
    db=sqlite3.connect(":memory:")
    db.execute("create table cases(paper text,id text,op text,data text,primary key(paper,id))")
    plan=dict(paper="paper",case_id="a",operation_id="a",solver="fluent")
    row=dict(plan,state=state,job_root_pid=42,submissions=0,plan_sha256=lc.fr.content_digest(plan))
    lc.store(db,plan,row)
    old,new=lc.claim(db,plan)
    assert not new and old==row
    r=lc.replay_receipt(tmp_path,plan,old)
    assert not r["retry_authorized"] and r["reconciliation"]=="HOLD_RECONCILE"
    db.close()


@pytest.mark.parametrize("bad",["missing","inactive","mismatch"])
def test_recovery_does_not_close(tmp_path,bad):
    row=dict(state="SUBMITTED",submissions=1,first_submit_ns=1,deadline_ns=14400*10**9+1,
             guard=dict(pid=5,end_tick=8,token="a"*32))
    if bad!="missing":
        rec.fr.publish(tmp_path/("guard-"+"a"*32+".json"),dict(row["guard"],reason="OWNER_LOST",
            deadline_ns=row["deadline_ns"]+int(bad=="mismatch"),terminated=True))
    out=rec.inspect(row,tmp_path)
    assert out["classification"]==("STOP_REQUEST_ONLY" if bad=="inactive" else "HOLD_RECONCILE")
    assert out["ledger_state"]=="SUBMITTED" and out["deadline_elapsed"] and not out["retry_authorized"]

def test_unavailable_trust(tmp_path):
    with patch.object(a,"trust",side_effect=FileNotFoundError("unprovisioned")):
        with pytest.raises(ValueError,match="HOLD_TRUST"):a.authorize(tmp_path/"t",tmp_path,{},"BUILD")

def test_guard_budget():
    job=MagicMock()
    row={}
    watch=lc.Watch(job,row)
    try:
        watch.arm()
        assert row["deadline_ns"]-row["first_submit_ns"]==14_400_000_000_000
        assert row["watch_end_tick"]==watch.end
    finally:watch.close()

def test_review_link_template(tmp_path):
    from scripts.clinic_review import draft
    old=tmp_path/"r4-old.json"
    old.write_text('{"state":"RECORDED","rows":[{"decision":"REVIEW"}]}')
    src=tmp_path/"r4-new.json"
    src.write_text('{"key":"new","state":"RECORDED","rows":[]}')
    link,=wf.read(draft(src))["resolutions"]
    assert link["prior_sha256"]==a.sha(old) and link["row"]==0 and not link["finding"]

@pytest.mark.parametrize("mode",["base","revision","wal","wrong"])
def test_snapshot(tmp_path,mode):
    p=tmp_path/"snapshot.sqlite3"
    db=sqlite3.connect(p)
    db.execute("create table cases(paper text,id text,op text,data text)")
    db.execute("create table case_revisions(paper text,case_id text,input_sha256 text,data text)")
    row=dict(paper="p",case_id="c",input_sha256="x",state="SUBMITTED")
    db.execute("insert into cases values ('p','c','o',?)",(json.dumps(row),))
    db.execute("insert into case_revisions values ('p','c','x',?)",(json.dumps(row),))
    db.commit()
    db.close()
    before=a.sha(p)
    if mode=="wal":Path(str(p)+"-wal").write_bytes(b"pending")
    if mode in ("wal","wrong"):
        with pytest.raises(ValueError):rec.snapshot(p,"p","c" if mode=="wal" else "wrong")
    else:assert rec.snapshot(p,"p","c","x" if mode=="revision" else None)==row
    assert a.sha(p)==before

@pytest.mark.parametrize("ver,api,bad",[("23.1","0.37.0",False),("23.1.0","0.37.0",True),("24.2","0.43.0",False)])
def test_read_saved_urf(ver,api,bad):
    s=MagicMock()
    s.rp_vars.return_value=0
    s.get_fluent_version.return_value=ver
    ctrl=s.settings.solution.controls
    ctrl.get_active_child_names.return_value=["under_relaxation"]
    ctrl.under_relaxation.get_object_names.return_value=["pressure"]
    n=ctrl.under_relaxation["pressure"]
    n.is_active.return_value=True
    n.get_state.return_value=.4 if bad else .3
    plan=dict(version=ver,urf=dict(node="under_relaxation",values={"pressure":.3},basis="synthetic"))
    if bad:
        with pytest.raises(ValueError,match="saved URF mismatch"):u.verify_loaded(s,plan,api)
    else:assert u.verify_loaded(s,plan,api)["urf_loaded"]["after"]==0
    n.set_state.assert_not_called()
    s.settings.solution.run_calculation.iterate.assert_not_called()

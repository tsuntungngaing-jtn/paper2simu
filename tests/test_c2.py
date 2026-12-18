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

@pytest.mark.parametrize("version,api,node",[("23.1","0.37.0","under_relaxation"),
    ("23.1.0","0.37.0","under_relaxation"),("24.2","0.43.0","relaxation_factor")])
def test_setup(version,api,node):
    c=fixture.ChannelRebuild()
    c.setUp()
    try:
        cfg=dict(c.cfg,version=version,urf=dict(node=node,values=dict(pressure=.25,mom=.65),basis="synthetic"))
        (c.root/"input.json").write_text(json.dumps(cfg))
        # Insert fixture behavior at a unique hook; no production source mutation.
        prefix,sep,tail=fixture.FAKE.partition("    channel.worker()")
        assert sep and "channel.worker()" not in tail
        script=prefix+"""
    session.rp_vars.return_value=0
    ctrl=s.solution.controls
    name=cfg["urf"]["node"]
    ctrl.get_active_child_names.return_value=[name]
    g=getattr(ctrl,name)
    g.get_object_names.return_value=["pressure","mom"]
    def scalar():
        n=MagicMock()
        n.is_active.return_value=True
        n.get_state.return_value=.5
        n.set_state.side_effect=lambda val:setattr(n.get_state,"return_value",val)
        return n
    g.__getitem__.side_effect={"pressure":scalar(),"mom":scalar()}.__getitem__
    channel.worker()
    assert not s.solution.run_calculation.iterate.called
"""+tail
        command=[sys.executable,"-I","-B","-c",script,str(fx.ROOT)]
        with patch.object(fixture.builder,"command",return_value=command):
            job=fixture.builder.build(c.root,time.time_ns()+20*10**9)
        fixture.builder.check(c.root,cfg,job)
        log=wf.read(c.root/"status.json")
        assert log["urf"]["api"]==api and log["urf"]["readback"]==cfg["urf"]["values"]
        assert log["urf"]["before"]==log["urf"]["after"]==log["urf_save_iteration"]==0
        log["urf"]["readback"]["pressure"]=.5
        with pytest.raises(ValueError):fixture.builder.check_urf(cfg,log)
    finally:c.doCleanups()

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
def test_guard_hung_owner(tmp_path):
    job=OwnedJob([sys._base_executable,"-I","-c",SLEEP],str(tmp_path),before_create=lambda:None)
    try:
        row=dict(folder=str(tmp_path),deadline_ns=time.time_ns()+1500000000)
        guard=Guard(job,row,time.perf_counter_ns()+1500000000)
        job.resume()
        time.sleep(.4)
        members=job.member_pids()
        assert len(members)>=2
        time.sleep(1.6)
        assert job.active()==0 and job.exit_code()==124
        with pytest.raises(TimeoutError):guard.close()
        assert row["guard"]["state"]=="DEADLINE"
        assert row["guard"]["receipt"]["returned_ns"]<=row["deadline_ns"]
        print("HUNG",members,row["guard"],job.active(),job.exit_code())
    finally:job.close()

def test_owner_disconnect(tmp_path):
    import win32api,win32con,win32event
    script="""
from server.windows_job import OwnedJob
from server.clinic_guard import Guard
from pathlib import Path
import time,json,os,sys
j=OwnedJob([sys._base_executable,"-I","-c",sys.argv[1]],str(Path.cwd()),before_create=lambda:None)
g=Guard(j,dict(folder=str(Path.cwd()),deadline_ns=time.time_ns()+15000000000),time.perf_counter_ns()+15000000000)
j.resume()
time.sleep(.4)
print(json.dumps(j.member_pids()),flush=True)
input()
os._exit(19)
"""
    p=subprocess.Popen([sys.executable,"-I","-B","-c","import sys;sys.path.insert(0,sys.argv[2])\n"+script,SLEEP,str(fx.ROOT)],
         cwd=tmp_path,stdin=subprocess.PIPE,stdout=subprocess.PIPE,text=True)
    ids=json.loads(p.stdout.readline())
    assert len(ids)>=2
    handles=[win32api.OpenProcess(win32con.SYNCHRONIZE,False,i) for i in ids]
    p.communicate("\n",timeout=5)
    assert p.returncode==19
    assert win32event.WaitForMultipleObjects(handles,True,4000)==0
    for h in handles:h.Close()
    for _ in range(100):
        files=list(tmp_path.glob("guard-*.json"))
        if files and files[0].stat().st_size:break
        time.sleep(.02)
    result=wf.read(files[0])
    print("DISCONNECT",ids,result)
    assert result["reason"]=="OWNER_LOST" and result["terminated"] is True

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

def test_workflow_signed_resolution(monkeypatch):
    c=fixture.ChannelRebuild()
    c.setUp()
    try:
        monkeypatch.setenv("P2S_R4","1")
        t=c.t
        root=c.root
        with patch.object(t,"baseline"):c.start()
        doc=t.doc
        doc["paper_file"]="paper.txt"
        paper=root/"paper.txt"
        paper.write_text("p6: synthetic evidence, conditional thickness")
        t.write()
        folder=root/".paper2simu-science"/wf.digest(["paper","a"])[:24]
        folder.mkdir(parents=True,exist_ok=True)
        old=folder/"r4-old.json"
        old.write_text(json.dumps(dict(state="RECORDED",rows=[dict(decision="REVIEW")])))
        issue=dict(field="base_m",question="thickness",domain="geometry",unit="m",variable={"value":.00025})
        plan=dict(key="test",paper_sha256=a.sha(paper),rows=[dict(request=dict(issue=issue),
            decision="CONDITIONAL_PROPOSAL",reply=dict(card_id="fixture"))])
        src=folder/"r4-test.json"
        src.write_text(json.dumps(plan))
        review=folder/"review-test.json"
        check=dict(issue,locator="p6",basis="figure",alternative="thin",falsifier="scale",next_check="length",
            quantity="thickness",window="steady",status="APPROVED",source_type="geometry",target_type="geometry",
            evidence=paper.name,sha256=a.sha(paper),card_id="fixture")
        data=dict(reviewer="A03",executor="A04",checks=[check],plan_sha256=a.sha(src))
        review.write_text(json.dumps(data))
        key=Ed25519PrivateKey.generate()
        def run():return wf.run(t.task,True,True)
        with patch.object(research,"analyze",return_value=plan),patch.object(a,"trust",return_value=(
                key.public_key().public_bytes_raw(),"A03","A04")),patch.object(lc,"command",return_value=t.cmd) as launch:
            with pytest.raises(ValueError,match="unresolved prior"):run()
            data["resolutions"]=[dict(prior_sha256=a.sha(old),row=0,current_field="base_m",locator="p6",
                finding="bounds",rejected_alternative="impossible",recheck="scale",sha256=a.sha(paper),evidence=paper.name)]
            review.write_text(json.dumps(data))
            for stage in ("BUILD","SOLVE"):
                with pytest.raises(ValueError,match="pending"):run()
                req,=[p for p in folder.glob("request-*.json") if wf.read(p)["stage"]==stage]
                assert not launch.called
                req.with_name(req.name.replace("request-","approval-")).write_bytes(a.encode(sign(wf.read(req),key)))
            result,_=run()
            assert result["native_state"]=="CLOSED" and launch.call_count==1
            row,=lc.run(t.f.path,status=True)
            assert row["authorization_sha256"]
            assert row["guard"]["margin_ns"]==2_000_000_000
            print("SIGNED_SYNTHETIC",row["guard"],row["readback"]["iterations_before"],row["readback"]["iterations_after"])
            folder=Path(row["folder"])
            assert rec.inspect(row,folder)["classification"]=="MATCHED_RECEIPTS"
            stale=dict(row,state="SAVING")
            stale.pop("terminal_sha256")
            assert rec.inspect(stale,folder)["classification"]=="RECOVERABLE_EVIDENCE_REVIEW"
            (folder/"result.dat.h5").write_bytes(b"changed")
            assert rec.inspect(row,folder)["classification"]=="HOLD_RECONCILE"
            assert launch.call_count==1
    finally:c.doCleanups()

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

def test_java_offline_pair():
    c=fx.Ordinary()
    c.setUp()
    try:
        c.write(dict(case_id="J",recipe="recipe.java"))
        cmd=[sys.executable,"-B","-I","-c",fx.COMSOL,str(fx.ROOT),fx.JAVA]
        with patch.object(lc,"command",return_value=cmd):
            r,=lc.run(c.path)
        assert r["state"]=="CLOSED",r
        receipt=rec.inspect(r,Path(r["folder"]))
        assert receipt["classification"]=="JAVA_PAIR_REVIEW",receipt
        assert receipt["independent_process"]=="NOT_VERIFIED"
    finally:c.doCleanups()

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

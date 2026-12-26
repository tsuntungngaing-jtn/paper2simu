"""Windows Job integration. Executed in the required Windows offline job."""
from test_c2 import (
    Ed25519PrivateKey, Guard, OwnedJob, Path, SLEEP, a, fixture, fx, json, lc, patch, pytest, rec, research, sign, subprocess, sys, time, wf,
)


@pytest.mark.parametrize("version,api,node",[("23.1","0.37.0","under_relaxation"),
    ("23.1.0","0.37.0","under_relaxation"),("24.2","0.43.0","relaxation_factor"),
    ("25.2","0.40.1","relaxation_factor")])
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

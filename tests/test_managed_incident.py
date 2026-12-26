"""Redacted shape replay and synthetic host approvals. No vendor, host trust or production files."""
from contextlib import closing
from pathlib import Path
from types import SimpleNamespace
import asyncio
import json
import sqlite3
import time
import socket

import pytest
from server import fyp_incident as inc, fyp_managed as queue, managed_workflow as managed
from server import workflow_progress, discovery
from scripts import managed_queue


def write(path,data):
    path.write_text(json.dumps(data),encoding="utf8")
    return inc.sha(path)


@pytest.fixture
def scene(tmp_path,monkeypatch):
    root=tmp_path/"round"
    name="re800"
    case=root/name
    native=case/".paper2simu-local"
    child=native/"revision-fixture"
    parent=native/"run-fixture"
    child.mkdir(parents=True)
    parent.mkdir()
    (child/"NativeRecipe.java").write_text("/* synthetic only */")
    (child/"events.jsonl").write_text('{"phase":"PREPARING"}\n{"phase":"LAUNCHING"}\n')
    (child/"progress.log").write_text("70% Boolean operation")
    for i in range(13):
        (child/f"fixture-{i}").touch()
    task=case/"task.json"
    identity=dict(operation_id="op800",case_id="fixture-800",paper="test")
    write(task,identity)
    start=1798015040556031400
    end=1798029440556031400
    now=end+100*10**9
    monkeypatch.setattr(inc,"time",SimpleNamespace(time_ns=lambda:now))
    boot=dict(record=12,started_ns=start-10**11)
    new=dict(record=13,started_ns=end+10**9)
    monkeypatch.setattr(managed,"boot_marker",lambda:new)
    monkeypatch.setattr(managed,"uptime_ns",lambda:90*10**9)
    monkeypatch.setattr(inc.windows_job,"process_identity",lambda pid:None)
    monkeypatch.setattr(managed,"audit",lambda row,root:None)
    common=dict(identity,workflow_owner="owner",workflow_boot=boot,first_submit_ns=start,deadline_ns=end,
                solver="comsol",watch_end_tick=270460841308600)
    base=dict(common,state="CLOSED",exit_code=0,active_at_close=0,submissions=1,
              input_sha256="parent",job_root_pid=100,job_created=start/1e9-1,independent_pid=200,
              folder=str(parent),empty_observed_ns=start+1,finished_ns=start+2)
    base["terminal_sha256"]=write(parent/"terminal-c2.json",base)
    guard=dict(token="a"*32,pid=500,job_root_pid=300,state="ARMED",deadline_ns=end,
               end_tick=270460841308600,margin_ns=2000000000)
    last=dict(common,state="PREPARING",submissions=0,job_root_pid=300,job_created=1798015696.712,
              supervisor_pid=400,supervisor_birth=start/1e9-2,guard=guard,
              started_ns=start+500*10**9,folder=str(child),revision_of="parent",parent_binding=None,
              input_sha256=inc.sha(child/"NativeRecipe.java"),evidence=dict(parent_job=[100,base["job_created"]]))
    rows=[base,last]
    monkeypatch.setattr(queue.campaign,"ledger_rows",lambda path:rows if path==task else [])
    cases={name:dict(task=task.name,task_sha256=inc.sha(task),case_id=identity["case_id"],operation_id="op800"),
           "re1000":dict(task="task.json",operation_id="op1000")}
    frozen=dict(host=socket.gethostname(),paper="test",root=str(root),round_id="r",cases=cases)
    pin=write(root/"fyp.json",frozen)
    owner=SimpleNamespace(root=case,task=task,key="owner",cfg=dict(fyp_sha256=pin),
                          check_binding=lambda *a:None,check=lambda *a:None)
    record=dict(action="RESERVED",reserved=True,owner="owner",complete=False,round_id="r")
    ledger=root/".fyp.sqlite3"
    with closing(sqlite3.connect(ledger)) as db,db:
        db.execute("CREATE TABLE journal(pin,name,event)")
        db.execute("INSERT INTO journal VALUES(?,?,?)",(pin,name,json.dumps(record)))
    monkeypatch.setattr(queue,"validate",lambda *args:None)
    queue.claim_round(root,frozen,pin)
    return SimpleNamespace(**locals())


@pytest.mark.parametrize("fault",["same_boot","clock","live","reuse","guard","release","ready","terminal",
                                   "parent","drill","reset","owner","recipe","started","late","folder"])
def test_refuse(scene,monkeypatch,fault):
    s=scene
    if fault=="same_boot": monkeypatch.setattr(managed,"boot_marker",lambda:s.boot)
    if fault=="clock": monkeypatch.setattr(managed,"uptime_ns",lambda:101*10**9)
    if fault in ("live","reuse","guard"):
        target=500 if fault=="guard" else 300
        monkeypatch.setattr(inc.windows_job,"process_identity",lambda pid:
            s.last["job_created"]+int(fault=="reuse") if pid==target else None)
    if fault in ("ready","release"): (s.child/(fault+".json")).write_text("{}")
    if fault=="terminal": (s.child/"terminal-c2.json").write_bytes((s.parent/"terminal-c2.json").read_bytes())
    if fault=="parent": s.last["evidence"]["parent_job"][0]+=1
    if fault=="drill": s.last["folder"]=str(s.native/"stop-drill")
    if fault=="reset": s.last["launch_phase"]="NOT_STARTED"
    if fault=="owner": s.last["workflow_owner"]="foreign"
    if fault=="recipe": (s.child/"NativeRecipe.java").write_text("changed")
    if fault=="started": s.last["submissions"]=1
    if fault=="late": s.last["deadline_ns"]+=1
    if fault=="folder": s.last["folder"]=str(s.parent)
    before=s.ledger.read_bytes()
    assert not workflow_progress.precreate(s.last,s.base,s.owner.key)
    with pytest.raises(ValueError):
        inc.review(s.owner,False)
    assert s.ledger.read_bytes()==before


@pytest.mark.parametrize("missing",["HKLM64","PublicKeyHex","ReviewerSID","ExecutorSID","IncidentReviewerSID"])
def test_missing_host_trust(scene,monkeypatch,missing):
    import sys
    from contextlib import nullcontext
    def open_key(*args):
        if missing=="HKLM64":
            raise FileNotFoundError
        return nullcontext("fixture")
    def query(key,name):
        if name==missing:
            raise FileNotFoundError
        return "private-value",1
    registry=SimpleNamespace(OpenKey=open_key,QueryValueEx=query,REG_SZ=1,
                             KEY_READ=1,KEY_WOW64_64KEY=2,HKEY_LOCAL_MACHINE=0)
    monkeypatch.setitem(sys.modules,"winreg",registry)
    monkeypatch.setattr(inc.approval,"trust",lambda:inc.approval.machine_values(
        "PublicKeyHex","ReviewerSID","ExecutorSID"))
    result=inc.review(scene.owner,False)
    assert result["state"]=="REVIEW_REQUIRED" and result["approval"]=="MISSING"
    assert missing in result["trust"] and "private-value" not in result["trust"]
    assert result["request_sha256"]==inc.sha(Path(result["request_file"]))
    assert Path(result["approval_file"]).name=="approval-"+inc.wf.digest(result["request"])+".json"
    with pytest.raises(ValueError,match="HOLD_TRUST"):
        inc.review(scene.owner,True)
    assert not list(Path(result["request_file"]).parent.glob("accepted-*"))


def test_signed_disposition(scene,monkeypatch):
    s=scene
    keys=pytest.importorskip("cryptography.hazmat.primitives.asymmetric.ed25519")
    key=keys.Ed25519PrivateKey.generate()
    monkeypatch.setattr(inc,"authority",lambda:key.public_key().public_bytes_raw())
    before=inc.inventory(s.native),s.ledger.read_bytes()
    entries={"re800":(None,"owner",None),"re1000":(None,"later",None)}
    def head():
        return managed_queue.head(s.root/"fyp.json",s.pin,s.cases,entries)
    assert head()=="re800"
    report=inc.review(s.owner,False)
    assert inc.review(s.owner,False)==report
    req=report["request"]
    assert req["file_count"]==16 and req["release"]==req["exit_code"]==req["hard_stop"]=="UNKNOWN"
    assert req["scientific_pass"] is req["retry_authorized"] is False
    path=Path(report["request_file"])
    signed=path.with_name(path.name.replace("request-","approval-"))
    with pytest.raises((ValueError,FileNotFoundError)):
        inc.review(s.owner,True)
    proof=dict(request=req,expires_ns=time.time_ns()+10**11)
    write(signed,dict(proof,signature="00"))
    with pytest.raises(ValueError,match="signature"):
        inc.review(s.owner,True)
    write(signed,dict(proof,signature=key.sign(inc.approval.encode(proof)).hex()))
    accepted=inc.review(s.owner,True)
    assert inc.review(s.owner,True)==accepted and head()=="re1000"
    assert accepted["state"]=="ADMIN_ARCHIVED_UNMET"
    done={s.name:s.record}
    inc.apply(s.root,s.frozen,s.pin,done)
    queue.neighbors(s.root,s.cases,"re1000",done)
    assert done[s.name]["complete"] and not done[s.name]["physical_pass"]
    assert (inc.inventory(s.native),s.ledger.read_bytes())==before
    assert not (s.root/"re1000"/".paper2simu-local").exists()
    (s.child/"progress.log").write_text("changed")
    with pytest.raises(ValueError):
        head()


@pytest.fixture
def ordinary(scene,monkeypatch):
    s=scene
    monkeypatch.setattr(managed,"account",lambda:"fixture-user")
    s.owner.cfg.update(s.identity,action="RUN_AND_REVIEW",r4=False,sid="fixture-user",
                       host=socket.gethostname(),root=str(s.case))
    s.owner.profile=s.root.parent/"fixture-profile.json"
    s.record["owner"]=s.owner.key=write(s.owner.profile,s.owner.cfg)
    for row in s.rows:
        row["workflow_owner"]=s.owner.key
    with closing(sqlite3.connect(s.ledger)) as db,db:
        db.execute("UPDATE journal SET event=?",(json.dumps(s.record),))
    science=s.case/".paper2simu-science"/inc.wf.digest(list(inc.local.identity(s.base)[:2]))[:24]
    science.mkdir(parents=True)
    s.snapshot=science/"submitted.json"
    s.base["science_snapshot_sha256"]=write(s.snapshot,{"asset_sha256":"parent"})
    s.base["terminal_sha256"]=write(s.parent/"terminal-c2.json",
        {k:v for k,v in s.base.items() if k!="terminal_sha256"})
    report=inc.review(s.owner,False)
    s.request=Path(report["request_file"])
    s.grant=[report["request_sha256"],"host-user-decision-1"]
    return s


@pytest.mark.parametrize("fault",["wrong-request","missing-ref","r4","r4-snapshot","signed","new-boot",
                                  "lost-proof","release","changed-files","owner","different-host","enterprise"])
def test_personal_refusal(ordinary,monkeypatch,fault):
    s=ordinary
    if fault=="wrong-request": s.grant[0]=inc.wf.digest(inc.wf.read(s.request))
    if fault=="missing-ref": s.grant[1]=" "
    if fault=="r4": s.owner.cfg["r4"]=True
    if fault=="r4-snapshot": s.base["science_snapshot_sha256"]=write(s.snapshot,{"approval_key":"old"})
    if fault=="signed": (s.request.parent/"approval-previous.json").touch()
    if fault=="new-boot": monkeypatch.setattr(managed,"boot_marker",lambda:dict(s.new,record=14))
    if fault=="lost-proof": monkeypatch.setattr(managed,"boot_marker",lambda:s.boot)
    if fault=="release": (s.child/"release.json").touch()
    if fault=="changed-files": (s.child/"progress.log").write_text("changed")
    if fault=="owner": s.owner.key="foreign"
    if fault=="different-host": monkeypatch.setattr(inc.socket,"gethostname",lambda:"other-host")
    if fault=="enterprise": s.owner.cfg["governance"]="enterprise"
    before=s.ledger.read_bytes()
    with pytest.raises((ValueError,FileNotFoundError)):
        inc.review(s.owner,True,personal=s.grant)
    assert not list(s.request.parent.glob("accepted-*.json")) and s.ledger.read_bytes()==before


def test_personal_mcp_and_reconnect(ordinary,monkeypatch):
    from contextlib import nullcontext
    pytest.importorskip("win32crypt")
    pytest.importorskip("mcp")
    s=ordinary
    before=inc.inventory(s.case),s.ledger.read_bytes()
    entries={s.name:(None,s.owner.key,None),"re1000":(None,"later",None)}
    def head():
        return managed_queue.head(s.root/"fyp.json",s.pin,s.cases,entries)
    assert head()==s.name
    monkeypatch.setattr(managed,"enrolled",lambda *a:nullcontext(s.owner))
    monkeypatch.setattr(managed.standalone,"exclusive",nullcontext)
    def reconcile(grant):
        service=managed.Service(s.task,s.owner.key)
        try:
            api=managed.create(service,incident="personal",personal=grant)
            tool,=asyncio.run(api.list_tools())
            assert tool.name=="workflow_reconcile"
            args=dict(operation_id="op800",enrollment_sha256=s.owner.key)
            return json.loads(asyncio.run(api.call_tool(tool.name,args))[0].text)
        finally:
            service.close()
    assert reconcile(["0"*64,s.grant[1]])["state"]=="HOLD_RECONCILE"
    accepted=reconcile(s.grant)
    assert accepted["state"]=="ADMIN_ARCHIVED_UNMET"
    assert accepted["execution_performed"] is accepted["scientific_pass"] is accepted["retry_authorized"] is False
    assert head()=="re1000"
    monkeypatch.setattr(managed,"boot_marker",lambda:dict(s.new,record=14))
    assert reconcile(s.grant)==accepted and head()=="re1000"
    with monkeypatch.context() as other:
        other.setattr(managed,"account",lambda:"foreign")
        with pytest.raises(ValueError,match="wrong original"):
            head()
    assert reconcile([s.grant[0],"different"])["state"]=="HOLD_RECONCILE"
    path,=s.request.parent.glob("accepted-*.json")
    request=inc.wf.read(path)["request"]
    assert request["resource_evidence"]["current"]==s.new
    assert request["release"]==request["exit_code"]==request["hard_stop"]=="UNKNOWN"
    assert (inc.inventory(s.case),s.ledger.read_bytes())==before
    assert not (s.root/"re1000"/".paper2simu-local").exists()
    extra=s.request.parent/("accepted-"+inc.hashlib.sha256(b"{}").hexdigest()+".json")
    extra.write_bytes(b"{}")
    with pytest.raises(ValueError,match="conflicting"):
        head()
    extra.unlink()
    with pytest.raises(ValueError,match="no skip"):
        queue.dispatch(s.owner,lambda _:pytest.fail("must not relaunch"))
    assert (inc.inventory(s.case),s.ledger.read_bytes())==before
    (s.child/"progress.log").write_text("changed")
    with pytest.raises(ValueError):
        head()
    (s.child/"progress.log").write_text("70% Boolean operation")
    assert head()=="re1000"
    altered=inc.wf.read(path)
    path.unlink()
    for proof in (altered["user_proof"],None):
        raw=inc.approval.encode(dict(altered,authorization_ref="other",user_proof=proof))
        fake=path.parent/("accepted-"+inc.hashlib.sha256(raw).hexdigest()+".json")
        fake.write_bytes(raw)
        with pytest.raises(ValueError):
            head()
        fake.unlink()


def test_personal_cli_rejects_wrong_host(tmp_path):
    import subprocess,sys
    pytest.importorskip("mcp")
    root=tmp_path/"round"
    (root/"re800").mkdir(parents=True)
    pin=write(root/"fyp.json",dict(cases={"re800":dict(operation_id="test")}))
    profile=tmp_path/"host.json"
    stamp=write(profile,dict(host="other-"+socket.gethostname(),root=str(root/"re800"),
                             operation_id="test",fyp_sha256=pin))
    before=inc.inventory(tmp_path)
    result=subprocess.run([sys.executable,"-B",managed_queue.__file__,"--personal-archive","re800",
                           "0"*64,"fixture","--profile",str(profile),stamp],capture_output=True,timeout=60)
    assert result.returncode==3,result.stderr
    observation=json.loads(result.stdout)
    reason="WRONG_SCOPE" if sys.platform=="win32" else "Native Windows Job support required"
    assert observation["state"]=="HOLD_RECONCILE" and reason in observation["reason"]
    assert inc.inventory(tmp_path)==before


def test_reconciliation_service_has_no_launch_tool(tmp_path):
    pytest.importorskip("mcp")
    service=managed.Service(tmp_path/"not-loaded","test")
    try:
        api=managed.create(service,incident="review")
        assert [t.name for t in asyncio.run(api.list_tools())]==["workflow_reconcile"]
    finally:
        service.close()


def test_figure_fallback(tmp_path):
    pdf=pytest.importorskip("pymupdf")
    path=tmp_path/"source.pdf"
    with pdf.open() as article:
        article.new_page().insert_text((20,20),"Fig. 1")
        article.save(path)
    report=dict(binding=dict(repair_source=dict(paper_sha256=inc.sha(path))))
    doc=dict(paper_file=path.name,improvement={})
    pages,images=discovery.figure_evidence(tmp_path,doc,report,dict(paper=[dict(page=1,excerpt="Fig. 1")]))
    assert pages[0]["page"]==1 and images[0].startswith(b"\x89PNG")
    path.write_bytes(b"changed")
    with pytest.raises(ValueError,match="changed figure"):
        discovery.figure_evidence(tmp_path,doc,report,{})



def test_progress_is_diagnostic(tmp_path):
    folder=tmp_path/"comsol-1"
    folder.mkdir()
    (folder/"progress.log").write_text("Geometry 70%\nMesh")
    row=dict(workflow_owner="bound",solver="comsol",state="PREPARING",submissions=0)
    assert inc.local.build_observations(tmp_path,row)
    assert inc.local.build_observations(tmp_path,row)
    assert not inc.local.build_observations(tmp_path,row)
    assert row["state"]=="PREPARING" and row["submissions"]==0


def test_single_successor(tmp_path):
    root=tmp_path/"study"
    root.mkdir()
    frozen=dict(round_id="next",paper="paper",cases=dict(a=dict(case_id="a",operation_id="new",
                admission="managed-successor-v1",previous_sha256="original")))
    queue.claim_round(root,frozen,"one")
    queue.claim_round(root,frozen,"one")
    frozen["round_id"]="other"
    frozen["cases"]["a"]["operation_id"]="different"
    with pytest.raises(ValueError,match="already has a successor"):
        queue.claim_round(root,frozen,"two")


@pytest.mark.parametrize("mode",["signed","personal","r4-predecessor"])
def test_five_then_successor(tmp_path,monkeypatch,mode):
    root=tmp_path/"original"
    root.mkdir()
    names=["re300","re100","re500","re800","re1000"]
    records={}
    monkeypatch.setattr(inc.campaign,"ledger_rows",lambda task:records.get(task,[]))
    monkeypatch.setattr(inc.windows_job,"process_identity",lambda pid:None)
    monkeypatch.setattr(managed,"audit",lambda *args:None)
    if mode=="signed":
        key=pytest.importorskip("cryptography.hazmat.primitives.asymmetric.ed25519").Ed25519PrivateKey.generate()
        monkeypatch.setattr(inc,"authority",lambda:key.public_key().public_bytes_raw())
    metrics={"f":dict(reference=0.01,unit="1")}
    def selection(folder,subset):
        selected=[]
        for name in subset:
            d=folder/name
            d.mkdir(parents=True)
            paper=write(d/"paper.txt","source")
            op=folder.name+name
            recipe=write(d/"source.java",op)
            identity=dict(paper="paper",operation_id=op,case_id=name)
            write(d/"plan.json",dict(identity,recipe="source.java",case_sha256=recipe))
            task=write(d/"task.json",dict(identity,plan="plan.json",metrics=metrics,paper_file="paper.txt"))
            admission=(dict(admission="managed-successor-v1",previous_register=str(root/"fyp.json"))
                       if folder!=root else dict(admission="first-managed-v1",never_submitted=True))
            selected.append(dict(directory=name,case_id=name,operation_id=op,task="task.json",task_sha256=task,
                    reference=dict(case_id=name,source="paper",metrics_sha256=inc.wf.digest(metrics)),**admission))
        return dict(selected=selected,round_id=folder.name,paper="paper",paper_sha256=paper,host=socket.gethostname(),
                    root=str(folder),authorized=True,authorization_ref="fixture")
    spec=selection(root,names)
    file=root/"selection.json"
    pin=queue.prepare(file,write(file,spec))
    frozen=inc.wf.read(root/"fyp.json")
    cfg=dict(fyp_sha256=pin,action="RUN_AND_REVIEW")
    def run(owner):
        assert not records.get(owner.task)
        folder=owner.root/".paper2simu-local"/"baseline"
        folder.mkdir(parents=True)
        end=time.time_ns()-10000
        start=end-inc.local.FOUR_HOURS_NS
        row=dict(inc.wf.read(owner.task),solver="comsol",state="CLOSED",input_sha256="old",
                 first_submit_ns=start,deadline_ns=end,submissions=1,workflow_owner=owner.key,job_created=1,
                 job_root_pid=10,active_at_close=0,empty_observed_ns=end-2,finished_ns=end-1,exit_code=0,folder=str(folder))
        science=owner.root/".paper2simu-science"/inc.wf.digest(list(owner.identity[:2]))[:24]
        science.mkdir(parents=True)
        row["science_snapshot_sha256"]=write(science/"submitted.json",dict(asset_sha256=row["input_sha256"]))
        if mode=="r4-predecessor" and owner.root.name==names[0]:
            row["authorization_sha256"]="a"*64
        row["terminal_sha256"]=write(folder/"terminal-c2.json",row)
        records[owner.task]=[row]
        return dict(state="EXPIRED_UNMET")
    for i,name in enumerate(names):
        task=root/name/"task.json"
        owner=SimpleNamespace(root=root/name,key="profile"+name,task=task,identity=inc.local.identity(inc.wf.read(task)),
                cfg=cfg,folder=root/name/"science",check=lambda *a:None)
        result=queue.dispatch(owner,run)
        assert result["remaining"]==names[i+1:] and not result["scientific_pass"]
        assert result["case"]["action"]=="EXPIRED_UNMET"
    old=inc.inventory(root)
    folder=tmp_path/"new"
    spec=selection(folder,names[:4])
    for entry in spec["selected"]:
        entry["previous_sha256"]=pin
    file=folder/"selection.json"
    if mode=="signed":
        stamp=write(file,spec)
        for name in names[:4]:
            with pytest.raises(ValueError,match="pending"):
                queue.prepare(file,stamp)
            path,=[p for p in folder.glob("request-*.json") if not p.with_name(p.name.replace("request-","approval-")).exists()]
            proof=dict(request=inc.wf.read(path),expires_ns=time.time_ns()+10**11)
            write(path.with_name(path.name.replace("request-","approval-")),dict(proof,signature=key.sign(inc.approval.encode(proof)).hex()))
    else:
        spec["governance"]="personal-v1"
        with pytest.raises(ValueError):
            queue.prepare(file,write(file,spec))  # inherited grant
        spec["authorization_ref"]="independent-new-study"
        stamp=write(file,spec)
        if mode=="r4-predecessor":
            with pytest.raises(ValueError):
                queue.prepare(file,stamp)
            assert not (folder/"fyp.json").exists() and old==inc.inventory(root)
            return
    newpin=queue.prepare(file,stamp)
    new=inc.wf.read(folder/"fyp.json")
    task=folder/names[3]/"task.json"
    owner=SimpleNamespace(root=task.parent,identity=inc.local.identity(inc.wf.read(task)),task=task,
                          cfg=dict(cfg,fyp_sha256=newpin,r4=False))
    if mode=="personal":
        assert not list(folder.glob("request-*.json")) and not list(folder.glob("approval-*.json"))
        with pytest.raises(ValueError):
            queue.validate(folder/"fyp.json",new,owner)
        owner.cfg["governance"]="personal-v1"
    queue.validate(folder/"fyp.json",new,owner)
    queue.claim_round(folder,new,newpin)
    if mode=="personal":
        plan=task.parent/"plan.json"
        plan.write_bytes(plan.read_bytes()+b" ")
        with pytest.raises(ValueError):
            queue.validate(folder/"fyp.json",new,owner)
    assert old==inc.inventory(root) and not (folder/".fyp.sqlite3").exists()

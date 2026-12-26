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


def test_five_then_successor(tmp_path,monkeypatch):
    root=tmp_path/"original"
    root.mkdir()
    names=["re300","re100","re500","re800","re1000"]
    records={}
    monkeypatch.setattr(inc.campaign,"ledger_rows",lambda task:records.get(task,[]))
    monkeypatch.setattr(inc.windows_job,"process_identity",lambda pid:None)
    monkeypatch.setattr(managed,"audit",lambda *args:None)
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
    stamp=write(file,spec)
    for name in names[:4]:
        with pytest.raises(ValueError,match="pending"):
            queue.prepare(file,stamp)
        path,=[p for p in folder.glob("request-*.json") if not p.with_name(p.name.replace("request-","approval-")).exists()]
        proof=dict(request=inc.wf.read(path),expires_ns=time.time_ns()+10**11)
        write(path.with_name(path.name.replace("request-","approval-")),dict(proof,signature=key.sign(inc.approval.encode(proof)).hex()))
    newpin=queue.prepare(file,stamp)
    new=inc.wf.read(folder/"fyp.json")
    queue.validate(folder/"fyp.json",new,SimpleNamespace(root=folder/name,identity=inc.local.identity(inc.wf.read(folder/name/"task.json")),
                  task=folder/name/"task.json",cfg=cfg))
    queue.claim_round(folder,new,newpin)
    assert old==inc.inventory(root) and not (folder/".fyp.sqlite3").exists()

"""PC9 field-pattern replay. IDs and observed timeout times from the supplied
summary. Files, clocks, host, metric and process probes are synthetic."""
import json
import socket
import sqlite3
from contextlib import closing
from pathlib import Path

import pytest
from server import fyp_legacy as old, fyp_managed as queue, science_workflow as wf

PATTERN = [(300,3852,896,None),(100,24644,7088,None),(500,18704,8292,1797807040330320900),
           (800,30796,28324,1797821600899632600),(1000,14580,16064,1797836161283644700)]
NOW = 1798000000000000000


def put(path,obj):
    path.write_text(json.dumps(obj),encoding="utf8")


def legacy(root,pattern,doc=None,*,report_only=False):
    re,pid,child,empty = pattern
    storage=root/".paper2simu-local"
    storage.mkdir(parents=True)
    task=root/"old.json"
    doc=dict(doc or dict(case_id=f"Re{re}",paper="fixture",metrics={"bulk":100}),
             operation_id=f"old{re}",paper_file="paper.txt")
    put(task,doc)
    (root/"paper.txt").write_text("fixture")
    paper,case,op=old.local.identity(doc)
    file=storage/"cases.sqlite3"
    end=(empty or 1797700000000000000)-100
    start=end-old.local.FOUR_HOURS_NS
    with closing(sqlite3.connect(file)) as db, db:
        db.executescript("""CREATE TABLE cases(paper,id,op,data);
        CREATE TABLE case_revisions(paper,case_id,input_sha256,data);
        CREATE TABLE case_timings(job,events);""")
        for index,job in enumerate([pid,child]):
            timeout=bool(index and empty)
            folder=storage/str(job)
            folder.mkdir()
            token=f"{job:032x}"
            (folder/"NativeRecipe.java").write_text(str(job))
            stamp=old.sha(folder/"NativeRecipe.java")
            when=end if timeout else start+1000*(index+1)
            gr=dict(reason="DEADLINE" if timeout else "DISARMED",terminated=True if timeout else None,
                    end_tick=10,deadline_ns=end,pid=job+1,token=token,request_ns=when,returned_ns=when+1)
            put(folder/f"guard-{token}.json",gr)
            guard=dict(token=token,pid=job+1,job_root_pid=job,deadline_ns=end,end_tick=10,
                       receipt=gr,state=gr["reason"])
            put(folder/"release.json",dict(operation_id=doc["operation_id"],deadline_ns=end))
            row=dict(paper=doc["paper"],case_id=doc["case_id"],operation_id=doc["operation_id"],
                     job_root_pid=job,job_created=start/1e9-1,first_submit_ns=start,deadline_ns=end,
                     started_ns=start+index*1500-1,finished_ns=when+200,submissions=1,
                     guard=guard,active_at_close=0,folder=str(folder),solver="comsol",input_sha256=stamp)
            if index:
                row.update(revision_of=base)
            else:
                base=stamp
            if timeout:
                row.update(state="TIMEOUT",exit_code=124,empty_observed_ns=empty,stop_requested_ns=when)
            else:
                java=folder/"java"
                java.mkdir()
                for name,data in {"model.mph":"field","edit.mph":"edited","edit-copy.txt":"edit.mph",
                                  "results.csv":"quantity,computed,reopened\nbulk,130,130\n"}.items():
                    (java/name).write_text(data)
                row.update(state="CLOSED",exit_code=0,ready=dict(folder=str(java),pid=job+2),
                           returned=dict(pid=job+2),readback=old.read_results(java))
                for k in ("ready","returned"):
                    put(folder/(k+".json"),row[k])
            if not index and report_only:
                science=root/".paper2simu-science"/wf.digest([paper,case])[:24]
                science.mkdir(parents=True)
                binding=dict(operation=op,metrics=doc["metrics"])
                (science/"submitted.json").write_bytes(wf.encode(binding).encode())
                row["science_snapshot_sha256"]=wf.digest(binding)
            put(folder/"terminal-c2.json",row)
            row["terminal_sha256"]=old.sha(folder/"terminal-c2.json")
            key=[socket.gethostname(),doc["paper"],doc["case_id"],doc["operation_id"],"comsol",
                 job,row["job_created"],stamp]
            if not index and report_only:
                put(science/"report.json",dict(paper=paper,case=case,operation=op,binding=binding,
                    native_events=dict(job_key=key),deadline_ns=end,task_sha256=wf.digest(doc),
                    submitted=1,native_asset=stamp,native_state="CLOSED"))
            else:
                db.execute("INSERT INTO case_timings VALUES(?,?)",(json.dumps(key),json.dumps(dict(job_key=key))))
            table="case_revisions" if index else "cases"
            db.execute(f"INSERT INTO {table} VALUES(?,?,?,?)",(paper,case,stamp if index else op,json.dumps(row)))
    return task,file


def probes(monkeypatch):
    monkeypatch.setattr(old.windows_job,"process_identity",lambda pid:None)
    monkeypatch.setattr(old.time,"time_ns",lambda:NOW)


def test_ten_receipts(tmp_path,monkeypatch):
    probes(monkeypatch)
    jobs=[]
    for pattern in PATTERN:
        task,file=legacy(tmp_path/str(pattern[0]),pattern)
        before={p:p.read_bytes() for p in task.parent.rglob("*") if p.is_file()}
        jobs.extend(old.audit(task,old.sha(file))["jobs"])
        assert before=={p:p.read_bytes() for p in task.parent.rglob("*") if p.is_file()}
    assert sum(j["classification"]=="LEGACY_CLOSED" and j["empty_observed_ns"] is None for j in jobs)==7
    assert [j["empty_observed_ns"] for j in jobs if j["classification"]=="LEGACY_EXPIRED"]==[x[3] for x in PATTERN[2:]]
    assert not any(j["retry_authorized"] for j in jobs)


@pytest.mark.parametrize("fault",["live","unknown","host","tamper","guard","residual","clock","missing","changed","duplicate"])
def test_hold(tmp_path,monkeypatch,fault):
    probes(monkeypatch)
    task,file=legacy(tmp_path,PATTERN[2])
    pin=old.sha(file)
    with closing(sqlite3.connect(file)) as db,db:
        row=wf.decode(db.execute("select data from case_revisions").fetchone()[0])
        folder=Path(row["folder"])
        if fault=="live":
            monkeypatch.setattr(old.windows_job,"process_identity",lambda pid:row["job_created"])
        if fault=="unknown":
            monkeypatch.setattr(old.windows_job,"process_identity",lambda pid:(_ for _ in ()).throw(OSError()))
        if fault=="host":
            monkeypatch.setattr(old.socket,"gethostname",lambda:"elsewhere")
        if fault=="guard":
            put(next(folder.glob("guard-*.json")),{})
        if fault=="tamper":
            put(folder/"terminal-c2.json",{})
        if fault=="residual":
            row["active_at_close"]=1
        if fault=="clock":
            row["first_submit_ns"]+=1
        if fault=="missing":
            del row["empty_observed_ns"]
        if fault=="duplicate":
            db.execute("insert into case_revisions select * from case_revisions")
        if fault in ("missing","clock","residual","changed"):
            del row["terminal_sha256"]
            put(folder/"terminal-c2.json",row)
            row["terminal_sha256"]=old.sha(folder/"terminal-c2.json")
            db.execute("update case_revisions set data=?",(json.dumps(row,indent=1),))
    with pytest.raises((ValueError,OSError,KeyError)):
        old.audit(task,pin if fault=="changed" else old.sha(file))



def test_enrolled_clock_queue(tmp_path,monkeypatch):
    from types import SimpleNamespace
    from server import fyp
    probes(monkeypatch)
    parent=tmp_path/"new"
    parent.mkdir()
    cases={name:dict(operation_id="fresh"+name) for name in ("Re300","Re100")}
    file=parent/"fyp.json"
    frozen=dict(round_id="fresh",paper="fixture",cases=cases)
    put(file,frozen)
    pin=old.sha(file)
    for name in cases:
        (parent/name).mkdir()
        put(parent/name/"task.json",{})
    def enrollment(name):
        root=parent/name
        return SimpleNamespace(cfg={"fyp_sha256":pin},root=root,task=root/"task.json",key=name,
            identity=("fixture",name.casefold(),"fresh"+name.casefold()),folder=root,
            check=lambda row,base:None)
    first,second=map(enrollment,cases)
    rows=[]
    monkeypatch.setattr(queue,"validate",lambda *args:None)
    monkeypatch.setattr(queue,"neighbors",lambda *args:None)
    monkeypatch.setattr(queue.campaign,"ledger_rows",lambda task:rows)
    monkeypatch.setattr(fyp,"describe",lambda row:dict(reopen="VERIFIED"))
    def dispatch(owner,run):
        return fyp.dispatch(run,"new",owner.task,True,None,owner=owner)
    with pytest.raises(ValueError):
        dispatch(second,lambda _:pytest.fail("skip"))
    with pytest.raises(ValueError,match="workflow_run"):
        wf.run(first.task,True)
    start=NOW-10**9
    def launch(owner):
        rows.append(dict(state="SUBMITTED",workflow_owner=owner.key,paper="fixture",case_id=owner.root.name,
                         operation_id="fresh"+owner.root.name,first_submit_ns=start,deadline_ns=start+old.local.FOUR_HOURS_NS))
        return dict(state="RUNNING")
    assert dispatch(first,launch)["state"]=="OBSERVE_ORIGINAL"
    never=lambda _:pytest.fail("duplicate")
    assert dispatch(first,never)["state"]=="OBSERVE_ORIGINAL"
    with pytest.raises(ValueError):
        dispatch(second,never)
    rows[0].update(state="CLOSED",job_root_pid=42,job_created=1,active_at_close=0,exit_code=0,
                   submissions=1,empty_observed_ns=NOW,finished_ns=NOW,terminal_sha256="synthetic")
    blocked=dispatch(first,lambda _:dict(state="EXHAUSTED"))
    assert blocked["state"]=="BLOCKED_REDIAGNOSE" and blocked["case"]["first_submit_ns"]==start
    assert blocked["remaining"]==list(cases)
    with pytest.raises(ValueError):
        dispatch(second,never)
    monkeypatch.setattr(old.time,"time_ns",lambda:start+old.local.FOUR_HOURS_NS)
    ended=dispatch(first,never)
    assert ended["state"]=="EXPIRED_UNMET" and ended["remaining"]==["Re100"]
    assert not ended["scientific_pass"]
    with pytest.raises(ValueError):
        dispatch(first,never)
    rows.clear()
    assert dispatch(second,launch)["state"]=="OBSERVE_ORIGINAL"
    with pytest.raises(ValueError,match="already bound"):
        queue.claim_round(tmp_path/"copy",frozen,"different")


@pytest.mark.parametrize("fault",["valid","host","revision","snapshot","wrong_case","missing","conflict"])
def test_revision_only_timing(tmp_path,monkeypatch,fault):
    probes(monkeypatch)
    task,file=legacy(tmp_path,PATTERN[2],report_only=True)
    path,=tmp_path.glob(".paper2simu-science/*/report.json")
    report=wf.read(path)
    if fault=="valid":
        before=old.sha(file)
        result=old.audit(task,before)
        assert result["jobs"][0]["report_sha256"]==old.sha(path)
        assert result["jobs"][1]["classification"]=="LEGACY_EXPIRED"
        assert old.sha(file)==before
        return
    if fault=="host":
        report["native_events"]["job_key"][0]="another-host"
    if fault=="revision":
        report["native_events"]["job_key"][5]=PATTERN[2][2]
    if fault=="snapshot":
        put(path.parent/"submitted.json",{})
    if fault=="wrong_case":
        report["case"]="other"
    if fault=="missing":
        del report["native_events"]
    if fault=="conflict":
        with closing(sqlite3.connect(file)) as db,db:
            db.execute("insert into case_timings select * from case_timings")
    put(path,report)
    with pytest.raises((ValueError,KeyError)):
        old.audit(task)

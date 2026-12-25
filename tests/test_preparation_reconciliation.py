"""Synthetic interrupted revision. No PC9 database, worker or solver."""
import asyncio
import json
import time
from contextlib import closing
import sqlite3
import pytest
from server import clinic_reconcile as clinic, fyp_managed as queue, managed_workflow as m
from scripts import managed_queue
from test_workflow_progress import enrolled


def setup_case(tmp_path,monkeypatch):
    file,owner,rows=enrolled(tmp_path,monkeypatch)
    start=time.time_ns()-m.lc.FOUR_HOURS_NS-10**9
    path=tmp_path/".paper2simu-local"/"revision-x"
    path.mkdir(parents=True)
    base=dict(paper="paper",case_id="S020",operation_id="op",solver="comsol",
              workflow_owner=owner.key,first_submit_ns=start,deadline_ns=start+m.lc.FOUR_HOURS_NS,
              job_root_pid=20,job_created=25,submissions=1,state="CLOSED",exit_code=0,
              empty_observed_ns=start+8,finished_ns=start+10,active_at_close=0,
              input_sha256="parent",terminal_sha256="sealed")
    child={k:base[k] for k in ("paper","case_id","operation_id","solver","workflow_owner","first_submit_ns","deadline_ns")}
    child.update(state="PREPARING",submissions=0,revision_of="parent",started_ns=start+20,
                 input_sha256="child",supervisor_pid=10,supervisor_birth=15,
                 job_root_pid=30,job_created=35,folder=str(path))
    rows.extend([base,child])
    owner.cfg.update(fyp_sha256="frozen")
    owner.check=lambda *a:None
    monkeypatch.setattr(m,"audit",lambda *a:None)
    monkeypatch.setattr(m.progress.windows_job,"process_identity",lambda pid:None)
    return file,owner,rows,path


@pytest.mark.parametrize("condition",["missing","reused","live","reboot","release","terminal","expired_live"])
def test_interrupted(tmp_path,monkeypatch,condition):
    file,owner,rows,path=setup_case(tmp_path,monkeypatch)
    child=rows[-1]
    if condition in ("live","expired_live","reused"):
        monkeypatch.setattr(m.progress.windows_job,"process_identity",
            lambda pid:None if pid==20 else pid+(6 if condition=="reused" else 5))
    if condition=="live":
        for row in rows:
            row["first_submit_ns"]+=10**10
            row["deadline_ns"]+=10**10
        for k in ("finished_ns","empty_observed_ns"):
            rows[0][k]+=10**10
    if condition=="reboot":
        child["workflow_boot"]={"record":1}
        monkeypatch.setattr(m,"boot_marker",lambda:{"record":2})
    if condition in ("release","terminal"):
        (path/("release.json" if condition=="release" else "terminal-c2.json")).write_text("{}")
    before=json.dumps(rows)
    service=m.Service(file,owner.key)
    monkeypatch.setattr(service,"dispatch",lambda owner:pytest.fail("no dispatch"))
    try:
        expected="PREPARING" if condition=="live" else "HOLD_RECONCILE"
        for _ in range(2):
            result=service.call("op",owner.key,False)
            assert result["state"]==expected,result
            assert result["observation"]["submissions"]==1
        detail=result["observation"]["reconciliation"]
        assert not detail["retry_authorized"] and not detail["execution_performed"]
        if condition=="reused":
            assert detail["supervisor"]=="REUSED_OR_MISMATCH"
        if condition=="reboot":
            assert detail["reason"]=="BOOT_CHANGED"
        if condition in ("release","terminal"):
            assert detail["reason"]==clinic.inspect(child,path)["reason"]=="RELEASE_LEDGER_CONFLICT"
        if condition=="missing":
            assert detail["deadline_elapsed"] and "release.json" in detail["absent_or_unavailable"]
            assert "bound_guard_identity" in detail["absent_or_unavailable"]
        assert queue.observe(owner,rows)==("OBSERVE_ORIGINAL" if condition=="live" else expected)
        assert service.call("op",owner.key,True)["state"]=="QUEUED_ONLY"
        assert service.future.result()["state"]==expected
        assert json.dumps(rows)==before and not m.progress.path(owner).exists()
    finally:
        service.close()


@pytest.mark.parametrize("receipt",["missing","different","matched"])
def test_reserved_release_ambiguity(tmp_path,monkeypatch,receipt):
    file,owner,rows,path=setup_case(tmp_path,monkeypatch)
    child=rows[-1]
    child.update(state="SUBMITTED",submissions=1)
    if receipt!="missing":
        (path/"release.json").write_text(json.dumps(dict(operation_id="op" if receipt=="matched" else "other",
                                                        deadline_ns=child["deadline_ns"])))
    result=m.progress.status(owner)
    assert result["state"]=="HOLD_RECONCILE"
    assert result["reason"]==dict(missing="RESERVATION_WITHOUT_RELEASE_RECEIPT",
        different="RELEASE_RECEIPT_CONFLICT",matched="RELEASE_WITHOUT_VERIFIED_TERMINAL")[receipt]
    assert queue.observe(owner,rows)=="HOLD_RECONCILE"


def test_before_create_expiry(tmp_path,monkeypatch):
    file,owner,rows,path=setup_case(tmp_path,monkeypatch)
    child=rows[-1]
    for key in ("folder","job_root_pid","job_created"):
        del child[key]
    child["launch_phase"]="CREATE_INTENT"
    assert queue.observe(owner,rows)=="HOLD_RECONCILE"
    child["launch_phase"]="NOT_STARTED"
    assert queue.observe(owner,rows)=="PREPARATION_INTERRUPTED"
    register=tmp_path/"fyp.json"
    name=tmp_path.name
    register.write_text(json.dumps(dict(round_id="test",cases={name:{}, "next":{}})))
    pin=owner.cfg["fyp_sha256"]=m.sha(register)
    monkeypatch.setattr(queue,"register",lambda root:register)
    for method in ("validate","neighbors","claim_round","verify_owners"):
        monkeypatch.setattr(queue,method,lambda *a:None)
    with closing(sqlite3.connect(tmp_path/".fyp.sqlite3")) as db,db:
        db.execute("CREATE TABLE journal(pin,name,event)")
        db.execute("INSERT INTO journal VALUES(?,?,?)",(pin,name,json.dumps(dict(reserved=True,owner=owner.key))))
    result=queue.dispatch(owner,lambda _:pytest.fail("expired"))
    assert result["state"]=="EXPIRED_UNMET" and result["remaining"]==["next"]
    assert not result["scientific_pass"] and result["case"]["terminal_chain"]==["sealed"]
    assert child["state"]=="PREPARING" and "exit_code" not in child
    assert result["case"]["interrupted_revision_sha256"]==m.wf.digest(child)


def test_five_status_only(tmp_path,monkeypatch):
    names=["Re300","Re100","Re500","Re800","Re1000"]
    cfg=tmp_path/"fyp.json"
    cases={k:dict(operation_id=k) for k in names}
    cfg.write_text(json.dumps(dict(cases=cases)))
    profiles=[]
    for name in names:
        profile=tmp_path/(name+".json")
        profile.write_text(json.dumps(dict(root=str(tmp_path/name),operation_id=name,fyp_sha256=m.sha(cfg))))
        profiles.append((profile,m.sha(profile)))
    calls=[]
    async def invoke(path,pin,operation,*,status_only):
        assert status_only
        calls.append(operation)
        return dict(state="NO_MANAGED_REQUEST")
    monkeypatch.setattr(managed_queue,"invoke",invoke)
    out=asyncio.run(managed_queue.observe_queue(profiles[::-1]))
    assert calls==names and out["head"]==names[0] and not (tmp_path/".fyp.sqlite3").exists()
    with pytest.raises(ValueError):
        asyncio.run(managed_queue.observe_queue(profiles+[profiles[0]]))


def test_owner_audit_and_series(tmp_path):
    root=tmp_path/"round"
    root.mkdir()
    cases={k:dict(operation_id=k,case_id=k,reference=dict(metrics_sha256=k)) for k in ("a","b")}
    frozen=dict(cases=cases,round_id="one",paper="paper")
    pin=m.wf.digest(frozen)
    queue.claim_round(root,frozen,pin)
    registry=tmp_path/".fyp-owners.sqlite3"
    before=registry.read_bytes()
    queue.verify_owners(root,frozen,pin)
    with pytest.raises(ValueError,match="owner"):
        queue.verify_owners(root,frozen,"foreign")
    assert registry.read_bytes()==before
    done=dict(a=dict(complete=True,action="EXPIRED_UNMET",terminal_chain=["pin"],
                     rounds=[dict(asset="x",decision="KEEP",scores=dict(dp=0.1))]))
    assert queue.series_evidence(cases,done,"a")==[]
    previous,=queue.series_evidence(cases,done,"b")
    assert previous["case_id"]=="a" and previous["observations"][0]["scores"]==dict(dp=0.1)


def test_export_with_missing_guard_is_diagnostic_only(tmp_path,monkeypatch):
    _,_,rows,folder=setup_case(tmp_path,monkeypatch)
    file=tmp_path/"export.sqlite"
    with closing(sqlite3.connect(file)) as db,db:
        db.execute("CREATE TABLE cases(paper,id,op,data)")
        db.execute("CREATE TABLE case_revisions(paper,case_id,input_sha256,data)")
        db.execute("INSERT INTO cases VALUES('paper','s020','op',?)",(json.dumps(rows[0]),))
        db.execute("INSERT INTO case_revisions VALUES('paper','s020','child',?)",(json.dumps(rows[1]),))
    before=file.read_bytes()
    for _ in range(2):
        child=clinic.snapshot(file,"paper","s020","child",operation="op")
        report=clinic.inspect(child,folder)
        assert report["classification"]=="HOLD_RECONCILE" and report["deadline_elapsed"]
        assert report["deadline_ns"]==rows[0]["deadline_ns"] and not report["retry_authorized"]
    with pytest.raises(ValueError):
        clinic.snapshot(file,"paper","s020","child",operation="foreign")
    assert file.read_bytes()==before and not list(folder.iterdir())


def test_series_gap_requests_independent_review(tmp_path,monkeypatch):
    from types import SimpleNamespace
    from server import research_agent, next_review
    cfg=dict(trial_policy="response-v1",pivot_strategy="physics-discovery-v1",series_review=True)
    doc=dict(improvement=cfg,metrics={"Darcy":{"definition":"Darcy friction factor"}},revision=dict(authorized=True))
    out=dict(state="NO_BOUND_TRIAL",research_summary=dict(diagnosis="no source",next_check="tap IDs"))
    report=dict(submitted=True,deadline_ns=time.time_ns()+10**11,watch_end_tick=time.perf_counter_ns()+10**11,
                binding=dict(trial_policy_sha256=m.wf.digest(cfg)))
    calls=[]
    def consult(payload,until,**kwargs):
        calls.append(payload["role"])
        assert payload["diagnosis"]["prior_cases"]==[{"case_id":"Re300"}]
        return dict.fromkeys(kwargs["schema"]["required"],"fixture")
    monkeypatch.setattr(research_agent,"consult",consult)
    token=m.managed_job.binding.set(SimpleNamespace(series_evidence=[dict(case_id="Re300")]))
    try:
        for _ in range(2):
            next_review.attach(tmp_path,doc,report,out,True)
            packet=out.pop("next_review")
            assert packet["execution_authorized"] is False
            assert {"normalization","pressure_stations","regime","geometry","discretization"}<={c["axis"] for c in packet["checks"]}
        assert calls==["propose","review"]
    finally:
        m.managed_job.binding.reset(token)

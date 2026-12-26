"""Isolated native fixtures only. No commercial solver or real case releases."""
import time
from pathlib import Path
import pytest

from server import (campaign, fyp, implementation_controls as controls, managed_workflow,
                    next_review, numerical_verification as nv, science_workflow as wf,
                    workflow_progress)
from test_fyp_migration import legacy,old,put


def test_control_matches_observed_gap_and_cost():
    def proposal(axis,seconds):
        return dict(axis=axis,addresses="accuracy/output/space",review="independent fixture",
                    source="measured fixture cost",elapsed_s=seconds,veto=False,
                    hypothesis="grid bias",alternative="geometry bias",levels=[7],
                    prediction="decreasing spatial error",falsifier="oscillating series")
    plan=dict(veto=False,experiments=dict(curve=proposal("space",1),large=proposal("space",80),
                                          local=proposal("space",3)))
    doc=dict(numerical_verification=plan,controls=[
        dict(key=k,role="resolution",factor=f,upper=10,source="fixture")
        for k,f in (("curve","geometry"),("large","space"),("local","space"))])
    point=dict(curve=5,large=5,local=5)
    report=dict(status=nv.UNKNOWN,checks={"accuracy/output/space":dict(status=nv.UNKNOWN,axis="space")})
    out=dict(history=[dict(point=point,residuals={"output":"1"},verification=report)])
    def select():
        note=dict(unresolved=[],text_pages=["fixture"],knowledge={"numerics":dict(hits=[1],query="grid")})
        return controls.choose(doc,out,note,remaining_ns=10**10)
    assert select()==(dict(point,local=7),"RESOLUTION_CHECK")
    plan["experiments"]["local"]["cost"]=dict(source="same workstation, measured",
        comparability="same equations, matrix, DOFs, memory and iteration regime",
        build_s=1,iteration_s=.25,iterations=16,save_reopen_s=2,score_s=1,comparable_timeout_s=8)
    assert select()==(None,"INSUFFICIENT_TIME")
    cost=plan["experiments"]["local"].pop("cost")
    assert next_review.documented_cost(dict(cost=cost),3)==11*10**9+3
    cost["iterations"]=-1
    with pytest.raises(ValueError):
        next_review.documented_cost(dict(cost=cost),0)
    plan["experiments"]["local"]["prediction"]="Resolve observed discrepancy: RESOLUTION_CHECK"
    assert select()[0] is None
    plan["experiments"]["local"]["prediction"]="decreasing spatial error"
    plan["experiments"]["local"]["veto"]=True
    assert select()==(None,"INSUFFICIENT_TIME")
    plan["experiments"]["large"]["axis"]="quadrature"
    assert select()[0] is None
    plan["experiments"]["curve"].update(axis="geometry",fixed_contour="fixed radius")
    assert select()[0] is None


def test_changed_mesh_cannot_explain_quadrature():
    samples=[dict(asset=k,fixed="same",mesh=k,axes=dict(quadrature=v),
                  values=dict(p=v),comparable=True) for k,v in (("A",2),("B",3))]
    out={}
    with pytest.raises(ValueError):
        nv.accuracy(out,dict(method="sensitivity",unit="Pa",definition="p",window="steady",
                             axis="quadrature"),"p","Pa",samples)
    assert out["classification"]=="CONFOUNDED"


def test_discovery_challenges_numerical_controls_and_replays(tmp_path,monkeypatch):
    from server import research_agent
    now=time.time_ns()
    base=dict(deadline_ns=now+10**12,watch_end_tick=time.perf_counter_ns()+10**12)
    keys=["bulk","edge"]
    experiment=dict(axis="space",addresses="accuracy/stress/grid",source="mesh sequence",review="fixture",
        hypothesis="under-resolved notch",alternative="traction projection",prediction="stress increases",
        falsifier="stress decreases",veto=False,levels=[7])
    doc=dict(controls=[dict(key=k,role="resolution",factor="space",upper=9,source="mesh") for k in keys],
        metrics={"stress":{}},improvement={},numerical_verification=dict(veto=False,
        experiments={k:experiment for k in keys}))
    check=dict(status=nv.UNKNOWN,axis="space")
    trial=dict(point=dict.fromkeys(keys,4),residuals=dict(stress=1),asset="slab",finished_ns=now,
        verification=dict(status=nv.UNKNOWN,checks={"accuracy/stress/grid":check}))
    seen=[]
    def answer(ctx,*args,**kwargs):
        seen.append(ctx)
        if "key" not in ctx:
            return dict(diagnosis="check notch",next_check="read local traction",ranked=keys)
        return dict(reason="check stress concentration",supported=ctx["key"]=="edge")
    monkeypatch.setattr(research_agent,"consult",answer)
    def select(replay):
        out=dict(history=[trial])
        note=dict(text_pages=1,unresolved=[],knowledge=dict(numerics=dict(hits=[1],query="stress")),
                  paper_sha256="fixture",paper_matches=["traction"],paper_clues=[])
        point,_=controls.investigate(tmp_path,doc,out,note,base,"fixed",replay,10000,0)
        assert point==dict(bulk=4,edge=7)
        assert [r["supported"] for r in note["research"]["reviews"]]==[False,True]
        return note["calls"]
    assert select(False)==select(True)
    assert len(seen)==3 and seen[0]["passages"]==["traction"]
    assert seen[1]["key"]=="bulk" and seen[2]["key"]=="edge"


def test_progress_is_not_another_experiment(tmp_path):
    folder=tmp_path/"solver"
    folder.mkdir()
    path=folder/"progress.log"
    row=dict(input_sha256="x",job_root_pid=1,solver="comsol",state="SUBMITTED",
             first_submit_ns=time.time_ns(),watch_end_tick=time.perf_counter_ns()+10**10,
             deadline_ns=time.time_ns()+10**10,folder=str(tmp_path),ready=dict(folder=str(folder)))
    assert workflow_progress.live_progress(row)["state"]=="NO_NATIVE_PROGRESS"
    path.write_text("Solving")
    a,b=[workflow_progress.live_progress(row) for _ in range(2)]
    assert a["tail_sha256"]==b["tail_sha256"] and b["state"]=="LOG_OBSERVED"
    path.write_text("Failed to find a solution")
    hint=workflow_progress.live_progress(row)
    assert hint["state"]=="CHECK_NONCONVERGENCE" and not hint["retry_authorized"]
    path.write_text("Out of memory during factorization")
    assert workflow_progress.live_progress(row)["state"]=="CHECK_MEMORY"
    assert row["state"]=="SUBMITTED"
    row["ready"]["folder"]=str(tmp_path.parent)
    assert workflow_progress.live_progress(row)["state"]=="NO_NATIVE_PROGRESS"


def test_verified_deadline_preserves_prior_score_and_rejects_changed_guard(tmp_path,monkeypatch):
    doc=dict(case_id="slab",paper="benchmark",metrics=dict(bulk=dict(reference=100,unit="K",
             definition="mean",source="fixture")))
    task,_=legacy(tmp_path,(17,31,32,time.time_ns()-10**9),doc)
    rows=campaign.ledger_rows(task)
    base,child=rows
    pin=tmp_path/".paper2simu-science"/wf.digest(["benchmark","slab"])[:24]/"submitted.json"
    pin.parent.mkdir(parents=True)
    put(pin,dict(metrics=doc["metrics"],asset_sha256=base["input_sha256"]))
    base.update(science_snapshot_sha256=old.sha(pin),empty_observed_ns=base["finished_ns"])
    child.update(metrics=doc["metrics"],revision_submit_ns=child["started_ns"])
    for row in rows:
        terminal=Path(row["folder"])/"terminal-c2.json"
        row.pop("terminal_sha256")
        put(terminal,row)
        row["terminal_sha256"]=old.sha(terminal)
    monkeypatch.setattr(campaign,"ledger_rows",lambda _:rows)
    monkeypatch.setattr(old.windows_job,"process_identity",lambda pid:None)
    # Only the original successful worker is synthetic. Exercise the actual
    # timeout terminal, guard, clock, score, revision and identity checks.
    monkeypatch.setattr(managed_workflow,"audit",lambda row,root: old.terminal(
        row,root/".paper2simu-local",None,time.time_ns()))
    proof=next_review.expired_revision(task,rows,dict(trial_basis=dict(implementation=dict(key="curve")),
        proposal=dict(sha256=child["input_sha256"]),new_submissions=1))
    assert proof["research_summary"]["implementation"]==dict(key="curve")
    assert proof["research_summary"]["reopened"]==1 and proof["new_submissions"]==1
    assert proof["verification"]["status"]=="NOT_RUN"
    assert proof["research_summary"]["job_created"]==child["job_created"]
    event=fyp.decide(base,[child],dict(improvement=proof),time.time_ns())
    assert event["action"]=="EXPIRED_UNMET" and event["physical_pass"] is False
    first,last=event["rounds"]
    assert first["scores"]["bulk"]["status"]=="FAIL"
    assert last["decision"]=="INVALID" and not last["scores"]
    assert event["next_review"]["remaining_s"]==0
    assert not event["next_review"]["execution_authorized"]
    assert next_review.archive(task)["research"]["hypothesis_result"]=="UNTESTED"
    put(Path(child["folder"])/("guard-"+child["guard"]["token"]+".json"),{})
    with pytest.raises(ValueError,match="guard"):
        next_review.archive(task)


def test_literal_delta_requires_matching_recipe_and_digest(tmp_path):
    import hashlib
    def recipe(name,body):
        folder=tmp_path/name
        folder.mkdir()
        (folder/"NativeRecipe.java").write_bytes(body)
        return dict(folder=str(folder),solver="comsol",input_sha256=hashlib.sha256(body).hexdigest())
    a=recipe("first",b"n=/*p2s:curve*/6;")
    b=recipe("second",b"n=/*p2s:curve*/9.0;")
    assert next_review.marker_changes(a,b)=={"curve":[6,9]}
    assert next_review.marker_changes(a,recipe("other",b"n=/*p2s:curve*/9; refine();")) is None
    b["input_sha256"]=a["input_sha256"]
    assert next_review.marker_changes(a,b) is None


def test_guard_drained_before_absolute_deadline(monkeypatch):
    from types import SimpleNamespace
    sleeps=[]
    clock=SimpleNamespace(time_ns=lambda:1000000000,sleep=sleeps.append)
    monkeypatch.setattr(managed_workflow,"time",clock)
    proof=dict(reason="DEADLINE",terminated=True,deadline_ns=1100000000,margin_ns=200000000)
    child=dict(state="TIMEOUT",exit_code=124,active_at_close=0,deadline_ns=proof["deadline_ns"],
               guard=dict(state="DEADLINE",margin_ns=proof["margin_ns"],deadline_ns=proof["deadline_ns"],receipt=proof))
    managed_workflow.settle_deadline(child)
    managed_workflow.settle_deadline(dict(child,active_at_close=1))
    clock.time_ns=lambda:0
    managed_workflow.settle_deadline(child)
    clock.time_ns=lambda:child["deadline_ns"]
    managed_workflow.settle_deadline(child)
    assert sleeps==[.1] and child["deadline_ns"]==1100000000

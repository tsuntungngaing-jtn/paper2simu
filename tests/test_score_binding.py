"""Synthetic single-case score contracts. No solver or forged production records."""
import hashlib
import json
from pathlib import Path

import pytest

from server import case_flow, case_revision, campaign, science_review as review
from server import science_workflow as wf, score_binding, trial_policy


def fixture(root):
    def write(name, value):
        path = root/name
        path.write_text(json.dumps(value), encoding="utf8")
        return path

    def sha(path):
        return hashlib.sha256(path.read_bytes()).hexdigest()

    def spec(formula, ref, unit, **inputs):
        return dict(formula=formula, reference=ref, unit=unit, definition=formula,
                    source="synthetic", inputs={key:dict(report=name, unit=u, selection="test "+name)
                                                for key,(name,u) in inputs.items()})

    metrics = dict(
        Nu=dict(spec("nu_wall_bulk",10,"1",wall=("wall_avg","K"),fluid=("bulk","K")),
                scale_K=120,scale_source="fixture heat flux and hydraulic diameter"),
        Tf=spec("fluid_temperature",300,"K",fluid=("bulk","K")),
        f=dict(spec("darcy_pressure",.2,"1",inlet=("p1","Pa"),outlet=("p2","Pa")),
               scale_per_Pa=.00002,scale_source="fixture density and velocity"))
    ident = dict(paper="synthetic", case_id="a", operation_id="op")
    asset = write("case.cas.h5",["fixture"])
    paper = write("article.txt",{})
    scope = dict(ident,case_sha256=sha(asset),reports=["wall_avg","bulk","p1","p2"])
    plan = dict(scope,case=asset.name,solver="fluent",origin="NEW_FROM_PAPER",version="23.1")
    write("plan.json",plan)
    write("selection.json",dict(round_id="test",authorized=True,paper_sha256=sha(paper),cases=[ident]))
    binding = write("scores.json",dict(scope,metrics=metrics))
    evidence=dict(round_id="test",authorization_ref="synthetic",case_source="fixture",
                  metrics_source=binding.name,paper_sha256=sha(paper),built_sha256=sha(asset),
                  selection="selection.json")
    task = write("task.json",dict(ident,round_evidence=evidence,plan="plan.json",paper_file=paper.name,
                                 score_binding=dict(file=binding.name,sha256=sha(binding))))
    return task, binding, plan, metrics


def test_case_chain(tmp_path):
    task,binding,plan,metrics=fixture(tmp_path)
    original=task.read_bytes()
    result=case_flow.run("new",task,False)
    compiled=Path(result["effective_task"])
    assert compiled==campaign.compile_task(task)
    assert task.read_bytes()==original
    assert result["native_state"]=="NOT_STARTED" and not result["submissions"]
    doc=wf.read(compiled)
    assert doc["metrics"]==metrics and "revision" not in doc
    report,folder=wf.run(task,False)
    assert report["binding"]["metrics"]==metrics
    assert all(v["status"]=="NOT_RUN" for v in report["metrics"].values())
    pin=folder/"submitted.json"
    assert not pin.exists()
    pin.write_text(json.dumps(report["binding"]))
    key=("synthetic","a")
    assert case_revision.metrics_for(tmp_path,key,compiled,plan,[])==metrics
    doc["metrics"]["f"]["reference"]=1
    changed=tmp_path/"changed.json"
    changed.write_text(json.dumps(doc))
    with pytest.raises(ValueError,match="changed or invalid"):
        case_revision.metrics_for(tmp_path,key,changed,plan,[])
    with pytest.raises(ValueError,match="changed revision score scope"):
        case_revision.metrics_for(tmp_path,key,compiled,dict(plan,reports=["bulk"]),[])
    binding.write_text("{}")
    with pytest.raises(ValueError,match="changed score"):
        score_binding.compile_scores(task)
    assert wf.read(compiled)["metrics"]==metrics


@pytest.mark.parametrize("mode",["unit","missing","duplicate","case","scale","hash","conflict","late","unknown"])
def test_preflight(tmp_path,mode):
    task,binding,plan,metrics=fixture(tmp_path)
    doc=wf.read(task)
    side=wf.read(binding)
    nu=side["metrics"]["Nu"]
    if mode=="unit": nu["inputs"]["fluid"]["unit"]="C"
    if mode=="missing": nu["inputs"]["wall"]["report"]="absent"
    if mode=="duplicate": nu["inputs"]["wall"]["report"]="bulk"
    if mode=="case": side["operation_id"]="other"
    if mode=="scale": nu["scale_K"]=0
    if mode=="hash": side["case_sha256"]="0"*64
    if mode=="unknown": nu["formula"]="unregistered"
    if mode=="conflict": doc["metrics"]={"Nu":{}}
    if mode=="late":
        pin=tmp_path/".paper2simu-science"/"test"/"submitted.json"
        pin.parent.mkdir(parents=True)
        pin.write_text("{}")
    binding.write_text(json.dumps(side))
    doc["score_binding"]["sha256"]=hashlib.sha256(binding.read_bytes()).hexdigest()
    task.write_text(json.dumps(doc))
    with pytest.raises(ValueError):
        case_flow.run("new",task,False)
    assert not list(tmp_path.glob("scored-*"))


def test_raw_and_correction(tmp_path,monkeypatch):
    task,_,plan,metrics=fixture(tmp_path)
    doc=wf.read(score_binding.compile_scores(task))
    raw=dict(wall_avg=[312,0],bulk=[300,0],p1=[11000,0],p2=[1000,0])
    rb=dict(raw=[raw],pid=2,version="23.1.0",iteration_evidence="MEASURED_ZERO",additional_iterations=0,
            iterations_before=100,iterations_after=100)
    row=dict(plan,state="CLOSED",submissions=1,active_at_close=0,exit_code=0,readback=rb,
             job_root_pid=1,input_sha256=plan["case_sha256"])
    events=dict(termination="CONVERGED",save="OK")
    def score(r=row,e=events):
        return review.checked_scores(doc,r,e)[0]
    assert all(v["status"]=="PASS" for v in score().values())
    child=dict(row,input_sha256="a"*64,revision_of=plan["case_sha256"],score_context=doc["score_context"],
               evidence=dict(approved_input_sha256="a"*64,parent_job=[1,123]))
    assert score(child)==score()
    for bad in (dict(child,revision_of="b"*64),dict(child,input_sha256="c"*64),
                dict(child,case_id="another"),dict(child,readback=dict(rb,pid=1)),
                dict(child,readback=dict(rb,version="24.2")),dict(row,input_sha256="a"*64)):
        assert all(v["status"]=="NOT_RUN" for v in score(bad).values())
    for r,e in [(row,dict(events,termination="UNKNOWN")),(row,dict(events,termination="LIMIT_UNCONFIRMED")),
                (row,dict(events,save="CHECKPOINT_CHANGED")),(dict(row,readback=dict(rb,iterations_after=102)),events)]:
        assert all(v["status"]=="NOT_RUN" for v in score(r,e).values())
    for key in raw:
        missing=dict(raw)
        del missing[key]
        assert any(v["status"]=="MISSING" for v in score(dict(row,readback=dict(rb,raw=missing))).values())
    raw["p1"]=[12500,0]  # 0.23 vs 0.20, exactly 15 percent
    assert score()["f"]["status"]=="FAIL"
    raw["p1"]=[11000,0]
    raw["wall_avg"]=[300,0]
    assert score()["Nu"]["status"]=="MISSING"
    raw["wall_avg"]=[330,0]
    assert score()["Nu"]["status"]=="FAIL"
    report=dict(verdict="REVIEW",submitted=1)
    assert trial_policy.continuation(doc,report,True)=="NO_IMPROVEMENT_PLAN"
    doc.update(revision=dict(authorized=True),improvement=dict(trial_policy="response-v1"))
    assert trial_policy.continuation(doc,report,True)=="ENTER_CORRECTION"
    from server import improve_case
    def offline(path,execute):
        assert execute and wf.read(path)["metrics"]==metrics
        monkeypatch.setattr(improve_case.round_events,"describe",lambda r:dict(events,iteration_started=True))
        trial,reason=improve_case.assess(wf.read(path),dict(row,
                first_submit_ns=1,finished_ns=2,deadline_ns=3),{})
        assert reason is None and trial["scores"]==score()
        return dict(state="OFFLINE_REVIEW",new_submissions=0)
    monkeypatch.setattr(improve_case,"run",offline)
    authorized=tmp_path/"authorized.json"
    authorized.write_text(json.dumps(doc))
    assert wf.continue_authorized(authorized,report,True)["state"]=="OFFLINE_REVIEW"


def test_inline_unbound(tmp_path):
    task,_,plan,metrics=fixture(tmp_path)
    doc=wf.read(task)
    del doc["score_binding"]
    del metrics["Nu"]["formula"]
    doc["metrics"]=metrics
    task.write_text(json.dumps(doc))
    with pytest.raises(ValueError,match="unbound native metric Nu"):
        wf.run(task)


def test_compiled_tamper(tmp_path):
    task,_,_,_=fixture(tmp_path)
    compiled=score_binding.compile_scores(task)
    doc=wf.read(compiled)
    doc["metrics"]["Nu"]["scale_K"]=999
    compiled.write_text(json.dumps(doc))
    with pytest.raises(ValueError,match="changed compiled score scope"):
        case_flow.run("new",compiled)
    with pytest.raises(ValueError,match="existing candidate differs"):
        score_binding.compile_scores(task)


def test_authorized_dry_run_compiles_both(tmp_path):
    task,_,_,metrics=fixture(tmp_path)
    doc=wf.read(task)
    doc["autonomy"]=dict(authorized=True,trial_policy="response-v1")
    task.write_text(json.dumps(doc))
    preview=case_flow.run("new",task)
    assert preview["revision_authorized"] and preview["trial_policy"]=="response-v1"
    effective=Path(preview["effective_task"])
    assert effective==campaign.compile_task(task)
    assert wf.read(effective)["metrics"]==metrics
    assert not preview["submissions"]

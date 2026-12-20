"""Synthetic evidence only. No solver or online consultant."""
import json
import time
from pathlib import Path

import pytest
from server import next_review as nr, research_agent, campaign, science_workflow as wf
from server.trial_policy import VERSION,continuation


@pytest.mark.parametrize("location",["autonomy","top"])
def test_first_fork_and_direct_build(tmp_path,location,monkeypatch):
    task=tmp_path/"task.json"
    doc=dict(case_id="A",paper="test",plan="plan.json",paper_file="input.txt",
        model=dict(required=["wall"],built=dict(wall="log")),physics=dict(wall="heated"),
        metrics=dict(T=dict(reference=100,unit="K",definition="mean",source="table")),
        revision=dict(authorized=True))
    if location=="top":
        doc["trial_policy"]=VERSION
    else:
        doc["autonomy"]=dict(trial_policy=VERSION)
    task.write_text(json.dumps(doc))
    (tmp_path/"input.txt").write_text("synthetic")
    (tmp_path/"recipe.java").write_text("synthetic")
    (tmp_path/"plan.json").write_text(json.dumps(dict(case_id="A",paper="test",recipe="recipe.java")))
    report=dict(verdict="REVIEW",submitted=1)
    assert continuation(doc,report,True)=="NO_IMPROVEMENT_PLAN"
    def inspect(path,status=False):
        assert status
        return [dict(state="NOT_STARTED")]
    monkeypatch.setattr(wf.local_cases,"run",inspect)
    result,folder=wf.run(task,False,True)
    compiled=Path(result["effective_task"])
    assert campaign.compile_task(task)==compiled
    effective=wf.read(compiled)
    assert continuation(effective,report,True)=="ENTER_CORRECTION"
    assert wf.read(folder/"build.json")["trial_policy_sha256"]==wf.digest(effective["improvement"])
    assert wf.read(task)==doc
    (folder/"submitted.json").write_text("{}")
    assert campaign.compile_task(task)==task
    task.write_text(json.dumps(dict(doc,revision=dict(authorized=False))))
    assert campaign.compile_task(task)==task


def test_short_distinct_frozen_candidate():
    hour=3600*10**9
    pool={k:(i,dict(domain=v),{}) for i,(k,v) in enumerate(
        [("old","flow"),("mesh","numerics"),("tap","metric"),("long","geometry")])}
    cost=dict(source="same size run",elapsed_s=1200,prediction="correct sampling",falsifier="no shift")
    cfg=dict(trial_costs=dict(mesh=cost,tap=cost))
    history=[dict(method="numerics",decision="INVALID")]
    def choose(left):
        return nr.rank_prepared(cfg,pool,["old"],history,["numerics"],left,99*60*10**9,60*10**9)
    assert choose(49*60*10**9)[-1]=="tap"
    assert not choose(1260*10**9)
    cost["source"]=""
    assert not choose(hour)


def test_revert_review_and_expiry(tmp_path,monkeypatch):
    doc=dict(metrics={"dp":{"definition":"pressure drop"},"R":{"definition":"thermal resistance"}},
             improvement=dict(trial_policy=VERSION,research_agent=True),revision=dict(authorized=True))
    report=dict(submitted=1,deadline_ns=time.time_ns()+2940*10**9,watch_end_tick=time.perf_counter_ns()+2940*10**9,binding=dict(adjustable={},trial_policy_sha256=wf.digest(doc["improvement"])))
    best=dict(asset="best",decision="KEEP",scores={"dp":dict(status="FAIL",mode="relative",actual=395.66,reference=100)})
    last=dict(asset="last",method="numerics",decision="INVALID",events=dict(termination="LIMIT_UNCONFIRMED"))
    out=dict(state="INSUFFICIENT_TIME",best=best,history=[best,last],comparable_trial_s=5940)
    calls=[]
    def fake(payload,until,**kw):
        calls.append(payload["role"])
        assert until==report["deadline_ns"] and kw["watch_end_tick"]==report["watch_end_tick"]
        return dict.fromkeys(kw["schema"]["required"],"synthetic")
    monkeypatch.setattr(research_agent,"consult",fake)
    nr.attach(tmp_path,doc,report,out,True)
    packet=out.pop("next_review")
    assert packet["comparisons"]["dp"]["signed_relative_error"]==pytest.approx(2.9566)
    assert packet["retained"]=="best" and packet["prior_outcome"]=="UNCONFIRMED_CONVERGENCE"
    assert [c["axis"] for c in packet["checks"]]==["flow","sections","boundary","thermal"]
    assert packet["execution_authorized"] is False and packet["comparable_trial_s"]>packet["remaining_s"]
    nr.attach(tmp_path,doc,report,out,True)
    assert calls==["propose","review"]
    out.pop("next_review")
    nr.attach(tmp_path,doc,report,dict(out,state="EXPIRED"),True)
    report["watch_end_tick"]=1
    nr.attach(tmp_path,doc,report,out,True)
    assert out.pop("next_review")["remaining_s"]==0 and len(calls)==2
    report["deadline_ns"]=1
    nr.attach(tmp_path,doc,report,out,True)
    assert out["next_review"]["remaining_s"]==0 and len(calls)==2

"""Offline decision and receipt regression. No live model or vendor."""
from unittest.mock import patch
import time
import pytest
from server import ai_basin as ai, research_agent as agent


def answer(choice="USE_PROPOSAL",value=0):
    alt=choice=="ALTERNATIVE"
    return dict(controller_decision=choice,action="trial" if alt else "default",
                field="width" if alt else "",value=value,query="pressure drop",
                reason="PC9K2E test width at fixed taps, reject if discrepancy rises",
                hypothesis="width drives pressure",prediction="lower gap",
                falsifier="pressure gap increases",next_check="read saved taps")


def test_events():
    a=dict(decision="KEEP",residuals=dict(a=2,b=3))
    b=dict(decision="KEEP",residuals=dict(a=1,b=2))
    note=dict(planning_budget=dict(slots=6))
    assert ai.events([a],note,{"x":1},"probe")==["baseline"]
    assert not ai.events([a,b],note,{"x":1},"probe")
    b["residuals"]["b"]=4
    note["planning_budget"]["slots"]=2
    assert set(ai.events([a,b],note,{"x":1},"probe"))=={"metric_conflict","low_budget"}


@pytest.mark.parametrize("choice,value,expected",[
    ("ALTERNATIVE",2,"AGENT_TRIAL"),("ALTERNATIVE",7,"HOLD_AGENT_REVIEW"),
    ("ALTERNATIVE",1,"HOLD_AGENT_REVIEW"),("USE_PROPOSAL",0,"local_refine"),
    ("CHECK_MEASUREMENT",0,"REEXTRACT_REQUIRED"),("HOLD",0,"HOLD_AGENT_REVIEW"),
    ("EXPLORE",0,"AI_EXPLORE"),("REFINE",0,"AI_REFINE"),("REMODEL",0,"MODEL_REVIEW_REQUIRED")])
def test_disposition(tmp_path,choice,value,expected):
    t=dict(asset="a",point={"width":1},decision="KEEP",residuals={"dp":1},
           scores={"dp":dict(actual=12,reference=10,unit="Pa",definition="pressure drop",
                             source="Fig A",status="FAIL")},
           events=dict(termination="CONVERGED",reopen="VERIFIED"))
    doc=dict(improvement=dict(trial_policy=ai.VERSION))
    def call(replay):
        note=dict(asset="a",submission_ns=1,fields={"width":dict(action="ASSUMPTION",bounds=[0,3])},
             unresolved=[],domains=["flow"],failures=[],scores=t["scores"],paper_matches=[],knowledge={},
             ai_events=["baseline"],response_policy=dict(route="local_refine",options={"EXPLORE":{"width":3},"REFINE":{"width":1.1}}),planning_budget=dict(slots=4))
        return agent.respond(tmp_path,doc,tmp_path,{},note,dict(history=[t],best=t),{"width":1.5},
                             "local_refine","contract",time.time_ns()+10**10,replay)
    with patch.object(agent,"consult",return_value=answer(choice,value)) as consult:
        p,m=call(False)
        assert m==expected
        assert (p,m)==call(True)
        assert consult.call_count==1
        assert consult.call_args.args[0]["ai_review"]["budget"]["slots"]==4
        if expected=="AI_EXPLORE":
            assert p=={"width":3}
        elif expected=="AI_REFINE":
            assert p=={"width":1.1}
        elif expected not in ("local_refine","AGENT_TRIAL"):
            assert p is None


def test_guard():
    assert not ai.distinct("property_case",1.5,[],{}, {})
    assert not ai.distinct("x",1.01,[dict(point=dict(x=1))],dict(x=1.01),dict(resolution={"x":.1}))
    with pytest.raises(ValueError):
        ai.validate(dict(controller_decision="USE_PROPOSAL",answer={}))


def test_menu_respects_bounds():
    from server.basin_search import choose
    h=[dict(point=dict(x=x),residuals=dict(a=v)) for x,v in [(0,3),(.3,2),(.6,4)]]
    _,info=choose(h,h[1],{"x":(0,1)},h,dict(trial_policy=ai.VERSION),dict(slots=4))
    assert set(info["options"])=={"EXPLORE","REFINE"}
    for p in info["options"].values():
        assert 0<=p["x"]<=1 and p not in [t["point"] for t in h]

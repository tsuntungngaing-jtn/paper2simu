import json,pytest
from server import uncertainty_plan as u,science_workflow as wf
from unittest.mock import patch

def example():
    card=dict(id="A",locator="p1",summary="fixture",status="candidate",source_sha256="a"*64)
    issue=dict(variable={"value":1},knowledge={"hits":[card]})
    answer={k:"test" for k in u.FIELDS}
    answer.update(action="conditional",card_id="A")
    return issue,answer,{"hits":[card.copy()]}

def test_supported():
    assert u.decide(*example())=="CONDITIONAL_PROPOSAL"

@pytest.mark.parametrize("mode",["conflict","missing","wrong_id","wrong_source","empty","blocked","no_location"])
def test_reject(mode):
    i,a,f=example()
    if mode=="missing":i["variable"]=None
    elif mode=="wrong_id":a["card_id"]="B"
    elif mode=="wrong_source":f["hits"][0]["source_sha256"]="b"*64
    elif mode=="empty":f["hits"]=[]
    elif mode=="no_location":i["knowledge"]["hits"][0]["locator"]=""
    else:i[mode]=True
    assert u.decide(i,a,f)=="REVIEW"

def test_workflow_missing(tmp_path,monkeypatch):
    monkeypatch.setenv("P2S_R4","1")
    p=tmp_path/"task.json"
    p.write_text(json.dumps(dict(case_id="new",inputs={"x":{"unit":"m","options":[]}})))
    a=example()[1]
    a["action"]="review"
    with patch.object(u.agent,"consult",return_value=a) as call,patch.object(wf.local_cases,"run",side_effect=AssertionError):
        with pytest.raises(ValueError,match="R4 REVIEW"):wf.run(p,True,True)
        assert call.called
        count=call.call_count
        with pytest.raises(ValueError,match="R4 REVIEW"):wf.run(p,True,True)
        assert call.call_count==count

def test_failure(tmp_path,monkeypatch):
    monkeypatch.setenv("P2S_R4","1")
    p=tmp_path/"task.json"
    p.write_text('{"case_id":"missing"}')
    with patch.object(u.agent,"consult",side_effect=OSError("offline")),pytest.raises(OSError):wf.run(p,True,True)
    assert list(tmp_path.rglob("pending-*.json")) and not list(tmp_path.rglob("r4-*.json"))

def test_feedback(tmp_path):
    a={"point":{"x":1},"agent":{"answer":{"reason":"hypothesis"},"applied":False}}
    f=tmp_path/("decision-"+wf.digest(a)+".json")
    f.write_text(json.dumps(a))
    r=u.context(tmp_path,{},tmp_path,{"decision":"REVERT"},[],{"decisions":[str(f)]})
    assert r["prior_proposal"]["prediction"]=="hypothesis" and r["last_decision"]=="REVERT"
    f.write_text("{}")
    with pytest.raises(ValueError):u.context(tmp_path,{},tmp_path,{},[],{"decisions":[str(f)]})

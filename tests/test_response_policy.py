"""Synthetic evidence only. Never issue native work."""
import json
import pytest
from server import campaign, adaptive_repair, implementation_controls
from server import science_workflow as wf
from server.trial_policy import VERSION, continuation, route, control_plateau


def row(x,y,z=0):
    return dict(point=dict(x=x,z=z),residuals=dict(f=y),asset=str(x))


@pytest.mark.parametrize("values, expected", [
    ([4,3,2],"continue_improving"), ([2,4,3],"isolate_response"),
    ([2,2.1,2.2],"cover_gap"), ([2,2,2],"switch_axis")])
def test_adaptive(values,expected):
    h=[row(i/2,v) for i,v in enumerate(values)]
    p,d=route(h,min(h,key=lambda r:r["residuals"]["f"]),dict(x=[0,1],z=[0,1]),h,{})
    assert d["route"]==expected
    if p:
        assert p["z"]==1 and p not in [t["point"] for t in h]


def test_diagnostic_and_resolution():
    h=[row(0,2),row(.5,3),row(1,4)]
    assert route(h,h[0],{"x":[0,1]},h,dict(resolution={"x":.3}))[1]["route"]=="review_definition"
    h[-1]["residuals"]["f"]=float("nan")
    with pytest.raises(ValueError):
        route(h,h[0],{"x":[0,1]},h,{})


def test_flow_corrected_then_stalled():
    controls=[dict(key="x",role="resolution",upper=32)]
    h=[row(1,23.46),row(2,23.47),row(4,23.46)]
    note=dict(unresolved=[],text_pages=1)
    assert implementation_controls.choose(dict(controls=controls,improvement=dict(trial_policy=VERSION)),
        dict(history=h),note)==(None,"DIAGNOSE")
    assert "pressure" in note["response_policy"]["next_check"]
    h[0]["point"]["z"]=1
    assert not control_plateau(h,controls)


def test_actual_proposal():
    h=[row(0,2),row(.5,2),row(1,2)]
    fields={k:dict(domain="geometry",action="ASSUMPTION",bounds=[0,1]) for k in ("x","z")}
    note=dict(fields=fields,knowledge={"geometry":{"hits":[]}},domains=[],text_pages=1,locked={})
    _,p,m=adaptive_repair.propose(dict(improvement=dict(trial_policy=VERSION)),{},
        dict(history=h),note)
    assert m=="switch_axis" and p==dict(x=0,z=1)
    note["locked"]={"x":.25}
    assert adaptive_repair.propose({}, {},dict(history=h),note)[2]=="SOURCE_CORRECTION"


def test_entry_and_snapshot(tmp_path,monkeypatch):
    doc=dict(case_id="A",paper="heat",plan="plan.json",paper_file="paper.txt",
        model=dict(required=["wall"],built=dict(wall="build log")),physics=dict(wall="flux"),
        inputs={"x":{"options":[dict(kind="reported",value=2,source="p3")]}},
        metrics=dict(T=dict(reference=100,unit="K",definition="wall average steady",source="table")),
        autonomy=dict(trial_policy=VERSION),improvement=dict(max_revisions=2))
    p=tmp_path/"task.json"
    p.write_text(json.dumps(doc))
    assert campaign.compile_task(p)==p
    doc["autonomy"]["authorized"]=True
    p.write_text(json.dumps(doc))
    (tmp_path/"paper.txt").write_text("Table 1. Temperature wall average.")
    (tmp_path/"model.java").write_text("synthetic")
    (tmp_path/"plan.json").write_text(json.dumps(dict(case_id="A",paper="heat",recipe="model.java")))
    compiled=campaign.compile_task(p)
    d=wf.read(compiled)
    assert d["revision"]["authorized"] and d["improvement"]["max_revisions"]==2
    assert d["improvement"]["trial_policy"]==VERSION
    assert campaign.compile_task(p)==compiled
    calls=[]
    def run(path,status=False):
        if not status:
            pin,=tmp_path.rglob("submitted.json")
            frozen=wf.read(pin)
            assert frozen["metrics"]==doc["metrics"]
            assert frozen["trial_policy_sha256"]==wf.digest(d["improvement"])
            calls.append(1)
        return [dict(state="NOT_STARTED")]
    monkeypatch.setattr(wf.local_cases,"run",run)
    result,_=wf.run(compiled,True,True)
    assert calls==[1],result["next"]
    assert not result["submitted"]
    for verdict,n,expected in [("POSTHOC",1,"POSTHOC"),("REVIEW",0,"NO_SUBMISSION"),
                               ("REVIEW",1,"ENTER_CORRECTION")]:
        assert continuation(d,dict(verdict=verdict,submitted=n),True)==expected
    assert wf.continue_authorized(compiled,dict(verdict="POSTHOC",submitted=1),True) is None

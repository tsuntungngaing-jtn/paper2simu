from server.measured_response import estimate, pair
from server.seed_research import source_response


def test_safe_estimate():
    before=dict(field="x",x=0,before=dict(Nu=4,drag=0))
    def fit(nu,drag,sign=-1):
        return estimate(before,1,dict(Nu=nu,drag=drag),"Nu",sign,(0,4))
    assert fit(2,.2)[0]==2
    assert fit(2,.6) is None  # passing drag would fail
    assert fit(3.999,.2) is None
    assert fit(2,.2,1) is None
    assert fit(3,.2)[0]==2  # bounded to one observed step


def test_unverified_and_confounders():
    old=dict(asset="a",point=dict(x=0,z=1),decision="KEEP",events=dict(reopen="VERIFIED"),
             residuals=dict(Nu=4))
    new=dict(old,asset="b",point=dict(x=1,z=1),axis="x",residuals=dict(Nu=2),
             trial_plan=dict(response_test={}),test_result=dict(result="SUPPORTED_AT_POINT"))
    assert pair([old,new],new)["assets"]==["a","b"]
    for delta in (dict(events=dict(reopen="UNKNOWN")),dict(point=dict(x=1,z=0)),
                  dict(decision="REVERT"),dict(test_result=dict(result="REFUTED_AT_POINT"))):
        assert pair([old,dict(new,**delta)],new) is None


def test_rejected_fit_switches_hypothesis():
    payload=dict(anchor=dict(x=1,z=1),residuals=dict(Nu=2,drag=.6),blocked="",
        eligible={k:dict(action="ASSUMPTION",basis="data",unit="mm",bounds=[0,4],
                         evidence="input:"+k) for k in ("x","z")},
        paper=[dict(page=1,excerpt=f"Fig. 1 Nu decreases with {k}.") for k in ("x","z")],
        measured_pair=dict(field="x",x=0,before=dict(Nu=4,drag=0),assets=["a","b"]))
    trials=source_response(payload,dict(target_figure="Fig. 1"))["trials"]
    assert [t["field"] for t in trials]==["z"]

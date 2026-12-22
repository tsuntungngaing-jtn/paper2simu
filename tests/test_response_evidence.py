"""Independent analysis tests. No native sessions or submission path."""
from server.response_evidence import compare, scoped_conditions, evaluate, prediction, design


def test_scoped_conversion_and_conflict():
    pages=["Inlet temperature is 400 K.",
           "Inlet temperature is set to 310 K. Uniform heat flux of 3 W/cm²."]
    assert not scoped_conditions(pages,"")
    assert not scoped_conditions(pages,"Page 1-2")
    c=scoped_conditions(pages,"Page 2 heat transfer")
    assert c["inlet_k"][0]["value"]==310
    assert c["heater"][0]["value"]==30000
    c=scoped_conditions(pages,"Page 2", [dict(page=2,excerpt="inlet temperature = 350 K")])
    assert len(c["inlet_k"])==2
    assert not any(t.get("condition")=="inlet_k" for t in
                   design(c,{"inlet_k":310},["tin"]))


def test_mismatch_localization():
    conditions=scoped_conditions(["Inlet temperature is 310 K. Uniform heat flux of 3 W/cm²."],"Page 1")
    native=dict(inlet_k=310,heater=30000,mesh=dict(areas_mm2=dict(heater=100)))
    raw=dict(tin=310,heatarea=.0001,qheater=3,pin=21,pout=1)
    metrics=dict(drop=dict(formula="delta_p",unit="Pa"))
    def check(data=raw,reopened=True):
        return compare(conditions,metrics,native,list(raw),data,{"drop":{"actual":20}},reopened)
    assert check()["issues"]==[]
    assert not check(reopened=False)["recalculated"]
    assert "heater area: native / saved" in check(dict(raw,heatarea=.0002,qheater=6))["issues"]
    assert "heater: native / saved" in check(dict(raw,qheater=5))["issues"]
    assert "drop: saved / recorded" in check(dict(raw,pin=22))["issues"]
    assert "inlet_k: native / saved" in check(dict(raw,tin=308))["issues"]
    assert check([raw,dict(tin=310)])["issues"]
    native["inlet_k"]=305
    assert "inlet_k: paper / native" in check()["issues"]


def test_counterevidence_does_not_overwrite_decision():
    test=prediction(dict(temp=3,pressure=.9))
    assert evaluate(test,None)["result"]=="UNTESTED"
    assert evaluate(test,dict(temp=2,pressure=1))["lost"]==["pressure"]
    assert evaluate(test,dict(temp=2,pressure=1))["result"]=="REFUTED_AT_POINT"
    assert evaluate(test,dict(temp=2,pressure=.8))["result"]=="SUPPORTED_AT_POINT"

from unittest.mock import MagicMock

import pytest

from server.fluent_round import iteration_count
from server.science_review import checked_scores


def test_global_observation(tmp_path,monkeypatch):
    monkeypatch.chdir(tmp_path)
    session=MagicMock()
    session.rp_vars.side_effect=RuntimeError
    session.scheme_eval.string_eval.return_value="((101 (unsteady? . #f)))"
    session.monitors.get_monitor_set_data.return_value=(range(1,102),dict(energy=[],continuity=[]))
    assert iteration_count(session) is None
    (tmp_path/"saved.json").touch()
    assert iteration_count(session)==101
    session.scheme_eval.string_eval.return_value="unknown"
    assert iteration_count(session) is None


def test_grouped_volume():
    from server.cad_route import choose
    import math
    a=dict(argument=2,primitive="fluid_cylinder",end_z=3)
    spec=dict(cad_backend="solidworks",extent_mm=[4,5,3],inlet_count=5,inlet_face="z+",
              bindings=dict(lo=dict(a,count=3),hi=dict(a,count=2)))
    prog=dict(spec=spec,parameters=dict(lo=.2,hi=.3))
    v=choose(prog,dict(inlet_area_m2=2e-7))
    assert v["analytic_mm2"]==pytest.approx(math.pi*(3*.1**2+2*.15**2))
    assert v["diameter_mm"]==.2
    spec["inlet_count"]=6
    with pytest.raises(ValueError):
        choose(prog,dict(inlet_area_m2=2e-7))


def test_paper_measures():
    raw=dict(tbase=330,tin=290,bulk=310,tmin=325,tmax=335,qheater=20,pin=4300,
             pout=300,heatarea=2e-5,pairarea=2e-4,fluidvolume=5e-8)
    data={k:[v,0] for k,v in raw.items()}
    row=dict(solver="fluent",state="CLOSED",exit_code=0,active_at_close=0,submissions=1,
             readback=dict(raw=[data],iteration_evidence="MEASURED_ZERO",additional_iterations=0,
                           iterations_before=122,iterations_after=122))
    metrics={k:dict(formula=k,unit=u,source="fixture",definition=k,reference=v)
             for k,u,v in (("reff","K/W",2),("delta_t","K",10),("delta_p","Pa",4000),
                           ("j_over_f","1",1/6))}
    metrics["j_over_f"].update(water=dict(rho=1000,cp=4000,mu=.001,k=.5),length_m=.005,velocity_m_s=2)
    def score(end="CONVERGED"):
        return checked_scores(dict(metrics=metrics),row,dict(iteration_source="session-v1",
                              save="OK",termination=end))[0]
    assert all(v["status"]=="PASS" for v in score().values())
    data["pairarea"]=[0,0]
    assert score()["j_over_f"]["status"]=="MISSING"
    data["tmax"]=[335,1]
    assert score()["delta_t"]["status"]=="MISSING"
    row["returned"]={"iteration_limit":122}
    assert all(v["status"]=="NOT_RUN" for v in score("LIMIT_UNCONFIRMED").values())

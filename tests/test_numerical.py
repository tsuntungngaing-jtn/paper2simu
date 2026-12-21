"""Numerical decision tests. No native processes."""
from copy import deepcopy
import pytest

from server import numerical as num, transient
from test_transient import plan


def configured():
    p=plan()
    c=p["transient"]
    c["correction"]=dict(min_s=.125,tfail=2,basis="synthetic")
    transient.contract(p)
    return c


def point(**extra):
    return dict(dict(prior_s=0,reopened_s=2,remaining_s=100,eta_s=10),**extra)


def test_falsifier_and_cost():
    a=num.Controller(configured())
    obs=dict(steps=11,tfail=2)
    assert a.decide(None,point())["decision"]=="HOLD"
    assert a.decide(obs,point(remaining_s=15))["decision"]=="INSUFFICIENT_FORECAST_MARGIN"
    assert a.decide(obs,point())["next_s"]==.25
    assert a.decide(dict(obs,steps=25),point())["decision"]=="REVERT_NUMERICAL"
    assert a.decide(obs,point())["next_s"]==.5
    b=num.Controller(configured())
    b.decide(obs,point())
    assert b.decide(dict(obs,tfail=0),point())["decision"]=="KEEP_NUMERICAL"


def test_native_table(tmp_path):
    log=tmp_path/"progress.log"
    log.write_bytes(b"Step Time Stepsize Res Jac Sol Order Tfail NLfail\n"
                    b" 0 0 - out 1 1 1 0\n 20 10 .5 out 39 28 39 1 0 0\n")
    a=num.Controller(configured())
    assert a.observe(log)==dict(steps=20,tfail=0,observed_max_s=.5)
    assert a.observe(log) is None


def test_transfer():
    p=plan()
    c=p["transient"]
    c.update(strict=True,mode="auto",order=2,initial_s=.0001,internal_s=None,deviation="test automatic")
    packet=num.export(p,dict(source="local_reopened",settings=num.settings(c),receipt="a"*64,
                             mph="b"*64,achieved_s=15))
    q=deepcopy(p)
    for k in ("mode","initial_s","strict","order","internal_s"):
        del q["transient"][k]
    draft=num.reuse(q,packet,packet["sha256"])
    assert num.imported(draft)["achieved_s"]==15
    assert "order" not in q["transient"]
    for k,v in (("version","6.3"),("paper","other")):
        with pytest.raises(ValueError):
            num.reuse(dict(q,**{k:v}),packet,packet["sha256"])
    for k,v in (("order",3),("physics",["two_phase"]),("context","other")):
        with pytest.raises(ValueError):
            num.reuse(dict(q,transient=dict(q["transient"],**{k:v})),packet,packet["sha256"])
    packet["body"]["settings"]["order"]=1
    with pytest.raises(ValueError):
        num.reuse(q,packet,packet["sha256"])


@pytest.mark.parametrize("change",[dict(order=6),dict(initial_s=-1),dict(restart_consistent="off"),
                        dict(correction=dict(min_s=.1,tfail=0,basis="bad")),dict(mode="auto")])
def test_invalid(change):
    p=plan()
    p["transient"].update(change)
    with pytest.raises(ValueError):
        transient.contract(p)

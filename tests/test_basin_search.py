import json
import pytest
from server.basin_search import choose,capacity


def trial(x,y,m=1):
    return dict(point=dict(x=x,property_case=m,fixed=3),residuals=dict(a=y,b=.2))


def test_budget():
    assert capacity([10,10,10],100,5,2)["slots"]==2
    assert capacity([10,10,70],100,5,None)["slots"]==1
    assert capacity([10],17,5,None)["slots"]==0
    with pytest.raises(ValueError):
        capacity([],1,0,None)


@pytest.mark.parametrize("slots",[0,1,3,12])
def test_pool(slots):
    h=[trial(.2,2),trial(.4,3),trial(.6,4),trial(.8,2.2)]
    args=(h,h[0],dict(x=(0,1),property_case=(1,4)),h,{},dict(slots=slots))
    p,d=choose(*args)
    assert (p,d)==choose(*args)
    json.dumps(d,allow_nan=False)
    if slots==0:
        assert p is None
    else:
        assert p["fixed"]==3 and p["property_case"] in (1,2,3,4)
        assert 0<=p["x"]<=1 and p not in [t["point"] for t in h]
        assert d["route"]==("local_refine" if slots==1 else "global_restart")


def test_flat_and_duplicate():
    h=[trial(i/4,2.) for i in range(4)]
    assert choose(h,h[0],dict(x=(0,1)),h,{},dict(slots=9))[0] is None
    h=h[:1]
    assert choose(h,h[0],dict(x=(0,1)),h,{},dict(slots=9),
                  catalogue=[trial(.00001,2)["point"]])[0] is None


def test_precision_floor_and_local_response():
    h=[trial(.4,2),trial(.45,2.7),trial(.48,2.4)]
    p=trial(.40005,2)["point"]
    args=(h,h[0],dict(x=(0,1)),h)
    assert choose(*args,{},dict(slots=3),catalogue=[p])[0]==p
    assert choose(*args,dict(resolution={"x":.001}),dict(slots=3),catalogue=[p])[0] is None


def test_nonfinite_and_incomplete():
    h=[trial(.5,2),trial(.3,float("nan"))]
    with pytest.raises(ValueError):
        choose(h,h[0],dict(x=(0,1)),h,{},dict(slots=2))
    h[-1]["residuals"].pop("a")
    with pytest.raises(ValueError):
        choose(h,h[0],dict(x=(0,1)),h,{},dict(slots=2))


def test_saddle_directions():
    h=[dict(point=dict(x=.5,y=.5),residuals=dict(a=2.))]
    p,d=choose(h,h[0],dict(x=(0,1),y=(0,1)),h,{},dict(slots=12))
    assert p["x"]!=.5 and p["y"]!=.5 and d["route"]=="global_cover"

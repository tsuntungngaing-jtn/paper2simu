from server.pareto_study import choose,investigate
from server.material_study import CASES,WATER
from server.program_author import model
import json
import pytest


def row(x,m,i):
    return dict(asset=str(i),point=dict(x=x,property_case=m),residuals=dict(a=1+x,b=2-x))


def test_factorial_and_ehvi():
    rows=[row(0,1,0)]
    for i in range(4):
        p,m,d=choose(rows,rows[0],dict(x=[0,1],property_case=[1,4]),rows)
        assert p not in [t["point"] for t in rows]
        assert m=="MC_EHVI" and len(d["sources"])>=4
        json.dumps(d,allow_nan=False)
        rows.append(row(p["x"],p["property_case"],i+1))
    assert {r["point"]["property_case"] for r in rows[:4]}==set(CASES)
    assert len(WATER)==19 and WATER[3]["mu"]>WATER[4]["mu"]


def test_peak():
    rows=[row(x,1,i) for i,x in enumerate([0,.5,1])]
    rows[1]["residuals"]["a"]=4
    assert investigate(rows,["x"],["a"])[0]["kind"]=="peak"
    rows[1]["point"]["property_case"]=3
    assert not investigate(rows,["x"],["a"])


def test_gp_stall():
    h=[row(i/8,1,i) for i in range(6)]
    for t in h:t["residuals"]["a"]=5
    p,m,d=choose(h,h[0],{"x":[0,1]},h)
    assert d["plateau"] and d["stage"]=="expand"

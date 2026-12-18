from unittest.mock import patch
from pathlib import Path
import time
from server.study_design import plan,archive
from server.evidence_review import reconsider
from server import local_cases as local,science_workflow as wf
from test_adaptive_repair import java, configure, invoke


def row(x,i=0):
    return dict(asset=str(i),point={str(j):v for j,v in enumerate(x)},submission_ns=(i+1)*10**9,
                residuals={"p":2+x[0],"t":3-x[-1]})


def pick(h,cap=40):
    return plan({"improvement":{"max_revisions":cap}},h,h[0],{k:[0,1] for k in h[0]["point"]},h)


def test_doe():
    h=[row([0,0]),row([1,0],1),row([0,1],2)]
    assert pick(h)[0]=={"0":1,"1":1}
    h.append(row([1,1],3))
    assert pick(h)[2]["interaction"]=={"p":0,"t":0}
    assert archive(h)==["2"]


def test_gp():
    h=[row([v],i) for i,v in enumerate([0,.5,1,.25,.125])]
    assert pick(h)[1]=="gp_explore" and pick(h)==pick(h)
    assert pick(h[:4])[1]=="gp_ei"


def test_morris_sequential():
    h=[row([0]*4)]
    for i in range(12):
        p,m,d=pick(h)
        if "mu_star" in d:
            assert abs(d["mu_star"][0][0]-1)<1e-6
            return
        assert m=="morris_screen"
        h.append(row(list(p.values()),i+1))
    assert False


def test_review(tmp_path):
    record=dict(mode="CODEX",answer={"action":"trial","value":.5})
    follow=dict(hits=[dict(summary="physical",locator="p. 1",relation="direct")])
    args=(tmp_path,record,follow,dict(method="gp_ei"),time.time_ns()+60*10**9)
    def consult(d,*_,**kw):
        assert d["excerpts"]["E1"]["summary"]=="physical"
        return dict(choice="trial",citation="E1",reason="r",prediction="p",limitation="l",field="r",value=.7)
    original=reconsider(*args,False,consult)
    assert original[1]["value"]==.7 and reconsider(*args,True,None)==original
    follow["hits"][0]["relation"]="conflict"
    assert reconsider(*args,False,consult)[1]["action"]=="default"
    follow["hits"].clear()
    assert reconsider(*args,False,None)[1]["action"]=="default"


def test_workflow(java):
    t=java
    configure(t,"Fig. 8\nHeat transfer in the duct")
    t.doc["improvement"]["parameter_learning"]="study-v2"
    t.baseline()
    with patch.object(local,"command",return_value=t.cmd) as launch:
        r=invoke(t)
        assert r["new_submissions"]>0
        assert wf.read(Path(r["decisions"][0]))["design"]["worst"]
        assert invoke(t)["new_submissions"]==0 and launch.call_count==r["new_submissions"]

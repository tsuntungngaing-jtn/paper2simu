from pathlib import Path
import pytest,json,time
from server import c3_research as c, campaign as batch
wf,u=c.wf,c.r4

@pytest.fixture
def trial(tmp_path,monkeypatch):
    monkeypatch.setenv("P2S_R4","1")
    p=tmp_path/"task.json"
    p.write_text('{"case_id":"A","paper":"p","paper_file":"paper.txt","inputs":{"width":{"unit":"mm","domain":"geometry","labels":["Width"],"question":"width","options":[]}}}')
    (tmp_path/"paper.txt").write_text("Width = 2 mm")
    data=wf.read(p)
    data.update(inventory={"pages":{"p1":{"evidence":"p1"}}},model={"required":["A"],"built":{"A":True}},
        metrics={"dp":dict(unit="Pa",reference=3,definition="static",source="p1")})
    p.write_text(json.dumps(data))
    seen=[]
    def fake(payload,end,**kw):
        seen.append(payload)
        if "issue" in payload:
            return dict(dict.fromkeys(u.FIELDS,"width"),action="review",card_id="")
        return dict(dict.fromkeys(c.FIELDS,"width"),verdict="HOLD" if "mode" in payload else "MATCH",quote="Width = 2 mm")
    monkeypatch.setattr(u.agent,"consult",fake)
    return p,seen

def test_complete(trial):
    p,seen=trial
    b=p.read_bytes()
    x=c.prepare(p)
    assert x["state"]=="REVIEW_READY" and p.read_bytes()==b
    assert wf.read(Path(x["task"]))["inputs"]["width"]["label_review"]["verified"]
    n=len(seen)
    assert c.prepare(p)==x and len(seen)==n==4
    with pytest.raises(ValueError,match="missing review-"):wf.run(p,True,True)

@pytest.mark.parametrize("mode",["veto","wrong","conflict","tamper","old","offline","duplicate"])
def test_stop(trial,monkeypatch,mode):
    p,seen=trial
    f=u.agent.consult
    def fake(data,*a,**kw):
        r=f(data,*a,**kw)
        if "proposal" in data:
            if mode=="veto":r.update(verdict="HOLD")
            if mode=="wrong":r.update(quote="Width = 3 mm")
            if mode=="offline":raise OSError("offline")
        return r
    monkeypatch.setattr(u.agent,"consult",fake)
    if mode=="old":
        d=p.parent/".paper2simu-local"
        d.mkdir()
        (d/"cases.sqlite3").touch()
        with pytest.raises(ValueError,match="RECONCILE"):c.prepare(p)
        assert not seen
        return
    if mode=="tamper":
        c.prepare(p)
        next(p.parent.rglob("c3-research-*.json")).write_text("{}")
        with pytest.raises(ValueError,match="changed"):c.prepare(p)
        return
    if mode=="offline":
        with pytest.raises(OSError):c.prepare(p)
        assert list(p.parent.rglob("c3-error*"))
        return
    if mode in ("conflict","duplicate"):
        (p.parent/"paper.txt").write_text("Width = 2 mm\nWidth = "+("3" if mode=="conflict" else "2")+" mm")
    assert c.prepare(p)["state"]=="RESEARCH_REQUIRED"
    assert not list(p.parent.glob("research-*"))

def test_batch(trial,monkeypatch):
    p,seen=trial
    monkeypatch.setattr(batch,"entries",lambda *_:[p])
    def one(*args):
        if not seen:
            seen.append(1)
            raise c.Pending("R4 REVIEW")
        return dict(verdict="PASS",native_state="CLOSED"),p.parent,None,p
    monkeypatch.setattr(batch,"one",one)
    assert batch.run(p,{},True,True)==2
    assert not wf.read(p.parent/"campaign-results.json")["results"]
    assert batch.run(p,{},True,True)==0

@pytest.mark.parametrize("mode",["expired","post","skip"])
def test_post(trial,mode):
    p,seen=trial
    (p.parent/"improvement.json").write_text('{"history":[{"decision":"KEEP"}]}')
    follow=dict(deadline_ns=0 if mode=="expired" else time.time_ns()+10**10)
    c.supplement(p,p.parent,dict(submitted=mode!="skip"),follow,True)
    assert bool(seen)==(mode=="post")
    assert ("retrospective_pending" in follow)==(mode=="expired")

def test_partial(trial):
    p,_=trial
    d=wf.read(p)
    del d["metrics"]
    p.write_text(json.dumps(d))
    x=c.prepare(p)
    assert x["unresolved"]==["measurement"] and x["task"]!=str(p)
    assert not x["native_authority"]

@pytest.mark.parametrize("domain,card,expected",[("flow","A","REVIEW_READY"),("geometry","PC9K2E","RESEARCH_REQUIRED")])
def test_range(trial,monkeypatch,domain,card,expected):
    p,_=trial
    d=wf.read(p)
    s=d["inputs"]["width"]
    s.pop("labels")
    s.update(domain=domain,question="prior",assumed_range=dict(lower=1,initial=2,upper=3,unit="mm",source="p1",basis="fixture"))
    p.write_text(json.dumps(d))
    (p.parent/"paper.txt").write_text("fixture")
    def refs(root,doc,q,domain):
        return dict(hits=[dict(id=card,locator="p1",summary="s",source_sha256="a"*64,status="candidate")] if q=="width" else [])
    monkeypatch.setattr(u,"refs",refs)
    fake=u.agent.consult
    def consult(data,*args,**kw):
        r=fake(data,*args,**kw)
        if data.get("issue",{}).get("knowledge",{}).get("hits"):r.update(action="conditional",card_id=card)
        return r
    monkeypatch.setattr(u.agent,"consult",consult)
    x=c.prepare(p)
    assert x["state"]==expected
    assert wf.read(Path(x["task"]))["inputs"]["width"]["assumed_range"]==s["assumed_range"]

def test_scales():
    d={k:dict(unit=u,selected=dict(value=v,kind="reported")) for k,u,v in [
        ("width","m",2),("height","m",2),("total_mass_flow","kg/s",2),("domain_fraction","1",0.5),
        ("heat_rate","W",100),("specific_heat","J/(kg K)",10)]}
    a,b,r=c.scales(d)
    assert (a["scaled_kg_s"],b["Dh_m"],r["delta_K"])==(1,2,5)
    d["width"]["unit"]="mm"
    d["total_mass_flow"]["selected"]["kind"]="assumed"
    assert not c.scales(d)

def test_no_online_duplicate(trial):
    p,seen=trial
    (p.parent/"improvement.json").write_text('{"history":[{"analysis":{"source_review":{"mode":"CODEX","answer":{"reason":"ok"}}}}]}')
    c.supplement(p,p.parent,dict(submitted=1),dict(deadline_ns=time.time_ns()+10**10),True)
    assert not seen

def test_entry(trial):
    p,_=trial
    assert wf.main(["--research-only",str(p)])==0
    blank=wf.read(next(p.parent.rglob("draft-r4-*")))
    assert not blank["reviewer"] and blank["checks"][0]["status"]=="REVIEW"
    assert len(blank["resolutions"])==1

def test_no_source(trial):
    p,_=trial
    d=wf.read(p)
    del d["paper_file"]
    d["inputs"]={}
    p.write_text(json.dumps(d))
    assert "paper_file" in c.prepare(p)["unresolved"]

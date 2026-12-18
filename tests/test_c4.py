import json,time,threading
from pathlib import Path
from unittest.mock import patch
import pytest
from server import c4_loop as loop,local_cases as lc,channel_revision as builder
from test_c2 import fixture,sign,Ed25519PrivateKey
from test_case_revision import synthetic_stop
wf,a,r=loop.wf,loop.a,loop.r

def reply(data,*args,**kw):
    if "allow_search" in data:
        return dict(action="default",controller_decision="USE_PROPOSAL",field="",value=0,query="heat transfer",reason="fixture, predicted bulk decrease if thickness reduced")
    if "focus" in data:
        i=data["focus"].get("issue") or data["focus"]["request"]["issue"]
        return dict(dict.fromkeys(loop.NAMES,"fixture"),decision="ACCEPT",page="1",
            quote="Width = 0.001 m" if i["field"]=="width_m" else "synthetic base range",
            source_type="geometry",target_type="geometry",unit="m")
    if "issue" in data:
        return dict(dict.fromkeys(r.FIELDS,"fixture"),action="conditional" if data["issue"].get("variable") else "review",card_id="X")
    return dict(dict.fromkeys(loop.c.FIELDS,"fixture"),verdict="MATCH",quote="Width = 0.001 m")

@pytest.fixture
def probe(tmp_path,monkeypatch):
    monkeypatch.setattr(r.agent,"consult",reply)
    monkeypatch.setattr(loop,"reviewer_identity",lambda:("review","writer"))
    p=tmp_path/"task.json"
    (tmp_path/"paper.txt").write_text("Width = 0.001 m. synthetic base range")
    model=wf.read(Path(__file__).resolve().parents[1]/"examples/channel.json")
    model["width_m"]={"$input":"width_m"}
    (tmp_path/"template.json").write_text(json.dumps(model))
    p.write_text(json.dumps(dict(case_id="A",paper="paper",paper_file="paper.txt",
        template="template.json",template_type="channel",model=dict(required=["fluid"],built=dict(fluid=True)),
        metrics=dict(bulk=dict(reference=100,definition="mean",unit="K",source="p1")),
        inventory=dict(pages=dict(p1=dict(evidence="body"))),
        inputs=dict(width_m=dict(unit="m",domain="geometry",labels=["Width"],question="width",options=[])))))
    return p

def test_ready(probe):
    x=loop.preview(probe)
    assert x["state"]=="MODEL_COMPILED" and wf.read(Path(x["model"]))["width_m"]==.001
    req=Path(x["request"])
    dest=loop.review(req)
    assert wf.read(dest)["resolutions"][0]["current_field"]=="baseline"
    with pytest.raises(ValueError,match="preserved"):loop.review(req)

@pytest.mark.parametrize("problem",["sid","paper","template","veto","quote","unit","domain","type","page","request"])
def test_reject(probe,monkeypatch,problem):
    req=Path(loop.preview(probe)["request"])
    def bad(*args,**kw):
        response=reply(*args,**kw)
        response.update(dict(veto=dict(decision="HOLD"),quote=dict(quote="absent"),unit=dict(unit="mm"),
            domain=dict(source_type="CFD",target_type="CFD"),type=dict(source_type="CFD"),page=dict(page="2")).get(problem,{}))
        return response
    monkeypatch.setattr(r.agent,"consult",bad)
    if problem=="sid":monkeypatch.setattr(loop,"reviewer_identity",lambda:(_ for _ in ()).throw(ValueError("sid")))
    if problem=="request":req.write_text("{}")
    if problem=="paper":(probe.parent/"paper.txt").write_text("other")
    if problem=="template":(probe.parent/"template.json").write_text("{}")
    with pytest.raises(ValueError):loop.review(req)
    assert not list(req.parent.glob("review-*.json"))

@pytest.mark.parametrize("reason",["expired","tick","invalid","off"])
def test_no_retry(tmp_path,monkeypatch,reason):
    monkeypatch.setenv("P2S_C4_WAIT_SECONDS","0" if reason=="off" else "5")
    seen=[]
    def call():
        seen.append(1)
        raise ValueError("HOLD_APPROVAL signature" if reason=="invalid" else "HOLD_APPROVAL pending request-"+"a"*64+".json")
    with pytest.raises(ValueError):loop.wait_for(call,tmp_path,0 if reason=="expired" else None,0 if reason=="tick" else None)
    assert len(seen)==1

@pytest.mark.parametrize("fresh,version",[(False,"24.2"),(True,"24.2"),(True,"23.1"),(True,"23.1.0")])
def test_autonomous(monkeypatch,fresh,version):
    exercise(monkeypatch,fresh,version,None)

@pytest.mark.parametrize("decision",["CHECK_MEASUREMENT","HOLD","ALTERNATIVE","missing"])
def test_no_fit(monkeypatch,decision):
    exercise(monkeypatch,True,"24.2",decision)

def exercise(monkeypatch,fresh,version,decision):
    obj=fixture.ChannelRebuild()
    obj.setUp()
    stop=threading.Event()
    errors=[]
    stages=[]
    t=obj.t
    root=obj.root
    folder=root/".paper2simu-science"/wf.digest(["paper","a"])[:24]
    key=Ed25519PrivateKey.generate()
    def service():
        try:
            loop.receive(root,5)
            while not stop.wait(.01):
                for req in folder.glob("request-*.json"):
                    dst=req.with_name(req.name.replace("request-","approval-"))
                    if not dst.exists():
                        body=wf.read(req)
                        stages.append(body["stage"])
                        tmp=dst.with_suffix(".tmp")
                        tmp.write_bytes(a.encode(sign(body,key)))
                        tmp.rename(dst)
        except Exception as exc:errors.append(exc)
    thread=threading.Thread(target=service)
    try:
        monkeypatch.setenv("P2S_R4","1")
        monkeypatch.setenv("P2S_C4_WAIT_SECONDS","5")
        monkeypatch.setattr(loop,"reviewer_identity",lambda:("review","writer"))
        monkeypatch.setattr(a,"trust",lambda:(key.public_key().public_bytes_raw(),"review","writer"))
        def routed(data,*args,**kwargs):
            ans=reply(data,*args,**kwargs)
            if decision and "allow_search" in data:
                if decision=="missing":ans.pop("controller_decision")
                else:ans.update(controller_decision=decision)
            return ans
        monkeypatch.setattr(r.agent,"consult",routed)
        monkeypatch.setattr(r,"refs",lambda *args:dict(hits=[dict(id="X",locator="p1",source_sha256="a"*64,status="candidate",summary="fixture")]))
        if fresh:
            t.f.write(dict(t.f.plan,case_id="A",case="generated/prepared.cas.h5",version=version))
            if version.startswith("23"):
                t.proof["route"]=version
                t.cmd=[s.replace('with patch.dict(sys.modules,mods),','with patch.dict(sys.modules,mods),patch.object(w.fr,"command",lambda mode: [sys.executable,"-I","-B","-c",sys.argv[3],sys.argv[1],mode,sys.argv[3]]),').replace('session.get_fluent_version.return_value="24.2"',
                    'api.__version__="0.37.0"\nsession.get_fluent_version.return_value="'+version+'"').replace("'no_gui'","'hidden_gui'") for s in t.cmd]
            template=wf.read(root/"template.json")
            template["width_m"]={"$input":"width_m"}
            (root/"template.json").write_text(json.dumps(template))
            t.doc["inputs"]["width_m"]=dict(domain="geometry",question="width",unit="m",labels=["Width"],options=[])
            obj.fake=[s.replace("b'fixture'+Path('channel.msh')","(b'baseline' if cfg['model']['base_m']==0.00025 else b'fixture')+Path('channel.msh')") for s in obj.fake]
        else:
            with patch.object(t,"baseline"):obj.start()
        (root/"paper.txt").write_text("Width = 0.001 m. synthetic base range")
        t.doc.update(paper_file="paper.txt",inventory=dict(pages=dict(p1=dict(evidence="body"))))
        t.doc["inputs"]["base_m"].update(domain="geometry",question="base")
        if not fresh:t.doc["improvement"]["research_agent"]=True
        t.write()
        thread.start()
        with patch.object(lc,"command",return_value=t.cmd) as solve,patch.object(builder,"command",return_value=obj.fake) as build:
            from server import campaign
            original=wf.continue_authorized
            def simulated_stop(task,report,execute):
                base,=lc.run(t.f.path,status=True)
                synthetic_stop(root,base,t.proof)
                return original(task,report,execute)
            with patch.object(wf,"continue_authorized",simulated_stop):
                report,_,result,effective=campaign.one(t.task,True,True)
            assert report["native_state"]=="CLOSED" and report["verdict"]=="REVIEW",report["next"]
            assert (effective!=t.task)==fresh
            base,=lc.run(t.f.path,status=True)
            if decision:
                assert result["state"]==("REEXTRACT_REQUIRED" if decision=="CHECK_MEASUREMENT" else "HOLD_AGENT_REVIEW"),result
                assert stages==["BUILD","SOLVE"] and result["new_submissions"]==0 and solve.call_count==1 and build.call_count==1
                if decision=="CHECK_MEASUREMENT":
                    res=wf.read(Path(result["decisions"][-1]))["read_only_recheck"]
                    assert res["scores"]["bulk"]["actual"]==150
                print("NO_FIT",decision,result["state"],result["new_submissions"])
                return
            assert result["state"]=="CONDITIONAL_PASS",result
            link,=wf.read(next(folder.glob("c4-rounds-*.json")))
            assert link["prediction"] and link["delta"]=={"bulk":"-50"} and link["decision"]=="KEEP",link
            assert result["deadline_ns"]==base["deadline_ns"]
            assert stages==["BUILD","SOLVE","REVISION"] and (build.call_count,solve.call_count)==(1+int(fresh),2)
            print("SYNTHETIC",stages,result["state"],result["new_submissions"],result["best"]["point"])
    finally:
        stop.set()
        if thread.ident:thread.join()
        obj.doCleanups()
        assert not errors,errors

def test_veto_receipt(probe,monkeypatch):
    x=loop.preview(probe)
    def veto(*args,**kw):return dict(reply(*args,**kw),decision="HOLD")
    monkeypatch.setattr(r.agent,"consult",veto)
    with pytest.raises(ValueError,match="veto"):loop.receive(probe.parent,1)
    assert list(probe.parent.rglob("c4-hold-review-*.json"))
    assert not list(probe.parent.rglob("review-*.json"))

def test_old(probe):
    folder=probe.parent/".paper2simu-local"
    folder.mkdir()
    (folder/"cases.sqlite3").touch()
    with pytest.raises(ValueError,match="ledger"):loop.receive(probe.parent,1)

def test_round_integrity(tmp_path):
    data=dict(point={"x":3},agent=dict(mode="CODEX",applied=False,answer={"reason":"test"}))
    p=tmp_path/("decision-"+wf.digest(data)+".json")
    p.write_text(json.dumps(data))
    assert loop.rounds(tmp_path,[{},{"point":{"x":4}}],[p])[0]["state"]=="POINT_MISMATCH"
    assert loop.rounds(tmp_path,[{}],[p])[0]["state"]=="NO_OBSERVATION"
    p.write_text("{}")
    with pytest.raises(ValueError,match="changed decision"):loop.rounds(tmp_path,[],[p])

@pytest.mark.parametrize("literal,expected",[("Width = 0.001 m. synthetic base range","DIAGNOSTIC_SUPPORTED"),("synthetic base range","DIAGNOSTIC_HOLD")])
def test_context(probe,monkeypatch,literal,expected):
    req=Path(loop.preview(probe)["request"])
    def context(*args,**kw):
        result=reply(*args,**kw)
        result["quote"]=literal
        return result
    monkeypatch.setattr(r.agent,"consult",context)
    assert loop.diagnose(req)["state"]==expected
    assert not list(req.parent.glob("review-*.json"))

def test_review_schema():
    props=loop.SCHEMA["properties"]
    assert props["source_type"]["enum"]==props["target_type"]["enum"]
    assert "CFD" in props["target_type"]["enum"] and "synthetic CFD" not in props["source_type"]["enum"]
    assert props["decision"]["enum"]==["ACCEPT","HOLD"]

def test_deadline_before_cleanup(monkeypatch):
    def locked(*args,**kwargs):
        try:raise TimeoutError("research deadline")
        finally:raise PermissionError(13,"sharing violation","answer.json")
    monkeypatch.setattr(r.agent,"_consult",locked)
    with pytest.raises(TimeoutError,match="research deadline.*cleanup failed.*answer.json"):
        r.agent.consult({},1)

def test_permission_not_deadline(monkeypatch):
    def denied(*args,**kwargs):raise PermissionError("denied")
    monkeypatch.setattr(r.agent,"_consult",denied)
    with pytest.raises(PermissionError,match="denied"):r.agent.consult({},1)

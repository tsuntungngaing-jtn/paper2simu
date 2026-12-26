"""Real case_flow, ledger and Windows Jobs. Simulated researchers and solver binaries."""
import io
import json
import os
from contextlib import redirect_stdout
from unittest.mock import patch

import pytest
import test_channel_revision as cht
import test_improve_case as baseline
import test_local_cases as fx
from test_case_revision import synthetic_stop
from server import (case_flow,channel_revision,discovery,improve_case,java_study_stop,
                    local_cases,physical_models as models,research_agent,science_workflow as wf,study_stop)

BATCH="Fluid grade uncertain. Batch B at operating temperature: cp 3600 J/(kg K), k 0.48 W/(m K)."
WALL="Heated face exposed to air at 300 K. Estimated convection coefficient 10 W/(m2 K)."
JAVA='model.component("main").physics("ht").feature("hot").set("q0_input", "10000[W/m^2]");'
FLUX="main.ht.hot.q0_input"
PROFILE=[dict(field="water.cp",unit="J/(kg K)",value=3600),dict(field="water.k",unit="W/(m K)",value=.48)]
EXPOSED=[dict(field=FLUX,unit="W/m^2",value=10000)]
TERMS=[dict(name="h",value=10),dict(name="ambient",value=300)]


def hypothesis(material):
    return dict(kind="profile" if material else "convection",
                changes=PROFILE if material else EXPOSED,parameters=[] if material else TERMS,
                quote=BATCH if material else WALL,uncertainty="batch" if material else "loss",
                basis="same temperature and concentration" if material else "same exposed face",
                mechanism="heat capacity and transport" if material else "surface convection",
                hypothesis="alternate mixture" if material else "missing heat loss",
                prediction="increase at constant mass rate" if material else "lower net heat input",
                falsifier="no change of mixed rise" if material else "surface heat loss remains zero",
                target="bulk",direction="increase" if material else "decrease",
                expected_value=92.89 if material else 115.04)


@pytest.mark.skipif(os.name!="nt",reason="real Windows Jobs")
@pytest.mark.parametrize("scenario",["profile","seeded","unbound","convection","veto","redirect","viscosity","visual"])
def test_discover(scenario):
    seeded=scenario in ("seeded","unbound")
    material=scenario=="profile" or seeded
    redirect=scenario=="redirect"
    variable=scenario=="viscosity"
    viscosity='model.component("c").material("fluid").propertyGroup("def").set("dynamicviscosity", "0.001[Pa*s]");'
    calibration="Viscosity activation temperature 1200 K, viscosity referenced at 300 K. Pipe test at 330 K."
    fixture=cht.ChannelRebuild() if material else baseline.Loop()
    fixture.setUp()
    try:
        t=fixture.t if material else fixture
        root=t.f.root
        (root/"paper.txt").write_text(calibration if variable else BATCH if material else WALL+" Alternative net flux 9500 W/m2.",encoding="utf8")
        t.doc.update(paper_file="paper.txt",target_figure="Figure A",solver="fluent" if material else "comsol",
                     inputs={},improvement=dict(trial_policy="response-v1",pivot_strategy=models.VERSION),
                     metrics=dict(bulk=dict(reference=100 if material else 105,unit="K",definition="mean",source="fixture")))
        if material:
            (root/"template.json").write_text(json.dumps(fixture.model))
            fake=[s.replace("b'fixture'+Path('channel.msh').read_bytes()",
                    "b'fixture'+json.dumps(cfg['model']).encode()") for s in fixture.fake]
            m="json.loads(Path('current.cas.h5').read_bytes()[7:])"
            response=f"80*4180/{m}['water']['cp'] if {m}['water']['k']==.48 else 80"
            cmd=[s.replace("import sys,os","import sys,os,json").replace("100 if Path",
                 "("+response+") if Path").replace("else 150","else 80") for s in t.cmd]
            with patch.object(t,"baseline"):
                fixture.start()
            t.doc["metrics"]["bulk"].update(formula="fluid_temperature",
                inputs=dict(fluid=dict(report="bulk",unit="K",selection="synthetic mixed rise")))
            asset=root/"prepared.cas.h5"
        else:
            fake=[]
            asset=t.recipe
            if variable:
                t.doc["metrics"]=dict(dp=dict(reference=105,unit="Pa",definition="pressure loss",source="fixture"))
                t.doc["physics"]=dict(flow="fixed mass flow, laminar",wall="no slip")
            asset.write_text(viscosity if variable else JAVA)
            script=fx.COMSOL.replace("with patch(", """source=Path("NativeRecipe.java").read_text()
h=10 if '(10[W/(m^2*K)])*(T-300[K])' in source else 0
rise=str(131 if "9500[W/m^2]" in source else 130/(1+.013*h))
sys.argv[2]=sys.argv[2].replace("mean_temperature_K,300,300","bulk,"+rise+","+rise)
with patch(""")
            if variable:
                script=script.replace("bulk,", "dp,").replace("rise=str(131", "import math\nrise=str(130*math.exp(1200*(1/330-1/300))) if 'exp(1200[K]*(1/T-1/(300[K])))' in source else str(131")
            cmd=[*t.cmd[:4],script,str(fx.ROOT),fx.JAVA]
        plan,=local_cases.selected(t.f.path)
        plan.update(origin="NEW_FROM_PAPER",case_sha256=local_cases.fr._hash(asset))
        if seeded:
            corrections=[]
            for name in ("wall","width"):
                seed=root/name/"prepared.cas.h5"
                seed.parent.mkdir()
                model=dict(fixture.model,cells=[12 if name=="wall" else 14,*fixture.model["cells"][1:]])
                seed.write_bytes(b"fixture"+json.dumps(model).encode())
                (seed.parent/"input.json").write_text(json.dumps(dict(fixture.cfg,model=model)))
                status=dict(wf.read(root/"status.json"),derived=cht.channel.compile_case(model))
                (seed.parent/"status.json").write_text(json.dumps(status))
                hashes={p.name:local_cases.fr._hash(p) for p in seed.parent.iterdir()}
                (seed.parent/"manifest.json").write_text(json.dumps(dict(exit_code=0,active_at_close=0,sha256=hashes)))
                corrections.append(dict(case=seed.relative_to(root).as_posix(),sha256=local_cases.fr._hash(seed),
                    parent_sha256=plan["case_sha256"],origin="NEW_FROM_PAPER",domain="numerics",source=name))
            t.doc["improvement"].update(corrections=corrections,max_revisions="until_deadline")
            if scenario=="unbound":
                t.doc.pop("template_type")
                t.doc.pop("template")
            cmd=[s.replace("else 80)","else (82 if "+m+"['cells'][0]==12 else 80))") for s in cmd]
        t.f.write(plan)
        if scenario=="visual":
            pdf=pytest.importorskip("pymupdf")
            with pdf.open() as article:
                article.new_page(width=900,height=400).insert_text((24,50),WALL)
                article.new_page().draw_rect((40,60,300,150))
                article.new_page().insert_text((24,50),"Fig. 1. Heated surface geometry.")
                article.save(root/"paper.pdf")
            t.doc.update(paper_file="paper.pdf")
            t.doc["improvement"]["visual_review"]=True
        paper=local_cases.fr._hash(root/t.doc["paper_file"])
        (root/"selection.json").write_text(wf.encode(dict(round_id="synthetic",
            authorized=True,paper_sha256=paper,cases=[plan])))
        t.doc.update(ordinary_recovery=True,round_evidence=dict(round_id="synthetic",
            authorization_ref="fixture",case_source="fixture",metrics_source="fixture",
            selection="selection.json",paper_sha256=paper,built_sha256=plan["case_sha256"]))
        t.task.write_text(wf.encode(t.doc),encoding="utf8")
        (root/"fyp.json").write_text(wf.encode(dict(paper="paper",cases={
            t.task.name:dict(case_id="a",reference=dict(case_id="a",source="paper.txt",
                metrics_sha256=wf.digest(t.doc["metrics"])))})))
        def drill(*args,**kwargs):
            base,=local_cases.run(t.f.path,status=True)
            synthetic_stop(root,base,t.proof)
        def decide(ctx,end,**opts):
            if scenario=="visual":
                assert [p["page"] for p in ctx["visual_review"]["pages"]]==[2,3]
                assert len(opts["images"])==3
            assert ctx["declared"]=={} and ctx["readback"]
            assert ctx["anchor"]=={} and ctx["inventory"]
            if opts["schema"]==discovery.REVIEW:
                return dict(scope_matches=scenario!="veto",consistent=True,unfrozen=True,no_double_count=True,
                            reason="wrong surface" if scenario=="veto" else "source and model agree")
            proposal=hypothesis(material)
            if variable:
                proposal=dict(proposal,kind="arrhenius",target="dp",mechanism="viscous stress",
                    hypothesis="reference viscosity overpredicts hot pressure loss",quote=calibration,
                    prediction="lower loss at 330 K",falsifier="no drop in verified pressure loss",
                    uncertainty="temperature dependence",basis="viscometry",expected_value=90.37,
                    changes=[dict(field="c.fluid.def.dynamicviscosity",value=.001,unit="Pa*s")],
                    parameters=[dict(name="beta",value=1200),dict(name="reference",value=300)])
            if redirect:
                if len(ctx["history"])==1:
                    proposal=dict(proposal,kind="boundary",parameters=[],mechanism="supply",
                                  quote="Alternative net flux 9500 W/m2.",expected_value=123.5,
                                  changes=[dict(EXPOSED[0],value=9500)])
                else:
                    assert ctx["history"][-1]["decision"]=="REVERT"
                    assert ctx["tests"][-1]["verdict"]["prediction_error"]==7.5
                    assert ctx["parent_state"]=={}
            return dict(diagnosis="missing mechanism",next_check="check balance",trials=[proposal])
        with (patch.object(research_agent,"consult",side_effect=decide) as agent,
              patch.object(channel_revision,"command",return_value=fake) as build,
              patch.object(local_cases,"command",return_value=cmd) as solve,
              patch.object(study_stop if material else java_study_stop,"ensure",side_effect=drill)):
            with redirect_stdout(io.StringIO()) as output:
                code=case_flow.main(["new",str(t.task),"--execute"])
            data=json.loads(output.getvalue())
            if scenario=="unbound":
                assert code==3 and "no supported physical builder" in str(data),data
                assert solve.call_count==3 and not agent.called and not build.called
                return
            if scenario=="veto":
                assert code==3 and "wrong surface" in data["case"]["missing"],data
                assert solve.call_count==1 and not build.called
                return
            assert code==0,output.getvalue()[:1600]
            if scenario=="visual":
                report,_=wf.run(t.task)
                assert report["visual_review"]["phase"]=="REOPENED"
            assert data["case"]["action"]=="CONDITIONAL_PASS"
            replay=improve_case.run(t.task,True)
            assert replay["state"]=="CONDITIONAL_PASS",replay
            assert replay["new_submissions"]==0 and agent.call_count==2+2*redirect and solve.call_count==2+redirect+2*seeded
            assert local_cases.fr._hash(asset)==plan["case_sha256"]
            h=replay["history"]
            if seeded:
                assert h[-1]["trial_plan"]["mesh_cells"][0]==12
                assert h[-1]["decision"]=="KEEP"
            assert len(h)==2+redirect+2*seeded and all(x["events"]["reopen"]=="VERIFIED" for x in h)
            assert h[-1]["trial_plan"]["level"]==("L3" if material else "L4")
            if redirect:
                assert [x["decision"] for x in h]==["KEEP","REVERT","KEEP"]
                assert h[-1]["trial_plan"]["prior_asset"]==h[0]["asset"]
            rows=improve_case.history(root,local_cases.selected(t.f.path)[0])
            assert all(rows[0]["deadline_ns"]==item["deadline_ns"]==replay["deadline_ns"] for item in rows[1])
            print("DISCOVERY "+json.dumps(dict(scenario=scenario,replay=replay["new_submissions"],
                outcomes=[x["scores"]["dp" if variable else "bulk"]["actual"] for x in h],trial=h[-1]["trial_plan"])))
    finally:
        fixture.doCleanups()


def test_closure_library(tmp_path):
    recipe=tmp_path/"material.java"
    source='model.component("c").material("fluid").propertyGroup("def").set("dynamicviscosity", "0.001[Pa*s]");'
    recipe.write_bytes((source+"\r\n"+JAVA).encode())
    doc=dict(inputs={},improvement={},physics={})
    plan=dict(solver="comsol",recipe=recipe.name)
    base=dict(input_sha256=local_cases.fr._hash(recipe))
    def inspect():
        return models.inventory(tmp_path,doc,dict(binding=dict(adjustable={})),plan,base,{})
    slots=inspect()
    key="c.fluid.def.dynamicviscosity"
    assert set(slots)=={key,FLUX}
    t=dict(kind="arrhenius",changes=[dict(field=key,unit="Pa*s",value=.001)],
           parameters=[dict(name="beta",value=1200),dict(name="reference",value=300)])
    change=models.validate_change(t,slots,{})[key]
    assert models.law(change["kind"],"0.001[Pa*s]",change["terms"])=="(0.001[Pa*s])*exp(1200[K]*(1/T-1/(300[K])))"
    t=dict(kind="radiation",changes=EXPOSED,parameters=[dict(name="emissivity",value=.8),TERMS[1]])
    change=models.validate_change(t,slots,{})[FLUX]
    assert "sigma_const" in models.law("radiation","10000[W/m^2]",change["terms"])
    t["parameters"][0]["value"]=1.2
    with pytest.raises(ValueError):
        models.validate_change(t,slots,{})
    doc["inputs"][key]=dict(value=.001)
    doc["improvement"]["fixed_fields"]=[FLUX]
    assert not inspect()
    recipe.write_bytes(b"changed")
    with pytest.raises(ValueError):
        inspect()


@pytest.mark.parametrize("bad",["mixed","partial","unit","unknown","no_quote","wrong_value",
                               "nonfinite","duplicate","overwrite","split","wrong_sign","unmatched"])
def test_reject(bad):
    slots={k:dict(group=k.split(".")[0],unit=models.FLUENT[k],value=v,domain="material")
           for k,v in [("water.cp",4180),("water.k",.6),("silicon.k",148)]}
    ctx=dict(inventory=slots,history=[],parent_state={},paper=[dict(page=2,excerpt=BATCH)],
             residuals=dict(bulk=-1.33),retained_scores=dict(bulk=dict(actual=80)))
    t=hypothesis(True)
    a,b=[dict(x) for x in PROFILE]
    t["changes"]=[a,b]
    if bad=="mixed": b["field"]="silicon.k"
    if bad=="partial": t["changes"]=[a]
    if bad=="unit": a["unit"]="kJ/(kg K)"
    if bad=="unknown": a["field"]="re"
    if bad=="no_quote": t["quote"]="invented"
    if bad=="wrong_value": a["value"]=3900
    if bad=="nonfinite": a["value"]=float("nan")
    if bad=="duplicate": t["changes"]=[a,a]
    if bad=="overwrite": ctx["parent_state"]={"water.k":dict(kind="law")}
    if bad=="split":
        ctx["history"]=[dict(prior_test=hypothesis(True),decision="KEEP")]
        t.update(kind="scalar",changes=[a])
    if bad=="wrong_sign": t["direction"]="decrease"
    if bad=="unmatched": t["target"]="diagnostic"
    with pytest.raises(ValueError):
        discovery.validate(t,ctx)

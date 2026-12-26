"""Offline researcher transcript replay with real Windows Jobs and synthetic Fluent."""
import hashlib
import io
import json
import os
from contextlib import redirect_stdout
from unittest.mock import patch

import pytest
import test_channel_revision as cht
from server import (case_flow,channel_revision,improve_case,local_cases,
                    research_agent,science_workflow as wf,study_stop)
from test_case_revision import synthetic_stop

PAPER="样片表面由膜片供热，电源读数未扣除背面散热；循环液是掺有添加剂的水，配方未披露。比较出口混合温升。"
# Condensed offline replay of researcher decisions, never a live CLI call.
LOAD=dict(expected_value=100,field="bottom_w_m2",value=6666.67,evidence="input:bottom_w_m2",
          quote="电源读数未扣除背面散热",mechanism="背面散热",
          hypothesis="若约三分之一电功率从背面散失，则净热流约为原值的三分之二。属于校准假设。",
          prediction="比热保持4180时，模拟温升预计由150 K降至约100 K。",
          falsifier="若原生热量收支显示已扣除背面散热，则否定该解释。",
          target="bulk",direction="decrease")
MATERIAL=dict(expected_value=125.4,field="water.cp",value=5000,evidence="input:water.cp",
              quote="循环液是掺有添加剂的水，配方未披露",mechanism="热容量流率",
              hypothesis="原模型可能低估混合液比热，试算上界以区分物性影响。",
              prediction="保持质量流量，比热增加使温升下降。",
              falsifier="吸热和质量流量不变时温升未按反比下降。",target="bulk",direction="decrease")


def reply(*trials):
    return dict(diagnosis="对比热损失与物性假设",next_check="核对壁面热量与焓流差",trials=list(trials))


@pytest.mark.skipif(os.name!="nt",reason="Windows Jobs")
@pytest.mark.parametrize("scenario",["switch","uncited","unavailable","no_plan"])
def test_agent_path(scenario):
    fixture=cht.ChannelRebuild()
    fixture.setUp()
    try:
        t=fixture.t
        root=t.f.root
        (root/"paper.txt").write_text(PAPER,encoding="utf8")
        t.doc.update(paper_file="paper.txt",target_figure="表二",solver="fluent",
                     improvement=dict(trial_policy="response-v1"),inputs={})
        for k,x,lo,hi,u,d in [("bottom_w_m2",10000,6000,10000,"W/m2","thermal"),
                               ("water.cp",4180,3000,5000,"J/(kg K)","material")]:
            t.doc["inputs"][k]=dict(unit=u,domain=d,positive=True,assumed_range=dict(
                unit=u,basis="Synthetic uncertainty",source="fixture",lower=lo,initial=x,upper=hi))
        model=dict(fixture.model,bottom_w_m2={"$input":"bottom_w_m2"},
                   water=dict(fixture.model["water"],cp={"$input":"water.cp"}))
        (root/"template.json").write_text(json.dumps(model))
        fixture.fake=[v.replace("b'fixture'+Path('channel.msh').read_bytes()",
            "b'fixture'+json.dumps(cfg['model']).encode()") for v in fixture.fake]
        m="json.loads(Path('current.cas.h5').read_bytes()[7:])"
        response=f"(90+0.006*{m}['bottom_w_m2'])*4180/{m}['water']['cp']"
        t.cmd=[v.replace("import sys,os","import sys,os,json").replace("100 if Path",response+" if Path") for v in t.cmd]
        parent=hashlib.sha256(b"mock baseline").hexdigest()
        with patch.object(t,"baseline"):
            fixture.start()
        plan,=local_cases.selected(t.f.path)
        plan.update(origin="NEW_FROM_PAPER",case_sha256=parent)
        t.f.write(plan)
        paper=local_cases.fr._hash(root/"paper.txt")
        (root/"selection.json").write_text(wf.encode(dict(round_id="synthetic",
            authorized=True,paper_sha256=paper,cases=[plan])))
        t.doc.update(ordinary_recovery=True,round_evidence=dict(round_id="synthetic",
            authorization_ref="fixture",case_source="fixture",metrics_source="fixture",
            selection="selection.json",paper_sha256=paper,built_sha256=plan["case_sha256"]))
        t.doc["metrics"]["bulk"].update(formula="fluid_temperature",
            inputs=dict(fluid=dict(report="bulk",unit="K",selection="synthetic mixed rise")))
        t.task.write_text(wf.encode(t.doc),encoding="utf8")
        (root/"fyp.json").write_text(wf.encode(dict(paper="paper",cases={
            t.task.name:dict(case_id="a",reference=dict(case_id="a",source="paper.txt",
                metrics_sha256=wf.digest(t.doc["metrics"])))})))
        def simulated_drill(path):
            base,=local_cases.run(t.f.path,status=True)
            synthetic_stop(root,base,t.proof)

        def decide(payload,until,**kwargs):
            assert payload["paper"][0]["excerpt"]==PAPER
            assert payload["current_asset"]==payload["tests"][-1]["asset"]
            assert payload["strategy"]=="physics-agent-v1"
            if scenario=="unavailable":
                raise OSError("offline researcher unavailable")
            if scenario=="uncited":
                return reply(dict(LOAD,quote="invented sentence"))
            if scenario=="no_plan":
                return reply()
            if len(payload["tests"])==1:
                return reply(LOAD,MATERIAL)
            test=payload["tests"][-1]["verdict"]
            assert test["prediction_error"]==pytest.approx(30.00002)
            assert payload["anchor"]["bottom_w_m2"]==6666.67
            return dict(reply(dict(MATERIAL,expected_value=108.68,
                prediction="按保留点温升和比热反比估计约108.68 K。")),
                diagnosis="热流变化的观测斜率仅约0.006，正比预测不成立。改试混合液比热。")

        with (patch.object(research_agent,"consult",side_effect=decide) as agent,
              patch.object(channel_revision,"command",return_value=fixture.fake) as build,
              patch.object(local_cases,"command",return_value=t.cmd) as solve,
              patch.object(study_stop,"ensure",side_effect=simulated_drill)):
            with redirect_stdout(io.StringIO()) as output:
                code=case_flow.main(["new",str(t.task),"--execute"])
            data=json.loads(output.getvalue())
            if scenario!="switch":
                assert code==3 and not data["workflow_complete"] and not data["scientific_pass"]
                assert data["case"]["action"]=="BLOCKED_REDIAGNOSE"
                assert data["case"]["reason"]==("CORRECTION_REVIEW" if scenario=="unavailable" else "NO_BOUND_TRIAL")
                assert agent.call_count==solve.call_count==1 and not build.called
                print("PENDING",scenario,data["case"]["reason"],data["case"]["missing"])
                return
            assert data["case"]["action"]=="CONDITIONAL_PASS"
            assert code==0,output.getvalue()[-900:]
            replay=improve_case.run(t.task,True)
            assert agent.call_count==2 and solve.call_count==3 and build.call_count==2
            assert replay["new_submissions"]==0 and replay["state"]=="CONDITIONAL_PASS"
            h=replay["history"]
            assert [x.get("axis") for x in h]==[None,"bottom_w_m2","water.cp"]
            assert all(x["events"]["reopen"]=="VERIFIED" for x in h)
            assert h[-1]["test_result"]["actual"]==pytest.approx(108.68001672)
            print("PHYSICS "+json.dumps([dict(point=x["point"],score=x["scores"]["bulk"],
                  reopen=x["events"]["reopen"],decision=x["decision"],plan=x.get("trial_plan"),
                  test=x.get("test_result")) for x in h]))
    finally:
        fixture.doCleanups()

FLOW="Le débit massique est maintenu constant. La viscosité du mélange dépend de la température ; la masse volumique a été déduite du mélange initial."
MU=dict(field="mu",value=.0014,evidence="input:mu",
        quote="La viscosité du mélange dépend de la température",mechanism="黏性剪切阻力",
        hypothesis="基线低估有效黏度",prediction="质量流量和密度固定，压降提高40%",
        falsifier="确认仅黏度提高而压降未提高",target="dp",direction="increase",expected_value=109.2)
RHO=dict(field="rho",value=950,evidence="input:rho",
         quote="la masse volumique a été déduite du mélange initial",mechanism="体积流量",
         hypothesis="初始密度可能偏高",prediction="密度降低5%，压降提高约5.26%",
         falsifier="密度降低且质量流量固定，压降未提高",target="dp",direction="increase",expected_value=82.11)


@pytest.mark.skipif(os.name!="nt",reason="Windows Jobs")
def test_french_pressure():
    import test_improve_case as baseline
    import test_local_cases as fx
    from server import java_study_stop
    t=baseline.Loop()
    t.setUp()
    try:
        root=t.f.root
        (root/"paper.txt").write_text(FLOW,encoding="utf8")
        t.recipe.write_bytes(b"double mu=/*p2s:mu*/0.001; double rho=/*p2s:rho*/1000;")
        t.doc.update(paper_file="paper.txt",target_figure="Tableau 1",solver="comsol",
            improvement=dict(trial_policy="response-v1",pivot_strategy="physics-agent-v1"),
            physics=dict(wall="no slip",flow="constant mass"),inputs={},
            metrics=dict(dp=dict(reference=100,definition="pressure loss",unit="Pa",source="fixture")))
        for key,x,lo,hi,u in [("mu",.001,.0008,.0014,"Pa s"),("rho",1000,950,1050,"kg/m3")]:
            t.doc["inputs"][key]=dict(unit=u,positive=True,assumed_range=dict(
                lower=lo,initial=x,upper=hi,basis="mixture uncertainty",unit=u,source="fixture"))
        plan,=local_cases.selected(t.f.path)
        plan.update(origin="NEW_FROM_PAPER",case_sha256=local_cases.fr._hash(t.recipe))
        t.f.write(plan)
        paper=local_cases.fr._hash(root/"paper.txt")
        (root/"selection.json").write_text(wf.encode(dict(round_id="synthetic",
            authorized=True,paper_sha256=paper,cases=[plan])))
        t.doc.update(ordinary_recovery=True,round_evidence=dict(round_id="synthetic",
            authorization_ref="fixture",case_source="fixture",metrics_source="fixture",
            selection="selection.json",paper_sha256=paper,built_sha256=plan["case_sha256"]))
        t.task.write_text(wf.encode(t.doc),encoding="utf8")
        def drill(*args,**kwargs):
            base,=local_cases.run(t.f.path,status=True)
            synthetic_stop(root,base,t.proof)
        script=fx.COMSOL.replace("with patch(", """a,b=[float(x.split(";")[0]) for x in Path("NativeRecipe.java").read_text().split("*/")[1:]]
dp=str(78*(a/.001)*(1000/b))
sys.argv[2]=sys.argv[2].replace("mean_temperature_K,300,300","dp,"+dp+","+dp)
with patch(""")
        cmd=[*t.cmd[:4],script,str(fx.ROOT),fx.JAVA]
        def decide(payload,until,**kwargs):
            assert payload["paper"][0]["excerpt"]==FLOW
            assert payload["anchor"]==dict(mu=.001,rho=1000)
            return dict(diagnosis="层流压降偏低，检查黏度与密度",next_check="检查质量流量和测压截面",trials=[MU,RHO])
        with (patch.object(research_agent,"consult",side_effect=decide) as agent,
              patch.object(local_cases,"command",return_value=cmd) as solve,
              patch.object(java_study_stop,"ensure",side_effect=drill)):
            with redirect_stdout(io.StringIO()) as output:
                code=case_flow.main(["new",str(t.task),"--execute"])
            assert code==0,output.getvalue()[:1700]
            replay=improve_case.run(t.task,True)
            assert replay["new_submissions"]==0 and agent.call_count==1 and solve.call_count==2
            h=replay["history"]
            assert h[-1]["test_result"]["actual"]==pytest.approx(109.2)
            print("FLOW "+json.dumps([dict(point=x["point"],score=x["scores"]["dp"],
                 reopen=x["events"]["reopen"],decision=x["decision"],plan=x.get("trial_plan"),
                 test=x.get("test_result")) for x in h]))
    finally:
        t.doCleanups()


@pytest.mark.parametrize("bad",[
    {"quote":"not in the original paper"},{"field":"fixed"},{"value":.003},
    {"evidence":"input:rho"},{"direction":"decrease"},{"expected_value":77},
    {"target":"auxiliary"},{"falsifier":""},{"value":.001}])
def test_unsafe_candidate_skipped(bad):
    from server.physics_agent import choose
    payload=dict(paper=[dict(page=2,excerpt=FLOW)],residuals=dict(dp=-22/15),
        retained_scores=dict(dp=dict(actual=78)),anchor=dict(mu=.001,rho=1000),
        eligible={key:dict(evidence="input:"+key,action="ASSUMPTION",bounds=bounds)
                  for key,bounds in [("mu",[.0008,.0014]),("rho",[950,1050])]})
    answer=dict(diagnosis="flow",next_check="check mass flow",trials=[dict(MU,**bad),RHO])
    point,choice,why=choose(answer,payload,[],{})
    assert why and point==dict(mu=.001,rho=950) and choice["page"]==2
    answer["trials"].pop()
    assert choose(answer,payload,[],{})[0] is None


def test_opt_out_and_legacy(tmp_path):
    from server.physics_agent import active
    (tmp_path/"fyp.json").write_text("{}")
    cfg=dict(trial_policy="response-v1")
    assert active(tmp_path,cfg)
    assert not active(tmp_path,dict(cfg,research_agent=False))
    assert not active(tmp_path,dict(cfg,pivot_strategy="source-response-v1"))
    assert not active(tmp_path,{})

"""Windows Job/SQLite integration with a synthetic Fluent API and scripted researcher."""
import hashlib
import io
import os
from contextlib import redirect_stdout
from unittest.mock import patch

import pytest
import test_channel_revision as cht
from server import channel_revision, improve_case, local_cases, research_agent, seed_research
from server import science_workflow as wf


def proposal(value=.00028, **changes):
    item=dict(field="base_m",value=value,evidence="input:base_m",
              hypothesis="Change spreading thickness within the assumed range",
              prediction="Reduce the signed excess in the thermal report",
              falsifier="Reject if the error does not decrease")
    return dict(item, **changes)


def answer(*items):
    return dict(diagnosis="Mesh was worse and the material seed still misses the target",
                next_check="Check the baseline spreading assumption against saved temperatures",
                trials=list(items))


@pytest.mark.skipif(os.name!="nt",reason="real Windows Jobs")
@pytest.mark.parametrize("scenario",["pass","fresh","bound","no_fields","expiry","no_evidence","offline","another"])
def test_prepared_then_research(scenario):
    fixture=cht.ChannelRebuild()
    fixture.setUp()
    try:
        t=fixture.t
        root=t.f.root
        (root/"paper.txt").write_text("Fig. 8. Thermal resistance and bulk temperature of a heated channel.")
        t.doc.update(paper_file="paper.txt",target_figure="Fig. 8",solver="fluent")
        seeds=[]
        for label in ("numerics","material"):
            f=root/(label+".cas.h5")
            f.write_text(label)
            seeds.append(dict(case=f.name,sha256=local_cases.fr._hash(f),
                parent_sha256=hashlib.sha256(b"mock baseline").hexdigest(),domain=label,
                source="synthetic "+label+" test",origin="NEW_FROM_PAPER"))
        t.doc["improvement"]=dict(max_revisions="until_deadline",trial_policy="response-v1",
                                   corrections=seeds)
        if scenario=="bound":
            t.doc["improvement"]["evidence_pivot"]=True
        t.cmd=[s.replace("else 150","else {b'numerics':160,b'material':130}.get(Path('current.cas.h5').read_bytes(),150)")
               for s in t.cmd]
        if scenario=="no_fields":
            t.doc["inputs"]={}
            t.doc.pop("template_type")
            t.doc.pop("template")
        if scenario=="another":
            t.cmd=[s.replace("100 if Path", "120 if Path") for s in t.cmd]
        if scenario in ("fresh","bound"):
            from server import case_flow, study_stop
            from test_case_revision import synthetic_stop
            if scenario=="bound":
                fixture.cfg["version"]="23.1.0"
                t.proof["route"]="23.1.0"
                t.cmd=[s.replace('api=MagicMock()', 'api=MagicMock(); api.__version__="0.37.0"')
                        .replace('return_value="24.2"', 'return_value="23.1.0"')
                        .replace("patch.object(w,", "patch.object(w.fr,")
                        .replace("session.settings.file.write_case_data.side_effect=save", "session.settings.file.write_case_data=None\nsession.tui.file.write_case_data.side_effect=save")
                        .replace("'no_gui'", "'hidden_gui'") for s in t.cmd]
            with patch.object(t,"baseline"):
                fixture.start()
            plan,=local_cases.selected(t.f.path)
            plan.update(origin="NEW_FROM_PAPER",case_sha256=seeds[0]["parent_sha256"])
            if scenario=="bound":
                plan["version"]="23.1.0"
                plan["reports"]=["bulk","tbase","pin","pout"]
                t.cmd=[s.replace('{"bulk":[100 if Path','{"tbase":[200],"pin":[1200],"pout":[200],"bulk":[100 if Path')
                       for s in t.cmd]
            t.f.write(plan)
            paper=local_cases.fr._hash(root/"paper.txt")
            (root/"selection.json").write_text(wf.encode(dict(round_id="synthetic",
                authorized=True,paper_sha256=paper,cases=[plan])))
            t.doc.update(ordinary_recovery=True,round_evidence=dict(round_id="synthetic",
                authorization_ref="fixture",case_source="fixture",metrics_source="fixture",
                selection="selection.json",paper_sha256=paper,built_sha256=plan["case_sha256"]))
            t.doc["metrics"]["bulk"].update(formula="fluid_temperature",
                inputs=dict(fluid=dict(report="bulk",unit="K",selection="synthetic volume mean")))
            if scenario=="bound":
                def component(key,unit):
                    return dict(report=key,unit=unit,selection="synthetic "+key)
                common=dict(unit="1",definition="synthetic",source="fixture",scale_source="fixture")
                metrics=t.doc.pop("metrics")
                metrics["Nu"]=dict(common,formula="nu_wall_bulk",reference=10,scale_K=1000,
                    inputs=dict(wall=component("tbase","K"),fluid=component("bulk","K")))
                metrics["Darcy_f"]=dict(common,formula="darcy_pressure",reference=.2,scale_per_Pa=.0002,
                    inputs=dict(inlet=component("pin","Pa"),outlet=component("pout","Pa")))
                source=root/"scores.json"
                source.write_text(wf.encode(dict(plan,metrics=metrics)))
                t.doc["score_binding"]=dict(file=source.name,sha256=local_cases.fr._hash(source))
                t.doc["round_evidence"]["metrics_source"]=source.name
            t.task.write_text(wf.encode(t.doc))
            t.folder=root/".paper2simu-science"/wf.digest(["paper","a"])[:24]
            def simulated_drill(path):
                base,=local_cases.run(t.f.path,status=True)
                synthetic_stop(root,base,t.proof)
        else:
            fixture.start()
        def researcher(payload,until,**kwargs):
            assert until==wf.read(t.folder/"improvement.json")["deadline_ns"]
            if len(payload["observations"])>3:
                assert scenario=="another" and payload["observations"][-1]["trial_plan"]["prediction"]
                return answer()
            assert [v["decision"] for v in payload["observations"]]==["KEEP","REVERT","KEEP"]
            assert payload["retained"]==seeds[-1]["sha256"]
            if scenario=="no_fields":
                assert not payload["eligible"] and "No adjustable" in payload["blocked"]
                return answer(proposal())
            if scenario=="expiry":
                from server import managed_job
                clock=patch.object(managed_job,"remaining",return_value=-1)
                clock.start()
                fixture.addCleanup(clock.stop)
            if scenario=="offline":
                raise OSError("synthetic researcher unavailable")
            if scenario=="no_evidence":
                return answer(proposal(prediction=""))
            assert payload["eligible"]["base_m"]["domain"]=="geometry"
            assert payload["advisory_only_normalized_residuals"]["base_m"]["proposal"]
            return answer(proposal(.00025),proposal())
        with (patch.object(research_agent,"consult",side_effect=researcher) as agent,
              patch.object(channel_revision,"command",return_value=fixture.fake) as build,
              patch.object(local_cases,"command",return_value=t.cmd) as solve):
            with redirect_stdout(io.StringIO()) as output:
                if scenario in ("fresh","bound"):
                    with patch.object(study_stop,"ensure",side_effect=simulated_drill):
                        code=case_flow.main(["new",str(t.task),"--execute"])
                    assert code==0,output.getvalue()[-700:]
                else:
                    code=wf.main([str(t.task),"--built","--execute"])
            result=wf.read(t.folder/"improvement.json")
            if scenario not in ("pass","fresh","bound"):
                expected={"expiry":"EXPIRED","offline":"CORRECTION_REVIEW"}.get(scenario,"NO_BOUND_TRIAL")
                assert result["state"]==expected, result.get("reason")
                assert agent.call_count==(2 if scenario=="another" else 1)
                assert solve.call_count==(3 if scenario=="another" else 2)
                assert build.call_count==int(scenario=="another")
                if scenario=="offline":
                    assert result["research_failure"]["kind"]=="OSError"
                if scenario in ("no_fields","no_evidence"):
                    assert result["best"]["asset"]==seeds[-1]["sha256"]
                    assert result["next_review"]["research"]["state"]=="REVIEWED"
                if scenario=="another":
                    assert improve_case.run(t.task,True)["new_submissions"]==0
                    assert agent.call_count==2 and solve.call_count==3
                return
            assert result["state"]=="CONDITIONAL_PASS",(result["state"],result.get("reason"),output.getvalue()[-600:])
            assert code==0 and result["new_submissions"]==3
            assert [r["decision"] for r in result["history"]]==["KEEP","REVERT","KEEP","KEEP"]
            assert result["best"]["point"]=={"base_m":.00028}
            assert result["best"]["scores"]["bulk"]["status"]=="PASS"
            assert result["best"]["events"]["reopen"]=="VERIFIED"
            assert result["best"]["trial_plan"]["falsifier"]
            assert result["research_summary"]["rejected"]==["repeated or unresolved point"]
            if scenario=="bound":
                first=result["history"][0]
                assert first["scores"]["Nu"]["status"]=="FAIL"
                assert all(h["events"]["reopen"]=="VERIFIED" for h in result["history"])
                assert all(result["best"]["scores"][k]["status"]=="PASS" for k in metrics)
                from server.score_binding import prepare_task
                t.task=prepare_task(t.task)
            restored=improve_case.run(t.task,True)
            assert restored["state"]=="CONDITIONAL_PASS",restored.get("reason")
            assert restored["new_submissions"]==0
            assert agent.call_count==build.call_count==1 and solve.call_count==(4 if scenario in ("fresh","bound") else 3)
        base,rows=improve_case.history(root,local_cases.selected(t.f.path)[0])
        assert len(rows)==3 and all(r["active_at_close"]==0 and r["revision_of"]==base["input_sha256"]
            and r["first_submit_ns"]==base["first_submit_ns"] and r["deadline_ns"]==base["deadline_ns"]
            and r["operation_id"]==base["operation_id"] for r in rows)
    finally:
        fixture.doCleanups()


@pytest.mark.parametrize("bad",[proposal(.00025),proposal(.00029,evidence=""),proposal(.0004),
    proposal(falsifier=""),proposal(field="inlet"),proposal(evidence="invented")])
def test_reject(bad):
    payload=dict(anchor={"base_m":.00025},eligible={"base_m":dict(
        action="ASSUMPTION",bounds=[.0002,.0003],evidence="input:base_m")})
    point,_,rejected=seed_research.select(answer(bad),payload,[],{})
    assert point is None and rejected

"""Windows Job/SQLite integration with a synthetic Fluent API without scripted research or routing."""
import hashlib
import io
import os
from contextlib import redirect_stdout
from unittest.mock import patch

import pytest
import test_channel_revision as cht
from server import channel_revision, improve_case, local_cases, research_agent
from server import science_workflow as wf


import json
from pathlib import Path


@pytest.mark.skipif(os.name!="nt",reason="real Windows Jobs")
@pytest.mark.parametrize("scenario",["learn","steeper","weak","strong","conflict","triad","mismatch"])
def test_natural_plateau(scenario):
    fixture=cht.ChannelRebuild()
    fixture.setUp()
    try:
        t=fixture.t
        root=t.f.root
        (root/"paper.txt").write_text("Fig. 8. Bulk temperature.\nFig. 8 bulk increases with channel length.\nFig. 8 bulk decreases with channel width.")
        if scenario=="conflict":
            with (root/"paper.txt").open("a") as paper:
                paper.write("\n"+"Fig. 8 bulk description.\n"*12+"Fig. 8 bulk increases with channel width.")
        t.doc.update(paper_file="paper.txt",target_figure="Fig. 8",solver="fluent",
            improvement=dict(trial_policy="response-v1",evidence_pivot=True,pivot_strategy="source-response-v1"))
        for k in ("height_m","width_m","length_m"):
            x=fixture.model[k]
            t.doc["inputs"][k]=dict(unit="m",positive=True,assumed_range=dict(unit="m",
                basis="Synthetic fabrication uncertainty",source="fixture",lower=x*.8,initial=x,upper=x*1.2))
        (root/"template.json").write_text(json.dumps({**fixture.model,
            **{k:{"$input":k} for k in t.doc["inputs"]}}))
        # Synthetic report depends only on rebuilt geometry, never on revision number.
        fixture.fake=[v.replace("b'fixture'+Path('channel.msh').read_bytes()",
            "b'fixture'+json.dumps(cfg['model']).encode()") for v in fixture.fake]
        model="json.loads(Path('current.cas.h5').read_bytes()[7:])"
        response=f"150-400000*({model}['width_m']-.001)+50*(.006-{model}['length_m'])"
        slope={"learn":270000,"steeper":320000}.get(scenario)
        if slope:
            response=response.replace("400000",str(slope))
        if scenario!="weak":
            response=response.replace("+50*","+50000*")
        t.cmd=[v.replace("import sys,os","import sys,os,json").replace("100 if Path",response+" if Path") for v in t.cmd]
        parent=hashlib.sha256(b"mock baseline").hexdigest()
        from server import case_flow, study_stop
        from test_case_revision import synthetic_stop
        with patch.object(t,"baseline"):
            fixture.start()
        plan,=local_cases.selected(t.f.path)
        plan.update(origin="NEW_FROM_PAPER",case_sha256=parent)
        if scenario in ("triad","mismatch"):
            t.doc["improvement"]["triad_review"]=True
            with (root/"paper.txt").open("a") as article:
                article.write("\nFig. 8 inlet temperature = 298.15 K.")
            plan["reports"]=["bulk","tin"]
            tin=298.15 if scenario=="triad" else 311.
            t.cmd=[v.replace('{"bulk":[', '{"tin":['+str(tin)+'],"bulk":[') for v in t.cmd]
        t.f.write(plan)
        paper=local_cases.fr._hash(root/"paper.txt")
        (root/"selection.json").write_text(wf.encode(dict(round_id="synthetic",
            authorized=True,paper_sha256=paper,cases=[plan])))
        t.doc.update(ordinary_recovery=True,round_evidence=dict(round_id="synthetic",
            authorization_ref="fixture",case_source="fixture",metrics_source="fixture",
            selection="selection.json",paper_sha256=paper,built_sha256=plan["case_sha256"]))
        t.doc["metrics"]["bulk"].update(formula="fluid_temperature",
            inputs=dict(fluid=dict(report="bulk",unit="K",selection="synthetic volume mean")))
        t.task.write_text(wf.encode(t.doc))
        if scenario in ("weak","learn","steeper"):
            (root/"fyp.json").write_text(wf.encode(dict(paper="paper",cases={
                t.task.name:dict(case_id="a",reference=dict(case_id="a",source="paper.txt",
                    metrics_sha256=wf.digest(t.doc["metrics"])))})))
        t.folder=root/".paper2simu-science"/wf.digest(["paper","a"])[:24]
        def simulated_drill(path):
            base,=local_cases.run(t.f.path,status=True)
            synthetic_stop(root,base,t.proof)

        with (patch.object(research_agent,"consult",side_effect=AssertionError("external research prohibited")) as agent,
              patch.object(channel_revision,"command",return_value=fixture.fake) as build,
              patch.object(local_cases,"command",return_value=t.cmd) as solve,
              patch.object(study_stop,"ensure",side_effect=simulated_drill)):
            with redirect_stdout(io.StringIO()) as output:
                code=case_flow.main(["new",str(t.task),"--execute"])
            assert (t.folder/"improvement.json").exists(),output.getvalue()[-1300:]
            result=wf.read(t.folder/"improvement.json")
            h=result["history"]
            print(result["state"],result.get("reason"),[(r["point"],r["decision"],r.get("residuals")) for r in h])
            if scenario in ("triad","mismatch"):
                reviews=result["evidence_reviews"]
                print("TRIAD",scenario,json.dumps(reviews))
                if scenario=="mismatch":
                    assert reviews[0]["issues"]==["inlet_k: native / saved"]
                    assert result["state"]=="NO_BOUND_TRIAL" and build.call_count==2 and solve.call_count==3
                    assert not agent.called
                    return
                assert all(not r["issues"] for r in reviews)
                assert reviews[1]["previous_tests"][0]["result"]=="REFUTED_AT_POINT"
                assert h[-1]["test_result"]["result"]=="SUPPORTED_AT_POINT"
            passed=scenario!="conflict"
            n=5 if slope is not None else 4 if passed else 3
            assert result["state"]==("CONDITIONAL_PASS" if passed else "NO_BOUND_TRIAL")
            if scenario in ("weak","learn","steeper"):
                assert json.loads(output.getvalue())["scientific_pass"],output.getvalue()[:800]
            assert (code==0)==passed
            assert [r["decision"] for r in h]==["KEEP","REVERT","REVERT","REVERT"]+["KEEP"]*(n-3)
            assert h[3]["axis"]=="length_m"
            if passed:
                assert h[4]["axis"]=="width_m"
                assert h[4]["point"]["length_m"]==h[0]["point"]["length_m"]
            assert all(r["events"]["reopen"]=="VERIFIED" for r in h)
            assert len({r["asset"] for r in h})==n+1
            assert not agent.called
            assert build.call_count==n and solve.call_count==n+1
            base,rows=improve_case.history(root,local_cases.selected(t.f.path)[0])
            assert len(rows)==n and result["new_submissions"]==n
            assert all(r["state"]=="CLOSED" and r["active_at_close"]==0 and r["submissions"]==1
                       and r["revision_of"]==base["input_sha256"] and
                       all(r[k]==base[k] for k in ("operation_id","deadline_ns","first_submit_ns"))
                       for r in rows)
            assert all(a["finished_ns"]<=b["started_ns"] for a,b in zip([base]+rows,rows))
            assert base["deadline_ns"]-base["first_submit_ns"]==14400*10**9
            decisions=[wf.read(Path(path)) for path in result["decisions"]]
            pivots=[d for d in decisions if "policy" in d]
            assert [d["response_policy"]["trigger"] for d in pivots]==["flat_stalled","rejected_axis"]+["measured_response"]*(slope is not None)
            if slope is not None:
                assert h[5]["point"]["width_m"]==pytest.approx(.001+50/slope)
                assert "signed slopes" in h[5]["trial_plan"]["hypothesis"]
                assert h[3]["test_result"]["result"]=="REFUTED_AT_POINT"
                assert h[5]["test_result"]["result"]=="SUPPORTED_AT_POINT"
            assert len(pivots[0]["policy"]["answer"]["trials"])==(2 if passed else 1)
            assert all(r["trial_plan"]["estimated_ns"]>0 for r in h[3:])
            restored=improve_case.run(t.task,True)
            assert restored["state"]==result["state"] and restored["new_submissions"]==0
            assert not agent.called and build.call_count==n and solve.call_count==n+1
            if not passed:
                with patch("server.managed_job.remaining",return_value=1):
                    short=improve_case.run(t.task,True)
                assert short["state"]=="INSUFFICIENT_TIME" and short["new_submissions"]==0
                assert not agent.called and build.call_count==n and solve.call_count==n+1
            audit=dict(scenario=scenario,state=result["state"],new_submissions=result["new_submissions"],replay=restored["new_submissions"],
                external_calls=agent.call_count,operation_digest=wf.digest(base["operation_id"]),
                budget_replay=short["state"] if not passed else None,
                ledger=[{key:row[key] for key in ("state","active_at_close","submissions","input_sha256",
                    "revision_of","deadline_ns","first_submit_ns")} for row in rows],
                deadline_ns=base["deadline_ns"],first_submit_ns=base["first_submit_ns"],
                decisions=[dict(trigger=d["response_policy"],advice=d["policy"]["answer"],
                    selected=d["point"],anchor=d["anchor"]) for d in pivots],
                trials=[dict(asset=r["asset"],point=r["point"],scores=r["scores"],
                    decision=r["decision"],selected_after=r["selected_after"],reopen=r["events"]["reopen"],
                    elapsed_s=r["elapsed_s"],plan=r.get("trial_plan"),
                    started_ns=row.get("started_ns"),finished_ns=row["finished_ns"])
                    for r,row in zip(h,[base]+rows)])
            print("AUDIT "+json.dumps(audit))
    finally:
        fixture.doCleanups()

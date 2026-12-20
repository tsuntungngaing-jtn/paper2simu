"""No prepared corrections. Exercise normal workflow and real Windows Jobs with fake vendors."""
import io
from pathlib import Path
import os
from contextlib import redirect_stdout
from unittest.mock import patch
import pytest
import test_channel_revision as cht
import test_improve_case as fx
from test_case_revision import synthetic_stop
from server import improve_case as loop, science_workflow as wf, local_cases as local
from server import channel_revision as builder

pytestmark = pytest.mark.skipif(os.name != "nt", reason="Windows Job")


def configure(t, body):
    t.doc.pop("diagnosis",None)
    t.doc.update(paper_file="paper.txt",target_figure="Fig. 8")
    t.doc["improvement"] = {"max_revisions":"until_deadline","corrections":[]}
    (t.f.root/"paper.txt").write_text(body,encoding="utf8")


@pytest.fixture
def java():
    t = fx.Loop()
    t.setUp()
    try:
        yield t
    finally:
        t.doCleanups()


def invoke(t):
    with redirect_stdout(io.StringIO()) as buf:
        code = wf.main([str(t.task),"--built","--execute"])
    assert code==0,buf.getvalue()
    result = wf.read(t.folder/"improvement.json")
    assert result["state"]=="CONDITIONAL_PASS", (result["state"],result.get("reason"))
    return result


def test_source(java):
    t = java
    configure(t,"Validation\nFig. 2\nradius = 0.8 mm\fResults\nFig. 8\nRadius = 600 µm\n")
    t.baseline()
    with patch.object(local,"command",return_value=t.cmd) as launch:
        r = invoke(t)
        assert invoke(t)["new_submissions"]==0 and launch.call_count==1
    assert r["best"]["point"]=={"r":.6}
    record = wf.read(Path(r["decisions"][0]))
    assert record["method"]=="SOURCE_CORRECTION"
    assert record["knowledge"]["geometry"]["hits"]
    assert record["fields"]["r"]["leads"][0]["excluded"]
    assert record["fields"]["r"]["leads"][1]["page"]==2
    assert t.recipe.read_bytes()==b"double r=/*p2s:r*/0.4;"
    assert r["deadline_ns"]-r["first_submit_ns"]==14400*10**9


def test_feedback(java):
    t=java
    configure(t,"Fig. 8\nHeat transfer in the duct")
    t.baseline()
    with patch.object(local,"command",return_value=t.cmd) as launch:
        r=invoke(t)
        assert r["new_submissions"]==3
        assert [v["decision"] for v in r["history"]]==["KEEP","REVERT","REVERT","KEEP"]
        assert len(set(r["decisions"]))==3
        assert invoke(t)["new_submissions"]==0 and launch.call_count==3


def test_conflict(java):
    t=java
    configure(t,"Fig. 8\nRadius = 0.6 mm\nRadius = 0.7 mm")
    t.baseline()
    with patch.object(local,"command",side_effect=AssertionError):
        assert loop.run(t.task,True)["state"]=="SOURCE_CONFLICT"
        (t.f.root/"paper.txt").write_text("Fig. 8\nRadius = 0.6 mm")
        assert loop.run(t.task,True)["state"]=="INPUT_CHANGED"


def test_guard(java):
    t=java
    configure(t,"Fig. 8\nRadius = 0.6 mm")
    t.baseline()
    with patch.object(local,"command",side_effect=AssertionError):
        assert loop.run(t.task)["state"]=="CORRECTION_PROPOSED"
        t.doc["revision"]["authorized"]=False
        t.write()
        assert loop.run(t.task,True)["state"]=="NO_REVISION_AUTHORITY"
        t.doc["revision"]["authorized"]=True
        t.write()
        with patch.object(loop.time,"time_ns",return_value=10**19):
            assert loop.run(t.task,True)["state"]=="EXPIRED"
        (t.f.root/"proof.json").unlink()
        assert loop.run(t.task,True)["state"]=="STOP_RECEIPT_UNAVAILABLE"


def test_failed_channel():
    c=cht.ChannelRebuild()
    c.setUp()
    try:
        t=c.t
        configure(t,"Fig. 8\nBase thickness = 0.3 mm")
        t.cmd=[x.replace("else 150","else float('nan')") for x in t.cmd]
        def baseline():
            t.write()
            with patch.object(local,"command",return_value=t.cmd):
                r,t.folder=wf.run(t.task,True,True)
            assert r["native_state"]=="FAILED"
            base,_=loop.history(t.f.root,local.selected(t.f.path)[0])
            synthetic_stop(t.f.root,base,t.proof)
        t.baseline=baseline
        c.start()
        with patch.object(builder,"command",return_value=c.fake) as build, \
             patch.object(local,"command",return_value=t.cmd) as solve:
            r=invoke(t)
            assert r["best"]["point"]=={"base_m":.0003}
            assert "residuals" not in r["history"][0]
            assert r["history"][0]["decision"]=="INVALID"
            assert invoke(t)["new_submissions"]==0
            assert (build.call_count,solve.call_count)==(1,1)
    finally:
        c.doCleanups()

def test_reported_parameter_is_not_a_slot(java):
    t=java
    configure(t,"Fig. 8\nRadius = 0.6 mm")
    t.doc["inputs"]["r"]["options"]=[dict(kind="reported",value=.4,unit="mm",source="Table")]
    t.baseline()
    with patch.object(local,"command",side_effect=AssertionError):
        r=loop.run(t.task,True)
        assert r["state"]=="DIAGNOSE" and r["new_submissions"]==0
        assert wf.read(Path(r["decisions"][0]))["fields"]=={}


def test_one_call(java):
    t=java
    configure(t,"Fig. 8\nRadius = 0.6 mm")
    t.write()
    original=wf.continue_authorized
    def supervised(path,report,execute):
        base,_=loop.history(t.f.root,local.selected(t.f.path)[0])
        synthetic_stop(t.f.root,base,t.proof)
        return original(path,report,execute)
    with patch.object(wf,"continue_authorized",side_effect=supervised), \
         patch.object(local,"command",return_value=t.cmd) as call,redirect_stdout(io.StringIO()) as buf:
        assert wf.main([str(t.task),"--built","--execute"])==0,buf.getvalue()
        assert call.call_count==2
        assert "CONDITIONAL_PASS" in buf.getvalue()


@pytest.mark.parametrize("body",[
    "Fig. 8(a)\n(b) Second panel\nRadius = 0.6 mm",
    "Fig. 8(a)\n(b)\nRadius = 0.6 mm",
    "Fig. 8(a)\nTable 1\nRadius = 0.6 mm",
    "Fig. 8(b)\nRadius = 0.6 mm",
    "Validation\nFig. 8(a)\nRadius = 0.6 mm",
    "Fig. 8\nRadius = 0.6 mm",
    "Fig. 8(a)\nRadius = 0.6 mm\nFig. 8(b)\nRadius = 0.7 mm",
])
def test_subfigure(java,body):
    t=java
    configure(t,body)
    t.doc["target_figure"]="Fig. 8(a)"
    t.baseline()
    with patch.object(local,"command",side_effect=AssertionError):
        r=loop.run(t.task,True)
        assert r["best"] is None
        assert r["state"] in ("SOURCE_CONFLICT","DIAGNOSE") and r["new_submissions"]==0


def test_complete_delta(java):
    t=java
    configure(t,"Fig. 8\nRadius = 0.6 mm\nWall = 0.7 mm")
    t.doc["inputs"]["wall"]=dict(t.doc["inputs"]["r"])
    t.recipe.write_bytes(t.recipe.read_bytes()+b"double wall=/*p2s:wall*/0.4;")
    t.baseline()
    with patch.object(local,"command",return_value=t.cmd) as call:
        r=invoke(t)
        assert call.call_count==1
    assert r["best"]["point"]=={"r":.6,"wall":.7}
    assert r["history"][0]["decision"]=="SUPERSEDED"
    assert r["history"][0]["selected_after"] is None


def test_response_feedback_and_replay(java):
    t=java
    configure(t,"Fig. 8\nHeat transfer in the duct")
    t.doc["improvement"]["trial_policy"]="response-v1"
    t.baseline()
    with patch.object(local,"command",return_value=t.cmd) as launch:
        result=invoke(t)
        assert result["best"]["events"]["reopen"]=="VERIFIED"
        assert wf.read(Path(result["decisions"][-1]))["response_policy"]["route"].startswith("bracket")
        assert invoke(t)["new_submissions"]==0 and launch.call_count==3


def test_basin_native_fixture_replay(java):
    t=java
    configure(t,"Fig. 8\nHeat transfer in the duct")
    t.doc["improvement"]["trial_policy"]="basin-v1"
    t.baseline()
    with patch.object(local,"command",return_value=t.cmd) as launch:
        result=invoke(t)
        records=[wf.read(Path(f)) for f in result["decisions"]]
        assert records[0]["response_policy"]["route"]=="global_cover"
        assert all(r["planning_budget"]["observed_ns"]>0 for r in records)
        assert result["best"]["events"]["reopen"]=="VERIFIED"
        n=launch.call_count
        assert invoke(t)["new_submissions"]==0 and launch.call_count==n


def test_hybrid_feedback(java):
    from test_ai_basin import answer
    t=java
    configure(t,"Fig. 8\nHeat transfer in the duct")
    t.doc["improvement"]["trial_policy"]="ai-basin-v1"
    t.baseline()
    with patch.object(local,"command",return_value=t.cmd) as launch, \
         patch("server.research_agent.consult",return_value=answer()) as review:
        result=invoke(t)
        assert review.call_count>0
        assert result["history"][-1]["feedback"]["reopen"]=="VERIFIED"
        assert result["history"][1]["feedback"]["prediction"]=="lower gap"
        calls=review.call_count,launch.call_count
        assert invoke(t)["new_submissions"]==0
        assert (review.call_count,launch.call_count)==calls

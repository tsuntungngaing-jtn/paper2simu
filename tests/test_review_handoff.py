"""Synthetic receipts. Never generate a live stop proof or invoke a solver."""
import time
import pytest

from server import case_revision, science_workflow as wf
from server.review_handoff import review


def fixture():
    now = time.time_ns()
    row = dict(paper="synthetic",case_id="a",operation_id="op",solver="fluent",
               input_sha256="a"*64, science_snapshot_sha256="b"*64, terminal_sha256="c"*64,
               job_root_pid=42,job_created=1,first_submit_ns=now-10**9,
               deadline_ns=now+14399*10**9,watch_end_tick=time.perf_counter_ns()+14399*10**9,
               state="CLOSED",exit_code=0,submissions=1,active_at_close=0)
    doc = dict(improvement={"trial_policy":"response-v1"},revision={"authorized":True})
    report = dict(verdict="REVIEW",submitted=1,native_state="CLOSED",
                  native_events={"termination":"CONVERGED","actual_iterations":854},
                  binding={"adjustable":{"gap":{}}},metrics={"loss":{"status":"FAIL"}},deadline_ns=row["deadline_ns"])
    return doc, report, row


def test_distinguish_termination_intent_and_grant():
    doc, report, row = fixture()
    r = review(doc, report, row, True)
    assert r["action"] == "REVIEW_TRIAL" and not r["execution_authorized"]
    assert r["parent"]["deadline_ns"] == row["deadline_ns"]
    assert r["parent"]["job_root_pid"] == 42 and r["stop_drill"] == "NOT_CHECKED"
    report["native_events"].update(termination="LIMIT_UNCONFIRMED",actual_iterations=1000)
    assert review(doc,report,row,True)["action"] == "DIAGNOSE_CONVERGENCE"
    row["solver"]="comsol"
    report["native_events"].update(termination="SOLVER_RETURNED")
    assert review(doc,report,row,True)["entry"]=="ENTER_CORRECTION"
    assert review(doc,report,row,False)["entry"]=="READ_ONLY"
    report["binding"]={}
    assert review(doc,report,row,True)["action"]=="NO_BOUND_TRIAL"
    doc["revision"]={}
    assert review(doc,report,row,True)["action"]=="NO_REVISION_GRANT"


def test_expiry_and_missing_drill(tmp_path, monkeypatch):
    doc, report, row = fixture()
    monkeypatch.setattr(time,"time_ns",lambda:row["deadline_ns"])
    assert review(doc,report,row,True)["action"]=="EXPIRED"
    # The parent completed successfully. The distinct iteration drill is absent.
    doc["revision"].update(reason="synthetic",input_sha256="new",parent_sha256=row["input_sha256"],
                           stop_receipt="absent.json")
    task=tmp_path/"task.json"
    task.write_text(wf.encode(doc))
    with pytest.raises(ValueError,match="independent stop evidence"):
        case_revision.request(tmp_path,task,{},row,"new")


def test_no_generic_metric_bypass():
    from server.science_review import validate_routes
    assert wf.undefined_metrics({})
    for key in ("nu","nu_ratio"):
        with pytest.raises(ValueError,match="unbound native metric"):
            validate_routes({key:{}},["Tw","Tf"])
        with pytest.raises(ValueError,match="unbound derived metric"):
            validate_routes({key:{"formula":key}},["Tw","Tf"])

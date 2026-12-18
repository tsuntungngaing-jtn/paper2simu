"""Offline traces. No solver launch or real authority."""
import json
import os
import socket
import sqlite3
from types import SimpleNamespace

import pytest

from scripts.audit_fluent import audit
from server import fluent_trace as ft, round_events as ev, science_review

LINES = ["     1  1.0000e+00  2.9026e-02  1.9975e-02  2.4191e-02  2.1931e-06  6.4183e-01  6.4717e+02  0:44:54  449","   112  1.5491e-08  2.3113e-10  1.9148e-10  2.3846e-10  9.8726e-10  2.8338e-10  2.8404e-10  0:21:52  338","!  112 solution is converged"]


def replay(tmp_path, lines=LINES, limit=450):
    root = tmp_path / ".paper2simu-local" / "run-mock"
    root.mkdir(parents=True)
    plan = dict(operation_id="mock", iterations=limit, case_sha256="b"*64)
    ready = dict(pid=os.getpid())
    row = dict(solver="fluent", paper="paper", case_id="mock", operation_id="mock", ready=ready,
               folder=str(root), input_sha256=plan["case_sha256"], job_root_pid=14, job_created=22,
               first_submit_ns=1, deadline_ns=2*10**18, submissions=1, state="CLOSED",
               exit_code=0, active_at_close=0, readback=dict(iteration_evidence="UNKNOWN"))
    for k, obj in dict(plan=plan, ready=ready, release=dict(operation_id="mock",
                        deadline_ns=row["deadline_ns"])).items():
        ft.fr.publish(root/(k+".json"), obj)
    def register(fn):
        session.cb = fn
        return 1
    session = SimpleNamespace(register_callback=register, unregister_callback=lambda x: None,
        rp_vars=lambda _: None, iterate=lambda **kw: session.cb("\n".join(lines)))
    session.transcript = session
    session.settings = SimpleNamespace(solution=SimpleNamespace(run_calculation=session))
    ev.iterate(session, plan, root)
    row["returned"] = ft.fr.read(root/"returned.json")
    if "iteration_source" in row["returned"]:
        row["stream_binding"] = ft.bind(row)
    row["saved"] = {}
    for name in ("result.cas.h5","result.dat.h5"):
        (root/name).write_bytes(name.encode())
        row["saved"][name] = ft.fr._hash(root/name)
    ft.fr.publish(root/"saved.json", row["saved"])
    return row, root


def test_live(tmp_path):
    row, root = replay(tmp_path)
    events = ev.describe(row)
    assert events["termination"] == "CONVERGED" and events["actual_iterations"] == 112
    assert row["returned"]["iteration_delta"] is None
    assert science_review.checked_scores({"metrics":{}}, row, events)[1]
    for key in ft._KEYS:
        assert not ev.converged({**row, key:"wrong"})
    (root/"iteration-output.json").write_text("{}")
    assert ev.describe(row)["actual_iterations"] is None


@pytest.mark.parametrize("lines", [[], LINES[-1:], LINES[1:], LINES[::-1],
    LINES+LINES, LINES[:2]+["! 99 solution is converged"],
    [LINES[0].replace("449","450")]+LINES[1:]])
def test_refuse(tmp_path, lines):
    row, _ = replay(tmp_path,lines)
    assert not ev.converged(row)


def test_failed(tmp_path):
    lines = [LINES[0].replace("449","1199"), LINES[1].replace("112 ","1200 ").replace("338","0")]
    row, root = replay(tmp_path,lines,1200)
    row.update(state="FAILED",save_receipt_present=True,ready=dict(pid=os.getpid()+1))
    with pytest.raises(ValueError):
        ft.extraction(root,row,row["saved"],{"Nu":float("nan")})
    assert ft.checkpoint(row)["load"] == "WORKER_REPORTED"
    row["ready"]["pid"] = os.getpid()
    events = ev.describe(row)
    assert events["termination"] == "LIMIT_UNCONFIRMED"
    assert events["checkpoint_diagnostic"]["pair"] == "HASH_MATCHED"
    assert events["reopen"] == "NOT_VERIFIED" and row["state"] == "FAILED"
    (root/"result.dat.h5").write_bytes(b"x")
    assert ft.checkpoint(row)["pair"] == "UNKNOWN"


def test_history(tmp_path):
    row, root = replay(tmp_path, [])
    dbpath = root.parent/"cases.sqlite3"
    db = sqlite3.connect(dbpath)
    db.execute("create table cases(paper,id,op,data)")
    db.execute("insert into cases values('paper','mock','mock',?)",(json.dumps(row),))
    db.commit()
    db.close()
    transcript = root/"solve.trn"
    transcript.write_text("\n".join(LINES))
    bundle = tmp_path/"bundle.json"
    h = ft.fr._hash
    ft.fr.publish(bundle, dict(ledger_status=row, host=socket.gethostname(),
        receipts={f.name:[h(f),ft.fr.read(f)] for f in root.glob("*.json")},
        transcripts={str(transcript):[h(transcript),LINES]}))
    before = h(dbpath)
    result = audit(tmp_path,bundle,h(bundle),transcript,h(transcript))
    assert result["last_step"] == 112 and not result["scoring"] and before == h(dbpath)
    other = tmp_path/"solve.trn"
    other.write_bytes(transcript.read_bytes())
    for path in (other,transcript):
        if path == transcript:
            path.write_text("! 112 solution is converged")
        with pytest.raises(ValueError):
            audit(tmp_path,bundle,h(bundle),path,h(path))


@pytest.mark.parametrize("bad", [float("nan"),float("inf"),-float("inf")])
def test_mixed_readback(tmp_path,bad):
    row,root = replay(tmp_path)
    values = [{"Nu":[bad],"flow":[-0.1106952,0.0942164]}]
    with pytest.raises(ValueError):
        ft.extraction(root,row,row["saved"],values)
    receipt = ft.fr.read(root/"extraction-error.json")
    assert receipt["invalid"] == [dict(path=[0,"Nu",0],status="INVALID",reason=str(bad))]
    assert receipt["diagnostic_values"] == [{"Nu":[None],"flow":values[0]["flow"]}]
    assert not (root/"readback.json").exists()


def test_missing_counter_cause(tmp_path):
    obs = []
    def unavailable(_):
        raise RuntimeError()
    for fn in [unavailable,lambda _: True,lambda _: None,lambda _: -1]:
        assert ft.fr.iteration_count(SimpleNamespace(rp_vars=fn),obs) is None
    assert obs[0]["status"]=="RuntimeError"
    assert all(x["value"] is None for x in obs)
    row,_ = replay(tmp_path, LINES[-1:])
    meta = row["returned"]["telemetry"]
    assert meta["subscription"]=="REGISTERED" and meta["missing"]=="INCONSISTENT_STREAM"
    assert meta["terminal_line"] == LINES[-1]

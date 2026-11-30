import hashlib
import json
from pathlib import Path

import pytest

from scripts.agent_progress import build_view, read_view, render_html
from server.review_authority import content_digest


def plan():
    return {"task_id": "fixture", "work_schema": "work-nodes/2", "work_nodes": [
        {"id": "read", "action": "read", "owner_role": "A01", "operation_scope": "read_only",
         "completion_evidence": "receipt", "resource_domain": "fixture:local", "revision_binding": "r1",
         "depends_on": [], "failure_edges": [], "attempt_budget": 1, "required_artifacts": ["artifact"]},
        {"id": "solve", "action": "solve", "owner_role": "A04", "operation_scope": "native_submission",
         "completion_evidence": "receipt", "resource_domain": "fixture:local", "revision_binding": "r1",
         "depends_on": ["read"], "failure_edges": [], "attempt_budget": 1, "requires_submission": True,
         "required_artifacts": ["solve-receipt"]},
    ]}


def event(p, kind, idx, **extra):
    return dict(event=kind, event_id=f"e{idx}", task_id="fixture", node_id="read",
                revision_binding="r1", resource_domain="fixture:local", role="A01",
                worker_id="worker", thread_id="thread", dispatch_id="dispatch", receipt_id=f"r{idx}",
                plan_sha256=content_digest(p), action="read_only", **extra)


def test_no_events_are_not_invocation():
    v = build_view(plan(), [], "0"*64)
    assert len(v["roles"]) == 10
    assert v["roles"][1]["planned"] == 1
    assert v["roles"][1]["E1_actual_invocation"] == "UNKNOWN"
    assert v["roles"][6]["applicability"] == "NOT_IN_THIS_PLAN"
    assert not v["native_execution_authorized"]


def test_real_journal_shape_and_unverified_completion(tmp_path):
    p = plan()
    events = [event(p, kind, idx) for idx, kind in enumerate(
        ["dispatch_intent", "dispatch_ack", "dispatch_claim", "dispatch_running"])]
    events.append(event(p, "dispatch_output", 4, artifacts={"artifact": "1"*64}))
    events.append({"event": "work_completed", "task_id": "fixture", "node_id": "read", "revision_binding": "r1",
                   "review_receipt": "r-review", "evidence_refs": ["receipt"], "plan_sha256": content_digest(p)})
    ppath, jpath = tmp_path/"plan.json", tmp_path/"events.jsonl"
    ppath.write_text(json.dumps(p), encoding="utf-8")
    raw = "".join(json.dumps(e)+"\n" for e in events).encode()
    jpath.write_bytes(raw)
    v = read_view(ppath, jpath)
    assert v["journal_sha256"] == hashlib.sha256(raw).hexdigest()
    assert v["nodes"][0]["dispatch_state"] == "OUTPUT_RECORDED"
    assert v["nodes"][0]["work_state"] == "COMPLETION_RECORDED_UNVERIFIED"
    assert v["roles"][1]["E4_independent_verification"] == "UNKNOWN"
    assert v["nodes"][1]["dispatch_state"] == "NO_DISPATCH_RECORD"
    assert "STRUCTURAL RECORDS ONLY" in render_html(v)
    assert jpath.read_bytes() == raw


def test_unbound_and_stale_events_do_not_enter_current_timeline():
    p = plan()
    good = {"event": "submitted", "event_id": "ok", "task_id": "fixture",
            "plan_sha256": content_digest(p), "operation_id": "original"}
    events = [
        good,
        dict(good, event_id="foreign", task_id="other"),
        dict(good, event_id="stale", plan_sha256="0" * 64),
        {"event": "submitted", "event_id": "missing"},
        {"event": "work_blocked", "event_id": "unbound", "node_id": "read",
         "revision_binding": "r1", "evidence_refs": ["receipt"]},
    ]
    view = build_view(p, events, "1" * 64)
    assert [row["event_id"] for row in view["timeline"]] == ["ok"]
    assert view["unmapped"] == {"unbound_trial": 3, "unbound_work": 1}
    assert view["nodes"][0]["work_state"] == "NO_WORK_RECORD"


def test_conflict_and_activation_fail_closed():
    p = plan()
    first = event(p, "dispatch_intent", 1)
    with pytest.raises(ValueError):
        build_view(p, [first, dict(first, thread_id="other")], "0"*64)
    with pytest.raises(ValueError):
        build_view(p, [{"event": "revision_activated"}], "0"*64)


def test_partial_journal_and_html_escape(tmp_path):
    ppath, jpath = tmp_path/"plan.json", tmp_path/"events.jsonl"
    ppath.write_text(json.dumps(plan()), encoding="utf-8")
    jpath.write_text('{"event":', encoding="utf-8")
    with pytest.raises(ValueError):
        read_view(ppath, jpath)
    assert "<script>" not in render_html({"error": "<script>"})


def test_visualization_uses_recorded_timestamps_only():
    p = plan()
    ev = event(p, "dispatch_intent", 0, timestamp_utc="2026-01-01T10:00:00+00:00")
    v = build_view(p, [ev], "0"*64)
    page = render_html(v)
    assert 'class="role-card"' in page
    assert "Recorded event timestamps by role" in page
    assert "2026-01-01T10:00:00+00:00" in page
    assert "no execution durations" in page
    assert "No mapped offset-aware timestamps" in render_html(build_view(p, [], "0"*64))


def test_stale_completion_even_with_current_revision_id():
    p = plan()
    stale = event(p, "work_completed", 1, evidence_refs=["receipt"], review_receipt="receipt")
    stale["plan_sha256"] = "0" * 64
    view = build_view(p, [stale, stale], "1" * 64)
    assert view["timeline"] == []
    assert view["unmapped"] == {"unbound_work": 1}


def test_watch_partial_recovery_stop_and_fresh_restart(tmp_path, monkeypatch):
    import sys
    from scripts import agent_progress

    p = plan()
    plan_path, journal = tmp_path / "plan", tmp_path / "journal"
    plan_path.write_text(json.dumps(p), encoding="utf8")
    raw = (json.dumps(event(p, "dispatch_intent", 1)) + "\n").encode()
    journal.write_bytes(raw)
    output = tmp_path / "watch"
    stages = iter([b'{"event":', raw])

    def tick(_):
        result = json.loads((output / "progress.json").read_text(encoding="utf8"))
        next_bytes = next(stages, None)
        if next_bytes is None:
            assert result["timeline"][0]["event_id"] == "e1"
            raise KeyboardInterrupt
        assert ("error" in result) == (next_bytes == raw)
        journal.write_bytes(next_bytes)

    monkeypatch.setattr(agent_progress.time, "sleep", tick)
    monkeypatch.setattr(sys, "argv", ["progress", str(plan_path), str(journal), str(output), "--watch"])
    assert agent_progress.main() == 0
    stopped = json.loads((output / "progress.json").read_text(encoding="utf8"))
    assert stopped["monitor_state"] == "STOPPED"
    assert 'http-equiv="refresh"' not in (output / "index.html").read_text(encoding="utf8")
    monkeypatch.setattr(sys, "argv", ["progress", str(plan_path), str(journal), str(output)])
    with pytest.raises(FileExistsError):
        agent_progress.main()
    new_output = tmp_path / "restarted"
    monkeypatch.setattr(sys, "argv", ["progress", str(plan_path), str(journal), str(new_output)])
    assert agent_progress.main() == 0
    restarted = json.loads((new_output / "progress.json").read_text(encoding="utf8"))
    assert restarted["journal_sha256"] == stopped["journal_sha256"]
    assert restarted["timeline"] == stopped["timeline"]
    assert journal.read_bytes() == raw

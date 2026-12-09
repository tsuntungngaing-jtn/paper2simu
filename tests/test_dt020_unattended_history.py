"""DT-020 differential regression for the real ordinary Runtime queue.

Controlled model callback and durable Coordinator; no COMSOL license,
production authority, or strict native-time execution is simulated as field success.
"""
import json
from types import SimpleNamespace

import pytest

from server.coordination import Coordinator, initialize
from server.runtime import Runtime


@pytest.fixture
def local_history(tmp_path, monkeypatch):
    root = tmp_path.resolve() / "out"
    manifests = root / "job-manifests"
    manifests.mkdir(parents=True)
    db = tmp_path.resolve() / "coordinator.sqlite"
    initialize(db, "test-resource", roots=[root])
    for key, value in {
        "PAPER2SIMU_COORDINATION_DB": str(db),
        "PAPER2SIMU_RESOURCE_ID": "test-resource",
        "COMSOL_TOOL_ROLE": "operator",
        "COMSOL_MAX_ACTIVE_JOBS": "8",
        "COMSOL_MAX_SUBMISSIONS": "100",
        "COMSOL_SUBMISSION_WINDOW_SECONDS": "86400",
    }.items():
        monkeypatch.setenv(key, value)
    for key in ("PAPER2SIMU_RECONCILIATION_TRUST",
                "PAPER2SIMU_REQUIRE_CASE_CLOCK",
                "PAPER2SIMU_REQUIRE_A04_GATE",
                "PAPER2SIMU_LEGACY_ISOLATED_MIGRATION"):
        monkeypatch.delenv(key, raising=False)
    coordinator = Coordinator(db, "test-resource")
    request = dict(kind="study", model_name="m", study_name="std1")
    old = dict(job_id="old", operation_id="old-op", runtime_id="old-runtime",
               task_case_id="old-case", status="running", kind="study",
               events=[], request=request)
    claim = coordinator.reserve("old-op", dict(request=request, task_case_id="old-case",
        output_root=str(root), native_job_id="old"), "old-runtime", "shared_job")
    old["coordination_job_id"] = claim["job_id"]
    path = manifests / "old.json"
    path.write_text(json.dumps(old), encoding="utf-8")
    return root, coordinator, claim, path, old


def release_original(coordinator, claim, mode):
    if mode == "never_started":
        coordinator.release(claim["job_id"], claim["owner"], {"never_started": True})
    else:
        for phase in ("launching", "running"):
            coordinator.transition(claim["job_id"], claim["owner"], phase)
        coordinator.release(claim["job_id"], claim["owner"],
                            {"native_stopped": True, "evidence": "controlled original stop"})


def start_runtime(root, calls):
    runtime = Runtime(output_root=root)
    model = SimpleNamespace(solve=lambda study: calls.append(study), name=lambda: "m")
    runtime.manager = SimpleNamespace(is_connected=True, current_model="m",
                                      get_model=lambda _: model)
    return runtime


@pytest.mark.parametrize("mode", ["never_started", "terminal"])
def test_released_old_case_no_new_signature_or_history_rewrite(local_history, mode):
    root, c, claim, path, old = local_history
    if mode == "never_started":
        old["status"] = "queued"
        path.write_text(json.dumps(old), encoding="utf-8")
    release_original(c, claim, mode)
    raw = path.read_bytes()
    calls = []
    runtime = start_runtime(root, calls)
    try:
        assert runtime.job_status(operation_id="old-op")["status"] == "recovery_pending"
        outcome = runtime.submit_study("std1", "m", operation_id="new-op",
                                       task_case_id="new-case")
        assert outcome["success"], outcome
    finally:
        runtime.executor.shutdown()
    assert calls == ["std1"]
    assert runtime.job_status(operation_id="new-op")["status"] == "completed"
    assert path.read_bytes() == raw
    assert c.get(operation_id="old-op")["released"]
    assert c.get(operation_id="new-op")["released"]
    assert runtime.queue_status()["submission_budget"]["submissions"]["used"] == 2
    # A second Runtime restores both the old journal and completed new job.
    restarted = start_runtime(root, calls)
    try:
        original = restarted.job_status(operation_id="old-op")
        assert original["status"] == "recovery_pending"
        retry = restarted.submit_study("std1", "m", operation_id="old-op",
                                       task_case_id="old-case")
        assert retry["existing_job"] and retry["job_id"] == old["job_id"]
        assert calls == ["std1"]
    finally:
        restarted.executor.shutdown()


@pytest.mark.parametrize("variant", ["active", "same_case", "unknown_case",
                                    "wrong_owner", "wrong_request", "unlinked",
                                    "changed_after_restore"])
def test_unresolved_or_misbound_history_remains_held(local_history, variant):
    root, c, claim, path, old = local_history
    if variant != "active":
        release_original(c, claim, "terminal")
    next_case = "new-case"
    if variant == "same_case":
        next_case = "old-case"
    elif variant == "unknown_case":
        next_case = None
    elif variant == "wrong_owner":
        old["runtime_id"] = "different-runtime"
    elif variant == "wrong_request":
        old["request"] = dict(old["request"], study_name="other")
    elif variant == "unlinked":
        del old["coordination_job_id"]
    path.write_text(json.dumps(old), encoding="utf-8")
    calls = []
    runtime = start_runtime(root, calls)
    try:
        if variant == "changed_after_restore":
            old["request"] = dict(old["request"], study_name="other")
            path.write_text(json.dumps(old), encoding="utf-8")
        outcome = runtime.submit_study("std1", "m", operation_id="new-op",
                                       task_case_id=next_case)
        assert not outcome["success"], outcome
        assert outcome["error"] == "UNRESOLVED_RECOVERY_JOBS"
        assert c.get(operation_id="new-op") is None
        assert not calls
    finally:
        runtime.executor.shutdown()


def test_released_history_still_counts_against_original_cap(local_history, monkeypatch):
    root, c, claim, path, old = local_history
    release_original(c, claim, "terminal")
    monkeypatch.setenv("COMSOL_MAX_SUBMISSIONS", "1")
    calls = []
    runtime = start_runtime(root, calls)
    try:
        outcome = runtime.submit_study("std1", "m", operation_id="new-op",
                                       task_case_id="new-case")
        assert not outcome["success"]
        assert outcome["reason"] == "TOTAL_SUBMISSION_LIMIT_REACHED"
        assert c.get(operation_id="new-op") is None
        assert not calls
    finally:
        runtime.executor.shutdown()

@pytest.mark.parametrize("change", [{"task_case_id": "new-case"}, {"status": "completed"}, None])
def test_manifest_changed_between_projection_and_reservation(local_history, monkeypatch, change):
    from server import shared_guard

    root, coordinator, claim, path, old = local_history
    release_original(coordinator, claim, "terminal")
    calls = []
    runtime = start_runtime(root, calls)
    reserve = shared_guard.reserve

    def change_then_reserve(*args, **kwargs):
        if change is None:
            path.unlink()
        else:
            path.write_text(json.dumps(dict(old, **change)), encoding="utf-8")
        return reserve(*args, **kwargs)

    monkeypatch.setattr(shared_guard, "reserve", change_then_reserve)
    try:
        result = runtime.submit_study("std1", "m", operation_id="new-op", task_case_id="new-case")
        assert not result["success"], result
        assert coordinator.get(operation_id="new-op") is None
        assert calls == []
    finally:
        runtime.executor.shutdown()

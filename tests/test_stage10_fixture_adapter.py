"""Offline handoff checks; do not grant approval or launch any process."""
import ast
from pathlib import Path

import pytest

from server.coordination import Coordinator, initialize
from server.review_authority import content_digest

# The production release allowlist deliberately excludes the fixture adapter.
fixture_entry = pytest.importorskip("fixture_stage10.fixture_entry", exc_type=ModuleNotFoundError)


def test_path_cannot_leave_fixture_root(tmp_path):
    root = tmp_path / "fixture"
    root.mkdir()
    outside = tmp_path / "outside"
    outside.touch()
    with pytest.raises(ValueError, match="escapes root"):
        fixture_entry.local_path(root, outside)


def test_admission_rejects_absent_authority(tmp_path):
    with pytest.raises(ValueError, match="authority required"):
        fixture_entry.run_fixture({}, {}, None, tmp_path)


def test_real_coordinator_reservation_and_exact_replay(tmp_path):
    db = tmp_path / "test.db"
    resource = "fixture:handoff"
    initialize(db, resource)
    coordinator = Coordinator(db, resource)
    request = {"operation_id": "fixture:one", "resource_id": resource}
    first = coordinator.reserve(request["operation_id"], request, "test-owner", "fixture")
    replay = coordinator.reserve(request["operation_id"], request, "test-owner", "fixture")
    assert not first["existing"] and replay["existing"]
    assert first["job_id"] == replay["job_id"]
    claim = coordinator.get(job_id=first["job_id"])
    assert content_digest(claim["request"]) == content_digest(request)


def test_adapter_reuses_worker_without_replacing_native_factory():
    source = Path(fixture_entry.__file__).read_text(encoding="utf-8")
    tree = ast.parse(source)
    calls = [node for node in ast.walk(tree) if isinstance(node, ast.Call)
             and isinstance(node.func, ast.Name) and node.func.id == "supervise"]
    assert len(calls) == 1
    assert {kw.arg for kw in calls[0].keywords} == {
        "coordinator", "verifier", "command_factory",
    }
    assert fixture_entry.PAYLOAD == "import time; time.sleep(600)"

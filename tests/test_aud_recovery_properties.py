"""Regression tests for planner status and interpreter identity, with no native submission."""
import json
import shutil
import socket
import sys
from pathlib import Path
from unittest.mock import patch

import pytest

from server import pc10_native_policy
from server.execution_continuity import plan_continuity
from test_execution_continuity import baseline


@pytest.mark.parametrize("state", ["RUNNING", "UNKNOWN_RUNNING", "UNKNOWN_IDLE", "LOST_UNVERIFIED"])
def test_unsettled_original_job_never_becomes_candidate(state):
    request = baseline(operation="solve")
    request["original_job_state"] = state
    response = plan_continuity(request)
    assert response["status"] == "BLOCKED"
    assert response["reason"] == "ORIGINAL_JOB_UNRESOLVED"
    assert response["execution_performed"] is False
    request["original_job_state"] = "VERIFIED_TERMINAL_RELEASED"
    assert plan_continuity(request)["status"] == "CANDIDATE"


def test_registered_interpreter_path_matters_even_with_matching_bytes(tmp_path):
    """Run the real path check in isolation from Windows elevation and later resource checks."""
    executable = Path(sys.executable).resolve()
    other = tmp_path / executable.name
    shutil.copyfile(executable, other)
    config = {
        "administrator_sid": "test-principal",
        "host": socket.gethostname(),
        "audit_dir": str(tmp_path),
        "roots": [str(tmp_path / "outputs")],
        "coordination_db": str(tmp_path / "coord"),
        "production_clock": str(tmp_path / "clock"),
        "worker_python": str(other),
        "worker_python_sha256": pc10_native_policy.sha_file(executable),
        "source_sha256": "a" * 64,
        "resource_receipt": {},
    }
    (tmp_path / "outputs").mkdir()
    policy = tmp_path / "policy.json"
    policy.write_text(json.dumps(config), encoding="utf-8")
    with (
        patch.object(pc10_native_policy, "windows_admin", return_value={"sid": "test-principal"}),
        patch.object(pc10_native_policy, "validate_policy", side_effect=lambda data: data),
        patch.object(pc10_native_policy, "protected", side_effect=lambda path, sid: Path(path)),
        patch.object(pc10_native_policy, "source_digest", return_value=config["source_sha256"]),
        patch.object(pc10_native_policy, "read_ref", side_effect=ValueError("resource check reached")) as resource_check,
    ):
        with pytest.raises(pc10_native_policy.DeploymentMismatch, match="interpreter or loaded source"):
            pc10_native_policy.LocalPolicy(policy)
        resource_check.assert_not_called()
        config["worker_python"] = str(executable)
        policy.write_text(json.dumps(config), encoding="utf-8")
        with pytest.raises(ValueError, match="resource check reached"):
            pc10_native_policy.LocalPolicy(policy)
        resource_check.assert_called_once()

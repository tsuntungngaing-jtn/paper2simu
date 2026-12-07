"""Local metadata must stay reachable without weakening native admission."""
import asyncio
import time
from unittest.mock import Mock

import pytest

from server.main import create_server
from server.runtime import Runtime


@pytest.mark.parametrize("busy", [False, True])
def test_doctor_does_not_enter_coordinator_or_native_session(tmp_path, monkeypatch, busy):
    monkeypatch.setenv("COMSOL_TOOL_ROLE", "operator")
    monkeypatch.setenv("PAPER2SIMU_COORDINATION_DB", str(tmp_path / "missing.sqlite3"))
    monkeypatch.delenv("PAPER2SIMU_RESOURCE_ID", raising=False)
    runtime = Runtime(output_root=tmp_path / "out")
    try:
        mcp, _ = create_server(runtime)
        if busy:
            runtime.jobs["busy"] = {"job_id": "busy", "status": "running"}
        root = tmp_path / "local-install"
        (root / "applications").mkdir(parents=True)
        discovery = Mock(return_value=root)
        monkeypatch.setattr(runtime, "installation_root", discovery)
        call = Mock(side_effect=AssertionError("native runtime call must not run"))
        coord = Mock(side_effect=AssertionError("metadata must not open Coordinator"))
        monkeypatch.setattr(runtime, "call", call)
        monkeypatch.setattr("server.shared_guard.coordinator", coord)
        handler = mcp._tool_manager.get_tool("comsol_doctor").fn
        result = asyncio.run(handler())
        discovery.assert_called_once_with(use_session=False)
        call.assert_not_called()
        coord.assert_not_called()
        assert result["diagnostic_scope"] == "LOCAL_INSTALLATION_METADATA"
        assert result["coordination_configuration"]["isolated_state"] == "REQUIRED_MISSING"
        assert result["coordination_configuration"]["write_admission"] == "NOT_EVALUATED"
        assert result["native_session_verified"] is False
        assert result["license_checked"] is False
        assert not (tmp_path / "missing.sqlite3").exists()
    finally:
        runtime.executor.shutdown()


def test_partial_configuration_still_blocks_native_submission(tmp_path, monkeypatch):
    monkeypatch.setenv("COMSOL_TOOL_ROLE", "operator")
    monkeypatch.setenv("PAPER2SIMU_COORDINATION_DB", str(tmp_path / "missing.sqlite3"))
    monkeypatch.delenv("PAPER2SIMU_RESOURCE_ID", raising=False)
    monkeypatch.delenv("PAPER2SIMU_REQUIRE_A04_GATE", raising=False)
    runtime = Runtime(output_root=tmp_path / "out")
    try:
        called = Mock()
        assert asyncio.run(runtime.call(called))["status"] == "BLOCKED"
        called.assert_not_called()
        result = runtime.submit_isolated("model.mph", "std1", "op", time.time() + 60, "case", {})
        assert result["status"] == "BLOCKED"
        assert result["error"] == "COORDINATION_CONFIGURATION_REQUIRED"
        assert not (tmp_path / "missing.sqlite3").exists()
    finally:
        runtime.executor.shutdown()


def test_metadata_discovery_does_not_read_live_client(tmp_path, monkeypatch):
    import mph
    monkeypatch.setenv("COMSOL_VERSION", "6.4")
    monkeypatch.delenv("COMSOL_ROOT", raising=False)
    runtime = Runtime(output_root=tmp_path)
    try:
        class NoNativeSession:
            @property
            def is_connected(self):
                raise AssertionError("no live session access in local discovery")
        runtime.manager = NoNativeSession()
        backend = Mock(return_value={"root": str(tmp_path)})
        monkeypatch.setattr(mph.discovery, "backend", backend)
        assert runtime.installation_root(use_session=False) == tmp_path.resolve()
        backend.assert_called_once_with("6.4")
    finally:
        runtime.executor.shutdown()

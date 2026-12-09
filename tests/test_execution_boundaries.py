from unittest.mock import Mock

import pytest

from server import isolated_runtime, main


def test_expected_version_checked_before_renewal(tmp_path, monkeypatch, capsys):
    monkeypatch.setenv("COMSOL_OUTPUT_ROOT", str(tmp_path))
    with pytest.raises(SystemExit):
        main.main(["renew-window", "--expected-version", "incompatible-test-version"])
    assert "incompatible-test-version" in capsys.readouterr().err


def test_isolated_deadline_checks_per_solve_limit(monkeypatch):
    status = {"phase": "OPEN", "active": True, "new_work_cutoff_unix": 1000,
              "solve_limit_seconds": 100}
    clock = Mock()
    clock.return_value.status.return_value = status
    monkeypatch.setattr(isolated_runtime, "CaseClock", clock)
    monkeypatch.setattr(isolated_runtime.time, "time", lambda: 100)
    assert isolated_runtime.check_clock("unused", "case", 200) == status
    with pytest.raises(ValueError, match="CASE_OR_SOLVE_DEADLINE_EXCEEDED"):
        isolated_runtime.check_clock("unused", "case", 201)

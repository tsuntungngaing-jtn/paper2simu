"""Each coordinated writer delegates history interpretation to one shared contract."""
import ast
import inspect
import textwrap
from unittest.mock import Mock

import pytest

from server import pc10_native_entry, shared_guard
from server.native_execution_bridge import NativeExecutionBridge


@pytest.mark.parametrize("entry", [
    shared_guard.reserve,
    NativeExecutionBridge.reserve,
    pc10_native_entry.open_domain,
])
def test_coordinated_entry_delegates_history_interpretation(entry):
    tree = ast.parse(textwrap.dedent(inspect.getsource(entry)))
    called = {ast.unparse(call.func).removeprefix("shared_guard.")
              for call in ast.walk(tree) if isinstance(call, ast.Call)}
    assert "admit_history" in called
    assert called.isdisjoint({"legacy_receipts", "history_receipts", "check_history"})


def test_one_snapshot_supplies_history_check_and_budget(monkeypatch):
    runtime, coordinator, roots, jobs = object(), object(), [], []
    current_records = {}
    historical, legacy = Mock(return_value={}), Mock(return_value={})
    check = Mock()
    monkeypatch.setattr(shared_guard, "history_receipts", historical)
    monkeypatch.setattr(shared_guard, "legacy_receipts", legacy)
    monkeypatch.setattr(shared_guard, "check_history", check)

    receipts, migrations = shared_guard.admit_history(
        runtime, coordinator, roots, jobs, "operation", current_records=current_records)
    historical.assert_called_once_with(runtime, coordinator, roots)
    legacy.assert_called_once_with(runtime, coordinator, roots)
    check.assert_called_once_with(roots, jobs, "operation", receipts, migrations,
                                  current_records=current_records)
    assert receipts is historical.return_value
    assert migrations is legacy.return_value

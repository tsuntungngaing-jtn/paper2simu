"""Workflow publication is atomic for durable and in-process readers."""
import pytest

from server.workflow_state import WorkflowStore


@pytest.mark.parametrize("operation", ["create", "save", "transition", "force_state"])
def test_replace_failure_preserves_last_snapshot(tmp_path, monkeypatch, operation):
    store = WorkflowStore(tmp_path)
    original = store.create("original")

    def fail_replace(*args):
        raise OSError("injected replace failure")

    with monkeypatch.context() as fault:
        fault.setattr("server.workflow_state.os.replace", fail_replace)
        with pytest.raises(OSError, match="injected"):
            if operation == "create":
                store.create("new")
            elif operation == "save":
                draft = store.get("original")
                draft["last_failure"] = "new"
                store.save(draft)
            else:
                getattr(store, operation)("original", "BLOCKED")

    assert store.get("original") == WorkflowStore(tmp_path).get("original") == original
    with pytest.raises(KeyError):
        store.get("new")
    assert store.create("new")["workflow_state"] == "NEW"


def test_nested_drafts_change_only_on_explicit_save(tmp_path):
    store = WorkflowStore(tmp_path)
    created = store.create("case")
    created["budgets"]["solve_count"] = 1
    assert store.get("case")["budgets"]["solve_count"] == 0
    draft = store.get("case")
    draft["budgets"]["solve_count"] = 2
    assert store.get("case")["budgets"]["solve_count"] == 0
    store.save(draft)
    draft["budgets"]["solve_count"] = 3
    assert store.get("case") == WorkflowStore(tmp_path).get("case")
    assert store.get("case")["budgets"]["solve_count"] == 2

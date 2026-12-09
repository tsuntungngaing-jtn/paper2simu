from unittest.mock import patch

import pytest

from server.decisions import DecisionGate
from server.orchestrator import ClosedLoopController


SPEC = {"current_task": "solve", "missing_information": [{
    "quantity_id": "viscosity", "description": "fluid viscosity", "affects": ["solve"],
}]}


def test_failed_decision_publication_keeps_evidence_and_admission_consistent(tmp_path):
    workflow = ClosedLoopController(tmp_path)
    before = workflow.start("fluid", SPEC)
    decision = before["pending_decisions"][0]["decision_id"]
    with patch("server.workflow_state.os.replace", side_effect=OSError("disk write failed")):
        with pytest.raises(OSError):
            workflow.resolve_decision("fluid", decision, "supply_value", value=1, unit="Pa s")
    for view in (workflow, ClosedLoopController(tmp_path)):
        assert view.state("fluid") == before
        assert not view.admit("fluid", "solve")["success"]
        assert view.evidence("fluid") == []
    workflow.resolve_decision("fluid", decision, "supply_value", value=1, unit="Pa s")
    restored = ClosedLoopController(tmp_path)
    assert restored.state("fluid")["workflow_state"] == "SPEC_COMPILATION"
    assert len(restored.evidence("fluid")) == 1
    assert restored.resume("fluid", SPEC)["budgets"]["user_question_count"] == 1


def test_decision_component_failure_and_reassignment(tmp_path):
    class Unavailable:
        def evaluate_missing(self, **kwargs):
            raise RuntimeError("decision component unavailable")

    with pytest.raises(RuntimeError, match="component unavailable"):
        ClosedLoopController(tmp_path, decision_gate=Unavailable()).start("fluid", SPEC)
    assert not (tmp_path / "fluid.json").exists()

    class Reassigned(DecisionGate):
        def evaluate_missing(self, **kwargs):
            return dict(super().evaluate_missing(**kwargs), assigned_to="A03")

    flow = ClosedLoopController(tmp_path, decision_gate=Reassigned())
    case = flow.start("fluid", SPEC)
    assert case["pending_decisions"][0]["assigned_to"] == "A03"
    assert not flow.admit("fluid", "solve")["success"]
    assert case["budgets"]["solve_count"] == 0

def test_case_restore_rejects_filename_identity_drift(tmp_path):
    flow = ClosedLoopController(tmp_path)
    flow.start("original", {})
    (tmp_path / "original.json").rename(tmp_path / "different.json")
    with pytest.raises(ValueError, match="identity"):
        ClosedLoopController(tmp_path)

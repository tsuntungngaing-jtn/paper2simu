"""Keep vacuous progress distinct from useful execution."""
from scripts.verification_state import explore, progress_coverage


def test_progress_counterexamples_and_positive_witnesses():
    coverage = progress_coverage()
    assert coverage["ready_departure_without_submission"] == "WITNESS_OBSERVED"
    assert coverage["running_departure_without_completion"] == "WITNESS_OBSERVED"
    assert coverage["useful_submission_completion_path"] == "ABSTRACT_WITNESS_OBSERVED"
    assert coverage["disconnect_recovery_completion_path"] == "ABSTRACT_WITNESS_OBSERVED"
    assert coverage["universal_submission_completion_liveness"] == "NOT_PROVEN"
    assert coverage["native_execution"] == "NOT_RUN"
    assert explore()["progress_coverage"] == coverage

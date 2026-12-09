from server.evidence import EvidenceLedger
from server.acceptance_contract import compare_observations, validate_acceptance


def test_evidence_projection_cannot_mutate_source_or_revision():
    ledger = EvidenceLedger()
    vector = [2.0, 3.0]
    rec = ledger.add(quantity_id="velocity", value=vector, unit="m/s",
                     origin="reported", certainty="explicit", source_type="paper")
    vector[0] = 99
    rec["candidate_values"].clear()
    read = ledger.get(rec["evidence_id"])
    assert read["value"] == [2, 3] and read["candidate_values"]
    ledger.conflicts("velocity")["candidate_values"][0]["value"].append(4)
    assert ledger.get(rec["evidence_id"])["value"] == [2, 3]


def test_pure_acceptance_replays_different_contracts_on_same_observation():
    observed = {"T": {"value": 115, "unit": "K"}}
    for tolerance, expected in ((0.15, "FAIL"), (0.16, "PASS")):
        spec = {"criteria": [{"id": "T", "unit": "K", "metric": "relative_error",
                              "reference": 100, "tolerance": tolerance}]}
        validate_acceptance(spec)
        checks, status = compare_observations(spec, observed, "COMPLETED")
        assert checks[0]["error"] == 0.15 and status == expected
        assert compare_observations(spec, observed, "FAIL")[1] == "BLOCKED"


def test_duplicate_evidence_replay_requires_identical_original():
    import pytest

    ledger = EvidenceLedger()
    row = ledger.add(quantity_id="T", value=300, unit="K", origin="reported",
                     certainty="explicit", source_type="paper")
    assert EvidenceLedger.from_records([row, row]).all() == [row]
    with pytest.raises(ValueError, match="Conflicting evidence records"):
        EvidenceLedger.from_records([row, dict(row, value=301)])

"""Sanitized EA incident shape; offline diagnostics, no commercial solver."""
import copy
import json
import tempfile
import unittest
from pathlib import Path

from server.pc10_preflight import inspect_draft, legacy_fields, read_copy, contract_report, _file_sha256


def draft():
    return dict(schema="pc10-native-policy/1", execution_profile="BASELINE_SINGLE_WRITER",
                execution_mode="UNATTENDED", strict_required=False,
                review_requirement="ADVISORY", human_hold=False, independent_veto=False,
                resource_receipt=None, resource_id=None, executor_id=None, endpoint_id=None,
                coordination_db=None, production_clock=None, audit_dir=None,
                clock_contract={"case_id": None, "history": None},
                production={"case_id": None}, enrollment="FIRST", clock_enrollment="FIRST",
                submission_window_expires_ns=1)


class ReadOnlyDiagnostic(unittest.TestCase):
    def test_aggregate_incident_no_admin_or_mutation(self):
        p = draft()
        original = copy.deepcopy(p)
        result = inspect_draft(p, now_ns=2, strict_runtime=None)
        self.assertEqual(p, original)
        self.assertEqual(len(result["bindings"]), 13)
        self.assertEqual(result["enrollment"], "UNKNOWN")
        self.assertEqual(result["clock_balance"], "UNVERIFIED")
        self.assertFalse(result["native_execution_authorized"])
        self.assertEqual(result["production"], "NOT_RUN")

    def test_comparison_never_changes_profile(self):
        p = draft()
        contract = dict(p, execution_profile="STRICT_MULTI_AGENT", strict_required=True,
                        review_requirement="INDEPENDENT_REQUIRED")
        report = contract_report(p, contract, strict_runtime=True)
        conflicts = {r["field"] for r in report["issues"]
                     if r["code"] == "CONTRACT_DECLARATION_CONFLICT"}
        self.assertEqual(conflicts, {"execution_profile", "strict_required", "review_requirement"})
        self.assertEqual(report["contract_authority"], "UNVERIFIED")
        self.assertEqual(p["execution_profile"], "BASELINE_SINGLE_WRITER")

    def test_null_numeric_and_boolean_declarations_not_authority(self):
        p = draft()
        p["strict_required"] = 0
        p["submission_window_expires_ns"] = True
        r = inspect_draft(p, now_ns=0)
        self.assertFalse(r["contract"]["baseline_shape"])
        self.assertEqual(r["bindings"][-1]["status"], "EXPIRED_OR_INVALID")

    def test_nonempty_or_empty_history_not_verified(self):
        for history in ([], [{"unverified": True}]):
            p = draft()
            p["clock_contract"] = {"case_id": "case-original", "history": history}
            p["production"] = {"case_id": "different"}
            r = inspect_draft(p, now_ns=0)
            self.assertTrue(r["case_identity_conflict"])
            self.assertEqual(r["clock_balance"], "UNVERIFIED")
            self.assertEqual(r["enrollment"], "UNKNOWN")

    def test_legacy_failed_is_not_released_or_first(self):
        r = legacy_fields({"status": "failed", "job_id": "old"})
        self.assertEqual(r["historical_disposition"], "UNKNOWN")
        self.assertEqual(r["native_time"], "UNVERIFIED")
        self.assertEqual(r["enrollment"], "UNKNOWN")
        self.assertFalse(r["native_execution_authorized"])
        self.assertEqual(next(x for x in r["fields"] if x["field"] == "operation_id")["status"],
                         "NOT_OBSERVED")

    def test_file_fingerprint_matches_bytes(self):
        import hashlib
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp) / "candidate"
            p.write_bytes(b"candidate bytes")
            self.assertEqual(_file_sha256(p), hashlib.sha256(b"candidate bytes").hexdigest())

    def test_read_only_bytes(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "draft.json"
            raw = json.dumps(draft()).encode()
            path.write_bytes(raw)
            obj, sha = read_copy(path)
            inspect_draft(obj, now_ns=0)
            self.assertEqual(path.read_bytes(), raw)
            self.assertEqual(len(sha), 64)

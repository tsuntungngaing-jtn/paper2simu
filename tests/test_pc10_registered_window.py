"""DT-020 controlled recovery tests, not Windows ACL or native solver evidence."""
import contextlib
import copy
import io
import json
from pathlib import Path
import tempfile
import time
import unittest
from unittest.mock import patch

from server import pc10_enrollment as enrollment
from server import pc10_native_entry as entry
from server import pc10_native_policy as native


class RegisteredWindow(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.policy = native.LocalPolicy.__new__(native.LocalPolicy)
        self.policy.sid = "test-admin"
        self.policy.sha = "a" * 64
        self.policy.audit = self.root
        self.policy.data = {"schema": "pc10-native-policy/1", "administrator_sid": "test-admin",
                            "submission_window_expires_ns": time.time_ns() - 1000000,
                            "clock_contract": {"case_id": "P044", "budget_seconds": 14400},
                            "historical_submission_count": 0, "counted_job_ids": [],
                            "max_submissions": 1, "resource_id": "original"}
        self.policy.recheck = lambda: None
        self.original = copy.deepcopy(self.policy.data)
        self.observation = self.root / "authority-evidence.json"
        self.observation.write_text('{"controlled": true}')
        for module, name, value in (
                (native, "protected", lambda p, sid: Path(p)),
                (enrollment, "protected", lambda p, sid: Path(p)),
                (native, "windows_admin", lambda: {"sid": "test-admin"})):
            mock = patch.object(module, name, side_effect=value)
            mock.start()
            self.addCleanup(mock.stop)

    def receipt(self, previous, expiry, *, scope=None, name="receipt.json"):
        path = self.root / name
        path.write_text(json.dumps({
            "schema": "pc10-submission-window/1",
            "scope_sha256": scope or enrollment.window_scope(self.policy.data),
            "previous_expires_ns": previous, "expires_ns": expiry,
            "authorized_at_ns": time.time_ns() - 100,
            "observations": [{"path": str(self.observation),
                              "sha256": native.sha_file(self.observation)}]}))
        return path

    def test_expired_blocks_then_actual_attachment_allows_submission(self):
        with self.assertRaisesRegex(PermissionError, "SUBMISSION_WINDOW_EXPIRED"):
            self.policy.check_submission([])
        expiry = time.time_ns() + 10**12
        result = native.attach_window(self.policy,
            self.receipt(self.original["submission_window_expires_ns"], expiry))
        self.assertEqual(self.policy.effective_submission_window_ns(), expiry)
        self.assertFalse(result["native_execution_authorized"])
        self.assertEqual(self.policy.check_submission([]), 0)
        self.assertEqual(self.policy.data, self.original)
        self.assertEqual(self.policy.sha, "a" * 64)
        with self.assertRaisesRegex(PermissionError, "TOTAL_SUBMISSION_LIMIT_REACHED"):
            self.policy.check_submission([{"job_id":"original-job","kind":"native_solve"}])

    def test_explicit_task_lifetime_no_second_window_or_renewal(self):
        from server.review_authority import content_digest
        self.policy.data.update(submission_window_expires_ns=None,
                                authorization_expires_ns=None, host="host", roots=["root"])
        scope=dict(schema="current-resource-admission/task/1", resource_id="original",
                   host="host", roots=["root"], authorization_expires_ns=None)
        self.policy.receipt=dict(current_admission=scope, enrollment_binding={
            "case_id":"P044","clock_contract_sha256":content_digest(self.policy.data["clock_contract"])})
        self.assertIsNone(self.policy.effective_submission_window_ns())
        self.assertEqual(self.policy.check_submission([]),0)
        with self.assertRaisesRegex(PermissionError,"TOTAL_SUBMISSION_LIMIT_REACHED"):
            self.policy.check_submission([{"job_id":"original-job","kind":"native_solve"}])
        with self.assertRaisesRegex(PermissionError,"no separate window"):
            native.attach_window(self.policy,self.observation)
        scope["authorization_expires_ns"]=1
        with self.assertRaisesRegex(PermissionError,"task lifetime disposition conflicts"):
            self.policy.check_submission([])
        self.policy.data["authorization_expires_ns"]=1
        with self.assertRaisesRegex(PermissionError,"SUBMISSION_WINDOW_EXPIRED"):
            self.policy.check_submission([])

    def test_chain_and_tampering(self):
        first = time.time_ns() + 10**12
        native.attach_window(self.policy, self.receipt(self.original["submission_window_expires_ns"], first))
        second = first + 10**12
        later = self.receipt(first, second, name="second.json")
        native.attach_window(self.policy, later)
        self.assertEqual(self.policy.effective_submission_window_ns(), second)
        with patch.object(native.time, "time_ns", return_value=first+1):
            self.assertEqual(self.policy.effective_submission_window_ns(), second)
        later.write_text("{}")
        with self.assertRaises(PermissionError):
            self.policy.check_submission([])

    def test_wrong_scope_and_unauthorized_administrator_denied(self):
        previous = self.original["submission_window_expires_ns"]
        expiry = time.time_ns() + 10**12
        wrong = self.receipt(previous, expiry, scope="c"*64)
        with self.assertRaises(PermissionError):
            native.attach_window(self.policy, wrong)
        right = self.receipt(previous, expiry)
        with patch.object(native, "windows_admin", return_value={"sid":"other"}):
            with self.assertRaises(PermissionError):
                native.attach_window(self.policy, right)
        self.assertEqual(self.policy.effective_submission_window_ns(), previous)

    def test_stale_receipt_and_fixture_grant_denied(self):
        previous = self.original["submission_window_expires_ns"]
        expiry = time.time_ns() + 10**12
        r = self.receipt(previous, expiry)
        native.attach_window(self.policy, r)
        with self.assertRaises(PermissionError):
            native.attach_window(self.policy, r)
        self.policy.data["schema"] = native.FIXTURE_SCHEMA
        with self.assertRaises(PermissionError):
            native.attach_window(self.policy, r)


class OrdinaryIdentity(unittest.TestCase):
    def test_non_elevated_identity_does_not_open_policy_or_domain(self):
        host = {"pid": 1, "sid": "ordinary", "birth_ns": 1,
                "elevated": False, "administrator": False}
        with patch.object(native, "windows_identity", return_value=host), \
                patch.object(native, "deployment_identity", return_value={"source_sha256":"a"*64}), \
                patch.object(entry, "LocalPolicy") as load, \
                patch.object(entry, "open_domain") as domain, \
                patch("sys.argv", ["pc10_native_entry", "identity", "--policy", "not-readable"]), \
                contextlib.redirect_stdout(io.StringIO()) as out:
            entry.main()
        load.assert_not_called()
        domain.assert_not_called()
        result = json.loads(out.getvalue())
        self.assertFalse(result["native_execution_authorized"])
        self.assertEqual(result["policy"]["status"], "NOT_INSPECTED_REQUIRES_ADMIN")


if __name__ == "__main__":
    unittest.main()

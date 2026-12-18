"""Exercise the read side of atomic Windows handoffs without a solver."""
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from server import fluent_round as fr
from server import case_revision, improve_case


class Handoff(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)

    def test_worker_transient(self):
        for name in ("release", "settled", "observed"):
            with self.subTest(name=name):
                path = self.root / (name + ".json")
                fr.publish(path, {"operation_id": "original"})
                payload = path.read_bytes()
                with patch.object(Path, "read_bytes", side_effect=[PermissionError(), payload]) as reads:
                    self.assertEqual(fr.wait_for(path), {"operation_id": "original"})
                    self.assertEqual(reads.call_count, 2)

    def test_bad_data_never_retried(self):
        path = self.root / "release.json"
        path.write_bytes(b"{}")
        with patch.object(Path, "read_bytes", side_effect=[b"{", b"{}"]) as reads:
            with self.assertRaises(json.JSONDecodeError):
                fr.wait_for(path)
            self.assertEqual(reads.call_count, 1)

    def test_persistent(self):
        path = self.root / "release.json"
        fr.publish(path, {"operation_id": "original"})
        with patch.object(Path, "read_bytes", side_effect=PermissionError("busy")) as reads:
            with self.assertRaisesRegex(PermissionError, "busy"):
                fr.wait_for(path)
            self.assertEqual(reads.call_count, 6)

    def test_live_readback_still_checks_membership(self):
        class Job:
            pid = 12

            def member_pids(self):
                return [12, 13]

        with patch.object(fr, "read", side_effect=[PermissionError(), {"pid": 99}]):
            with self.assertRaisesRegex(ValueError, "unverified independent"):
                fr.observe_reopen(Job(), self.root, 13)

    def test_failure_survives_cleanup(self):
        row = dict(state="FAILED", solver="fluent", folder=str(self.root),
                   exit_code=1, active_at_close=0, first_submit_ns=1,
                   deadline_ns=14400*10**9+1, input_sha256="fixture")
        fr.publish(self.root / "release.json", {})
        log = self.root / "solve-error.log"
        log.write_text("PermissionError: release.json")
        row["failure"] = case_revision._failure_evidence(row, RuntimeError("worker incomplete"))
        log.unlink()
        trial, state = improve_case.assess({"metrics": {}}, row, {})
        self.assertEqual(state, "NATIVE_REVIEW")
        self.assertEqual(trial["failure"]["last_receipt"], "release")
        self.assertIn("PermissionError", trial["failure"]["worker_errors"]["solve"])
        self.assertEqual(trial["failure"]["active_at_close"], 0)

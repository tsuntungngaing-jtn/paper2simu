"""Controlled clock recovery tests. No native process is launched."""
import tempfile
import unittest
from pathlib import Path

from server.native_solve_accounting import NS
from server.persistent_native_clock import PersistentNativeClock
from server.review_authority import ReviewAuthority


class TerminalSettlementTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.path = (Path(directory.name) / "clock.sqlite").resolve()
        self.digest = "a" * 64
        self.authority = ReviewAuthority(self.digest, self.digest, lambda kind, payload: True)
        self.clock = self.reopen()
        self.clock.initialize(dict(resource_id="res", case_id="case", budget_seconds=10,
                                   contract_sha256=self.digest, coordinator_identity="coord", history=[]))
        self.clock.append("reserve", dict(self.event(1), provider="fixture", claim_id="job",
                                          owner="actor", resource_id="res", case_id="case",
                                          grant_sha256=self.digest))
        self.clock.append("start", self.event(2))

    def reopen(self):
        return PersistentNativeClock(self.path, self.authority, now_ns=lambda: 20*NS)

    def event(self, second):
        return dict(operation_id="op", native_run_id="run", at_ns=second*NS,
                    evidence_sha256=self.digest)

    def test_rejected_exit_preserves_unsettled_interval(self):
        with self.assertRaises(ValueError):
            self.clock.settle_terminal(self.event(8), self.event(7))
        restored = self.reopen()
        self.assertIsNone(restored.status()["remaining_settled_ns"])
        self.assertNotIn("end", restored.attempt("op")[1])
        self.assertFalse(restored.status()["can_reserve"])

    def test_observed_end_survives_replay_saving_excluded(self):
        self.clock.append("end", self.event(8))
        for _ in range(2):
            state = self.reopen().settle_terminal(self.event(8), self.event(13))
            self.assertEqual(state["verified_elapsed_ns"], 6*NS)
            self.assertEqual(state["remaining_settled_ns"], 4*NS)

    def test_mismatched_run_does_not_settle(self):
        with self.assertRaises(ValueError):
            self.clock.settle_terminal(dict(self.event(8), call_start_ns=NS), self.event(13))
        self.assertIsNone(self.reopen().status()["remaining_settled_ns"])
        with self.assertRaises(ValueError):
            self.clock.settle_terminal(self.event(8), dict(self.event(13), native_run_id="another-run"))
        self.assertIsNone(self.clock.status()["remaining_settled_ns"])

    def test_measured_solver_entry_survives_restart_and_identical_replay(self):
        end = dict(self.event(8), call_start_ns=5*NS)
        for _ in range(2):
            state = self.reopen().settle_terminal(end, self.event(13))
            self.assertEqual(state["verified_elapsed_ns"], 3*NS)
            self.assertEqual(state["remaining_settled_ns"], 7*NS)

    def test_monotonic_worker_duration_survives_wall_clock_adjustment(self):
        end = dict(self.event(8), call_start_ns=5*NS, elapsed_mono_ns=6*NS)
        for _ in range(2):
            state = self.reopen().settle_terminal(end, self.event(13))
            self.assertEqual(state["verified_elapsed_ns"], 6*NS)
            self.assertEqual(state["remaining_settled_ns"], 4*NS)

    def test_unobserved_end_never_inferred_from_exit(self):
        with self.assertRaises(ValueError):
            self.clock.settle_terminal(None, self.event(13))
        self.assertEqual(self.clock.status()["pending_operations"], ["op"])

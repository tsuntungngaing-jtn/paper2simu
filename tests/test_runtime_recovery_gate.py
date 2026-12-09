"""Regression for actual queue entry point, no native COMSOL needed."""
import os
import json
from pathlib import Path
import tempfile
import unittest
from concurrent.futures import Future
from unittest.mock import patch
from server.runtime import Runtime
from server.case_clock import CaseClock
from server.coordination import Coordinator, initialize

class RuntimeRecoveryGateTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root=Path(self.temp.name)
        self.r=Runtime(output_root=self.root)
        self.addCleanup(self.r.executor.shutdown)
    def job(self):
        return {"job_id":"new","status":"queued","operation_id":"new-op",
                "request":{"kind":"study"},"task_case_id":"case"}
    def test_unresolved_blocks_new_submission(self):
        self.r.jobs["prior"]={"job_id":"prior","status":"recovery_pending"}
        self.assertEqual(self.r._queue_job(self.job(),lambda:None)["error"],"UNRESOLVED_RECOVERY_JOBS")
        self.assertNotIn("new",self.r.jobs)
    def test_unreadable_journal_blocks_even_without_operation_id(self):
        self.r.journal_errors.append({"error":"bad manifest"})
        j=self.job();j["operation_id"]=None
        self.assertEqual(self.r._queue_job(j,lambda:None)["error"],"OPERATION_JOURNAL_UNCERTAIN")
    def test_original_receipt_still_available(self):
        j=self.job();self.r.jobs["new"]=dict(j,status="recovery_pending")
        self.r.operations["new-op"]="new"
        self.assertTrue(self.r._queue_job(j,lambda:None)["existing_job"])
    def test_required_clock_missing(self):
        self.r.case_clock_required=True
        self.assertEqual(self.r._queue_job(self.job(),lambda:None)["error"],"CASE_CLOCK_UNAVAILABLE")
    def test_closed_clock_blocks(self):
        c=CaseClock(self.r.case_clock_path)
        c.start("case",14400,1800,9000,900,False);c.close("case","TASK_COMPLETE")
        self.assertEqual(self.r._queue_job(self.job(),lambda:None)["error"],"CASE_CLOCK_EXIT")
    def test_hard_clock_cannot_be_bypassed_by_flag(self):
        CaseClock(self.r.case_clock_path).start("case",14400,1800,9000,900,True)
        self.assertEqual(self.r._queue_job(self.job(),lambda:None)["error"],"HARD_DEADLINE_UNSUPPORTED")
    def test_case_id_required(self):
        CaseClock(self.r.case_clock_path).start("case",14400,1800,9000,900,False)
        j=self.job();j["task_case_id"]=None
        self.assertEqual(self.r._queue_job(j,lambda:None)["error"],"CASE_CLOCK_ID_MISMATCH")
    def coordinated(self):
        root = self.root.resolve()
        path = root / "coordination.sqlite"
        initialize(path, "test-solver", roots=[root])
        env = patch.dict(os.environ, {
            "PAPER2SIMU_COORDINATION_DB": str(path),
            "PAPER2SIMU_RESOURCE_ID": "test-solver",
            "PAPER2SIMU_RECONCILIATION_TRUST": "",
            "PAPER2SIMU_LEGACY_ISOLATED_MIGRATION": "0",
            "PAPER2SIMU_REQUIRE_A04_GATE": "0",
            "COMSOL_TOOL_ROLE": "operator",
        })
        env.start()
        self.addCleanup(env.stop)
        return root, Coordinator(path, "test-solver")

    def test_manifest_failure_releases_only_prelaunch_claim(self):
        root, c = self.coordinated()
        r = Runtime(output_root=root)
        self.addCleanup(r.executor.shutdown)
        with patch.object(r, "_persist", side_effect=OSError("injected disk failure")):
            result = r._queue_job(self.job(), lambda: self.fail("native called"))
        self.assertEqual(result["error"], "JOB_JOURNAL_WRITE_FAILED")
        self.assertIsNone(result["claim_release_error"])
        original = c.get(operation_id="new-op")
        self.assertTrue(original["released"])
        self.assertEqual(original["state"], "reserved")
        self.assertTrue(original["proof"]["never_started"])
        self.assertFalse(r.futures)
        self.assertTrue(c.reserve("next", {}, "next-owner", "shared_call"))

    def test_released_queued_history_recovers_without_rewriting_original(self):
        root, c = self.coordinated()
        j = self.job()
        request = {"request": j["request"], "task_case_id": j["task_case_id"],
                   "output_root": str(root), "native_job_id": j["job_id"]}
        claim = c.reserve(j["operation_id"], request, "old-runtime", "shared_job")
        j.update(runtime_id="old-runtime", coordination_job_id=claim["job_id"])
        directory = root / "job-manifests"
        directory.mkdir()
        manifest = directory / "new.json"
        manifest.write_text(json.dumps(j), encoding="utf-8")
        original = manifest.read_bytes()
        pending = Runtime(output_root=root)
        self.addCleanup(pending.executor.shutdown)
        self.assertEqual(pending.jobs["new"]["status"], "recovery_pending")
        c.release(claim["job_id"], "old-runtime", {"never_started": True})
        for _ in range(2):
            restored = Runtime(output_root=root)
            self.addCleanup(restored.executor.shutdown)
            self.assertEqual(restored.jobs["new"]["status"], "cancelled")
            self.assertEqual(restored.jobs["new"]["recovery_state"], "VERIFIED_NEVER_STARTED")
            self.assertEqual(manifest.read_bytes(), original)
        with patch.dict(os.environ, {"PAPER2SIMU_RECONCILIATION_TRUST": "strict-policy"}):
            strict = Runtime(output_root=root)
            self.addCleanup(strict.executor.shutdown)
            self.assertEqual(strict.jobs["new"]["status"], "recovery_pending")

    def test_misbound_prelaunch_release_does_not_clear_recovery(self):
        root, c = self.coordinated()
        j = self.job()
        claim = c.reserve(j["operation_id"], {
            "request": j["request"], "task_case_id": j["task_case_id"],
            "output_root": str(root), "native_job_id": "different-job"},
            "old-runtime", "shared_job")
        c.release(claim["job_id"], "old-runtime", {"never_started": True})
        j.update(runtime_id="old-runtime", coordination_job_id=claim["job_id"])
        directory = root / "job-manifests"
        directory.mkdir()
        (directory / "new.json").write_text(json.dumps(j), encoding="utf-8")
        r = Runtime(output_root=root)
        self.addCleanup(r.executor.shutdown)
        self.assertEqual(r.jobs["new"]["status"], "recovery_pending")

    def test_executor_rejection_releases_original_reservation(self):
        root, c = self.coordinated()
        r = Runtime(output_root=root)
        self.addCleanup(r.executor.shutdown)
        with patch.object(r.executor, "submit", side_effect=RuntimeError("executor closed")):
            result = r._queue_job(dict(self.job(), runtime_id=r.runtime_id), lambda: self.fail("native called"))
        self.assertEqual(result["error"], "JOB_SCHEDULING_FAILED")
        self.assertIsNone(result["claim_release_error"])
        row = c.get(operation_id="new-op")
        self.assertTrue(row["released"])
        self.assertTrue(row["proof"]["never_started"])
        self.assertEqual(json.loads((root/"job-manifests/new.json").read_text())["status"], "failed")
        for observer in (r, Runtime(output_root=root)):
            if observer is not r:
                self.addCleanup(observer.executor.shutdown)
            view=observer.job_status("new")
            self.assertEqual(view["status"],"failed")
            self.assertEqual(view["native_lifecycle"],"NOT_STARTED")
            self.assertFalse(view["resource_retained"])
        self.assertTrue(c.reserve("next", {}, "next-owner", "shared_call"))

    def test_rejected_submit_after_enqueue_cannot_enter_native(self):
        root, c = self.coordinated()
        r = Runtime(output_root=root)
        self.addCleanup(r.executor.shutdown)
        callbacks = []
        native = []
        def enqueue_then_fail(fn):
            callbacks.append(fn)
            raise RuntimeError("thread start failed after enqueue")
        with patch.object(r.executor, "submit", side_effect=enqueue_then_fail):
            result = r._queue_job(self.job(), lambda: native.append("unexpected"))
        self.assertEqual(result["error"], "JOB_SCHEDULING_FAILED")
        self.assertTrue(c.get(operation_id="new-op")["released"])
        self.assertEqual(len(callbacks), 1)
        callbacks[0]()
        self.assertEqual(native, [])
        self.assertTrue(c.reserve("next", {}, "next-owner", "shared_call"))

    def test_cancel_retries_transient_manifest_error(self):
        root, c = self.coordinated()
        r = Runtime(output_root=root)
        self.addCleanup(r.executor.shutdown)
        f = Future()
        with patch.object(r.executor, "submit", return_value=f):
            self.assertTrue(r._queue_job(dict(self.job(), runtime_id=r.runtime_id),
                                         lambda: self.fail("native called"))["success"])
        persist = r._persist
        failures = []
        def flaky(jid):
            if not failures:
                failures.append(jid)
                raise OSError("transient write failure")
            persist(jid)
        with patch.object(r, "_persist", side_effect=flaky):
            result = r.cancel_job("new")
        self.assertEqual(result["status"], "cancelled")
        self.assertEqual(failures, ["new"])
        self.assertIsNone(result.get("persistence_error"))
        self.assertTrue(c.get(operation_id="new-op")["released"])
        self.assertEqual(json.loads((root/"job-manifests/new.json").read_text())["status"], "cancelled")
        self.assertTrue(c.reserve("next", {}, "next-owner", "shared_call"))

if __name__=="__main__": unittest.main()

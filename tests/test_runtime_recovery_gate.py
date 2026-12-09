"""Regression for actual queue entry point, no native COMSOL needed."""
import os
import json
import subprocess
import sys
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

    def test_invalid_peer_history_returns_structured_veto_without_claim(self):
        root, coordinator = self.coordinated()
        runtime = Runtime(output_root=root)
        self.addCleanup(runtime.executor.shutdown)
        for index, (relative_path, contents) in enumerate([
            ("job-manifests/old.json", []),
            ("job-manifests/old.json", {"job_id": "old", "operation_id": [0]}),
            ("isolated-jobs/old/request.json", None),
            ("isolated-jobs/old/request.json", {"job_id": []}),
        ]):
            with self.subTest(relative_path=relative_path, contents=contents):
                peer = root / f"peer-{index}"
                peer.mkdir()
                coordinator.register_root(peer)
                path = peer / relative_path
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text(json.dumps(contents), encoding="utf-8")
                try:
                    result = runtime._queue_job(self.job(), lambda: self.fail("unexpected native entry"))
                finally:
                    self.assertEqual(json.loads(path.read_bytes()), contents)
                    path.unlink()
                    path.parent.rmdir()
                self.assertEqual(result["status"], "BLOCKED")
                self.assertIn("HISTORY_UNRESOLVED", result["error"])
                expected_path = path.parent if path.name == "request.json" else path
                self.assertEqual(Path(result["error"].split(": ", 1)[1]), expected_path)
                self.assertIsNone(coordinator.get(operation_id="new-op"))
    def test_required_clock_missing(self):
        self.r.case_clock_required=True
        self.assertEqual(self.r._queue_job(self.job(),lambda:None)["error"],"CASE_CLOCK_UNAVAILABLE")

    def test_invalid_local_claim_identity_is_reported_at_restore(self):
        path = self.root / "job-manifests" / "old.json"
        path.parent.mkdir(exist_ok=True)
        raw = json.dumps(dict(self.job(), job_id="old", operation_id="old-op",
                              coordination_job_id=[])).encode()
        path.write_bytes(raw)
        rt = Runtime(output_root=self.root)
        self.addCleanup(rt.executor.shutdown)
        result = rt._queue_job(self.job(), lambda: self.fail("unexpected native entry"))
        self.assertEqual(result["error"], "OPERATION_JOURNAL_UNCERTAIN")
        self.assertEqual(path.read_bytes(), raw)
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

    def test_original_local_process_exit_recovers_through_queue_admission(self):
        from server.journal_reconciliation import local_launcher_identity
        if local_launcher_identity() is None:
            self.skipTest("OS process birth observation unavailable")
        root, c = self.coordinated()
        # Child uses the real Runtime reservation path and actual OS identity.
        # A pending Future ensures that this controlled job never enters native.
        script = """
import sys
from concurrent.futures import Future
from unittest.mock import patch
from server.runtime import Runtime
r=Runtime(output_root=sys.argv[1])
job=dict(job_id='old',operation_id='old-op',runtime_id=r.runtime_id,
         status='queued',request={'kind':'study'},task_case_id='case')
with patch.object(r.executor,'submit',return_value=Future()):
    assert r._queue_job(job,lambda: None)['success']
"""
        subprocess.run([sys.executable, "-c", script, str(root)],
                       check=True, capture_output=True, text=True, timeout=30)
        before = c.get(operation_id="old-op")
        self.assertFalse(before["released"])
        self.assertEqual(before["state"], "reserved")
        self.assertEqual(before["request"]["prelaunch_recovery"], "ordinary-local/1")
        manifest = root/"job-manifests/old.json"
        original = manifest.read_bytes()
        r = Runtime(output_root=root)
        self.addCleanup(r.executor.shutdown)
        self.assertEqual(r.jobs["old"]["status"], "recovery_pending")
        self.assertFalse(c.get(operation_id="old-op")["released"])  # read-only startup
        calls = []
        def next_job():
            calls.append("next")
            r.jobs["new"]["status"] = "completed"
        result = r._queue_job(dict(self.job(), runtime_id=r.runtime_id), next_job)
        self.assertTrue(result["success"], result)
        r.futures["new"].result(timeout=10)
        self.assertEqual(calls, ["next"])
        old = c.get(operation_id="old-op")
        self.assertTrue(old["released"])
        self.assertEqual(old["proof"]["evidence"]["claim_phase"], "reserved")
        self.assertEqual(old["proof"]["evidence"]["observation"]["source"],
                         "local_os_process_observation")
        self.assertEqual(r.jobs["old"]["status"], "cancelled")
        self.assertEqual(manifest.read_bytes(), original)
        with self.assertRaises(ValueError):
            c.transition(old["job_id"], old["owner"], "launching")
        restored = Runtime(output_root=root)
        self.addCleanup(restored.executor.shutdown)
        self.assertEqual(restored.jobs["old"]["status"], "cancelled")
        self.assertEqual(c.get(operation_id="old-op"), old)

    def test_live_foreign_legacy_and_launching_claims_are_not_released(self):
        from server import shared_guard
        from server.journal_reconciliation import local_launcher_identity
        identity = local_launcher_identity()
        if identity is None:
            self.skipTest("OS process birth observation unavailable")
        root, c = self.coordinated()
        r = Runtime(output_root=root)
        self.addCleanup(r.executor.shutdown)
        foreign = dict(identity, scope=dict(identity["scope"], host="foreign-host"))
        for i, binding in enumerate((identity, foreign, None)):
            request = {"output_root": str(root)}
            if binding is not None:
                request.update(prelaunch_recovery="ordinary-local/1", launcher_identity=binding)
            row = c.reserve(f"op-{i}",request,"old","shared_call")
            shared_guard.recover_local_reserved(r,c)
            self.assertFalse(c.get(job_id=row["job_id"])["released"])
            c.release(row["job_id"],"old",{"never_started":True})
        row=c.reserve("launching",{"output_root":str(root),
                      "prelaunch_recovery":"ordinary-local/1","launcher_identity":identity},
                      "old","shared_job")
        c.transition(row["job_id"],"old","launching")
        shared_guard.recover_local_reserved(r,c)
        self.assertFalse(c.get(job_id=row["job_id"])["released"])

    def test_strict_policy_never_enters_ordinary_recovery(self):
        from server import shared_guard
        root, c = self.coordinated()
        r = Runtime(output_root=root)
        self.addCleanup(r.executor.shutdown)
        r.reconciliation_trust = "registered-strict-policy"
        with patch("server.journal_reconciliation.observe_original_launcher_exit") as probe:
            shared_guard.recover_local_reserved(r,c)
            probe.assert_not_called()

    def check_historical_terminal_admission(self, *, same_case=False, released=True,
                                             drift=False, drift_at_reservation=False,
                                             strict=False, unknown_case=False):
        from server import shared_guard
        root, coordinator = self.coordinated()
        old = dict(self.job(), job_id="old", operation_id="old-op",
                   runtime_id="old-runtime", task_case_id="old-case", status="running")
        request = {"request": old["request"], "task_case_id": old["task_case_id"],
                   "output_root": str(root), "native_job_id": old["job_id"]}
        claim = coordinator.reserve("old-op", request, old["runtime_id"], "shared_job")
        coordinator.transition(claim["job_id"], old["runtime_id"], "launching")
        coordinator.transition(claim["job_id"], old["runtime_id"], "running")
        old["coordination_job_id"] = claim["job_id"]
        manifests = root / "job-manifests"
        manifests.mkdir()
        manifest = manifests / "old.json"
        manifest.write_text(json.dumps(old), encoding="utf-8")
        original = manifest.read_bytes()
        if released:
            child = subprocess.run([sys.executable, "-I", "-c", "print('terminal fixture')"],
                                   check=True, capture_output=True, text=True, timeout=10)
            coordinator.release(claim["job_id"], old["runtime_id"],
                                {"native_stopped": True, "evidence": child.stdout.strip()})
        if strict:
            os.environ["PAPER2SIMU_REQUIRE_A04_GATE"] = "1"
        runtime = Runtime(output_root=root)
        self.addCleanup(runtime.executor.shutdown)
        def change_original():
            manifest.write_text(json.dumps(dict(old, request={"kind": "different"})),
                                encoding="utf-8")
        if drift:
            change_original()
        next_job = dict(self.job(), runtime_id=runtime.runtime_id)
        if same_case:
            next_job["task_case_id"] = old["task_case_id"]
        if unknown_case:
            next_job["task_case_id"] = None
        calls = []

        def callback():
            calls.append("next")
            runtime.jobs["new"]["status"] = "completed"

        if drift_at_reservation:
            reserve = shared_guard.reserve
            def replace_then_reserve(*args, **kwargs):
                change_original()
                return reserve(*args, **kwargs)
            with patch.object(shared_guard, "reserve", side_effect=replace_then_reserve) as call:
                response = runtime._queue_job(next_job, callback)
                call.assert_called_once()
        else:
            response = runtime._queue_job(next_job, callback)
        if released and not (same_case or drift or drift_at_reservation or strict or unknown_case):
            self.assertTrue(response["success"], response)
            runtime.futures["new"].result(timeout=10)
            self.assertEqual(calls, ["next"])
            self.assertTrue(coordinator.get(operation_id="new-op")["released"])
        else:
            self.assertFalse(response["success"], response)
            self.assertEqual(response["error"], "UNRESOLVED_RECOVERY_JOBS", response)
            self.assertEqual(response["recovery_pending"], ["old"])
            self.assertIsNone(coordinator.get(operation_id="new-op"))
            self.assertEqual(calls, [])
        if drift or drift_at_reservation:
            original = json.dumps(dict(old, request={"kind": "different"})).encode("utf-8")
        self.assertEqual(manifest.read_bytes(), original)
        self.assertEqual(runtime.jobs["old"]["status"], "recovery_pending")
        self.assertEqual(coordinator.get(operation_id="old-op")["released"], released)

    def test_distinct_case_progresses_after_original_terminal_release(self):
        self.check_historical_terminal_admission()

    def test_same_case_keeps_pending_history(self):
        self.check_historical_terminal_admission(same_case=True)

    def test_unreleased_original_claim_keeps_pending_history(self):
        self.check_historical_terminal_admission(released=False)

    def test_drifted_original_request_keeps_pending_history(self):
        self.check_historical_terminal_admission(drift=True)

    def test_history_drift_after_readback_is_rejected_in_reservation(self):
        self.check_historical_terminal_admission(drift_at_reservation=True)

    def test_unknown_next_case_keeps_pending_history(self):
        self.check_historical_terminal_admission(unknown_case=True)

    def test_strict_policy_does_not_inherit_ordinary_terminal_projection(self):
        self.check_historical_terminal_admission(strict=True)

    def test_active_claim_in_independent_resource_does_not_block_queue(self):
        root, old_resource = self.coordinated()
        active = old_resource.reserve("held-op", {"output_root": str(root)},
                                      "old-runtime", "shared_call")
        other_root = root / "independent"
        other_root.mkdir()
        other_db = other_root / "coordination.sqlite"
        initialize(other_db, "independent-test-solver", roots=[other_root])
        with patch.dict(os.environ, {"PAPER2SIMU_COORDINATION_DB": str(other_db),
                                     "PAPER2SIMU_RESOURCE_ID": "independent-test-solver"}):
            runtime = Runtime(output_root=other_root)
            self.addCleanup(runtime.executor.shutdown)
            calls = []

            def callback():
                child = subprocess.run([sys.executable, "-I", "-c", "print('independent')"],
                                       check=True, capture_output=True, text=True, timeout=10)
                calls.append(child.stdout.strip())
                runtime.jobs["new"]["status"] = "completed"

            response = runtime._queue_job(dict(self.job(), runtime_id=runtime.runtime_id), callback)
            self.assertTrue(response["success"], response)
            runtime.futures["new"].result(timeout=15)
            self.assertEqual(calls, ["independent"])
            self.assertTrue(Coordinator(other_db, "independent-test-solver")
                            .get(operation_id="new-op")["released"])
        self.assertFalse(old_resource.get(job_id=active["job_id"])["released"])

if __name__=="__main__": unittest.main()

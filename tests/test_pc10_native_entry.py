"""No commercial license required; these are controlled protocol tests."""
import copy
import json
from pathlib import Path
import unittest
from unittest.mock import Mock

from server.pc10_comsol_worker import serve
from server.pc10_native_policy import validate_policy


class Pipe:
    def __init__(self, commands, on_reply=None):
        self.commands = iter(commands)
        self.sent = []
        self.on_reply = on_reply

    def recv_bytes(self, limit):
        try:
            return json.dumps(next(self.commands)).encode()
        except StopIteration:
            raise EOFError

    def send_bytes(self, data):
        msg = json.loads(data)
        self.sent.append(msg)
        if self.on_reply:
            self.on_reply(msg)


class WorkerBarrier(unittest.TestCase):
    def setup_worker(self):
        adapter = Mock()
        adapter.client.version = "6.4"
        adapter.client.java.getComsolVersion.return_value = "6.4.0-test"
        adapter.sequence.tag.return_value = "sol1"
        return adapter

    def test_waits_for_release_and_emits_actual_return(self):
        adapter = self.setup_worker()
        nonce = "a" * 32
        order = []
        def sent(msg):
            if msg.get("phase") == "ready":
                adapter.solve_once.assert_not_called()
                order.append("ready")
            if msg.get("phase") == "call_started":
                adapter.solve_once.assert_not_called()
                order.append("start")
        adapter.solve_once.side_effect = lambda: order.append("solve")
        pipe = Pipe([{"action": "prepare"}, {"action": "solve", "nonce": nonce},
                     {"action": "release", "nonce": nonce}, {"action": "save"}, {"action": "exit"}], sent)
        serve(pipe, prepare_model=lambda req: adapter, save_model=lambda a: {"reopened_nonempty": True})
        self.assertEqual(order, ["ready", "start", "solve"])
        self.assertEqual(sum(m.get("phase") == "call_return" for m in pipe.sent), 1)

    def test_wrong_release_never_solves(self):
        adapter = self.setup_worker()
        pipe = Pipe([{"action": "prepare"}, {"action": "solve", "nonce": "a"*32},
                     {"action": "release", "nonce": "b"*32}])
        with self.assertRaises(PermissionError):
            serve(pipe, prepare_model=lambda req: adapter)
        adapter.solve_once.assert_not_called()

    def test_failed_solve_retains_observed_return_time(self):
        adapter = self.setup_worker()
        adapter.solve_once.side_effect = RuntimeError("native error")
        nonce = "a"*32
        pipe = Pipe([{"action": "prepare"}, {"action": "solve", "nonce": nonce},
                     {"action": "release", "nonce": nonce}])
        with self.assertRaises(RuntimeError):
            serve(pipe, prepare_model=lambda req: adapter)
        self.assertFalse(pipe.sent[-1]["ok"])
        self.assertGreaterEqual(pipe.sent[-1]["call_end_ns"], pipe.sent[-1]["call_start_ns"])


class PolicyTests(unittest.TestCase):
    def policy(self):
        path = Path(__file__).resolve().parents[1] / "examples/pc10-native-policy.example.json"
        p = json.loads(path.read_bytes())
        p.update(worker_python_sha256="a"*64, source_sha256="b"*64, submission_window_expires_ns=10)
        p["clock_contract"]["contract_sha256"] = "c"*64
        for i, op in enumerate([*p["fixtures"], p["production"]]):
            op["preparation"]["mph_sha256"] = str(i+1)*64
        return p

    def test_baseline_explicit_and_no_booking(self):
        p = self.policy()
        self.assertEqual(validate_policy(p)["authorization_expires_ns"], None)
        for key, value in (("strict_required", True), ("human_hold", True),
                           ("independent_veto", True), ("review_requirement", "INDEPENDENT_REQUIRED")):
            q = copy.deepcopy(p)
            q[key] = value
            with self.assertRaises(PermissionError):
                validate_policy(q)

    def test_no_fixture_budget_reset_for_production_model(self):
        p = self.policy()
        p["fixtures"][0]["preparation"]["mph_sha256"] = p["production"]["preparation"]["mph_sha256"]
        with self.assertRaises(PermissionError):
            validate_policy(p)

    def test_exact_separate_operation_ids(self):
        p = self.policy()
        p["fixtures"][0]["operation_id"] = p["production"]["operation_id"]
        with self.assertRaises(PermissionError):
            validate_policy(p)


class ControlledJob:
    """No OS/native claims: this is a controlled local regression double."""
    def __init__(self):
        from threading import Event
        self.exited = Event()
        self.pid = 123
        self.created_at = 1.0
        self.code = None

    def active(self):
        return 0 if self.exited.is_set() else 1

    def terminate(self):
        self.code = 124
        self.exited.set()

    def exit_code(self):
        return self.code

    def close(self):
        if not self.exited.is_set():
            self.terminate()


class ControlledWorker:
    """Drive the actual runner and real SQLite ledger; no vendor calls."""
    mode = "normal"
    created = []

    def __init__(self, *, python, scope, row, run_id, preparation, recheck):
        from server.native_owned_controller import NativeOwnedController
        self.python, self.scope, self.preparation, self.recheck = python, scope, preparation, recheck
        self.job = ControlledJob()
        self.controller = NativeOwnedController(self.job, job_id=row["job_id"],
            operation_id=row["operation_id"], native_run_id=run_id)
        self.__class__.created.append(row["operation_id"])

    def launch(self):
        self.recheck()
        return {"pid": self.job.pid, "birth_ns": 1, "sid": "fixture-sid"}

    def hello(self, record):
        return {"source_sha256": "b"*64, "python": str(self.python)}

    def prepare_held(self, record):
        Path(self.preparation["progress_path"]).write_bytes(b"synthetic only")
        return {"comsol_version": "6.4", "vendor_build": "test-build", "solver_tag": "sol1"}

    def solve_once(self, *, arm, started, returned, record):
        import time
        arm({"phase": "ready"})
        started({"at_ns": time.time_ns(), "phase": "call_started"})
        if self.scope["case_id"] == "fixture:stop":
            if not self.job.exited.wait(3):
                raise AssertionError("actual host deadline timer did not fire")
            raise EOFError("controlled stop")
        if self.scope["case_id"] == "P044":
            time.sleep(.01)
        returned({"call_end_ns": time.time_ns(), "call_end_mono_ns": time.monotonic_ns()})

    def save_and_close(self, record):
        Path(self.preparation["result_path"]).write_bytes(b"controlled result")
        self.job.code = 0
        self.job.exited.set()
        return {"reopened_nonempty": True}

    def close(self):
        self.job.close()


class EntryIntegration(unittest.TestCase):
    def setUp(self):
        import tempfile
        import time
        import hashlib
        from unittest.mock import patch
        from server.pc10_native_policy import LocalPolicy
        from server import pc10_native_entry as entry
        from server import pc10_native_policy as policy_module
        self.entry = entry
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        self.output = self.root / "output"
        self.output.mkdir()
        audit = self.root / "audit"
        audit.mkdir()
        # Windows ACL/token checks are not asserted by this regression.
        for mod in (entry, policy_module):
            patcher = patch.object(mod, "protected", side_effect=lambda path, sid: Path(path))
            patcher.start()
            self.addCleanup(patcher.stop)
        policy = object.__new__(LocalPolicy)
        policy.audit, policy.sid, policy.sha = audit, "fixture-sid", "a"*64
        policy.identity = {"sid": policy.sid, "pid": 1, "birth_ns": 1}
        policy.python = self.root / "python.exe"
        policy.path = self.root / "policy.json"
        policy.path.write_text("controlled")
        policy.roots = [self.output]
        policy.recheck = lambda: None
        policy.check_submission = lambda rows: None
        p = PolicyTests().policy()
        p.update(resource_id="test-resource", executor_id="test-executor",
                 endpoint_id="test-endpoint", coordination_db=str(self.root / "coordinator.sqlite"),
                 enrollment="FIRST", output_root=str(self.output), roots=[str(self.output)],
                 audit_dir=str(audit), production_clock=str(self.root / "native-clock.sqlite"),
                 clock_enrollment="FIRST", reconciliation_trust=None, legacy_migration=False,
                 submission_window_expires_ns=time.time_ns()+100*10**9)
        p["clock_contract"]["case_id"] = "P044"
        p["production"]["case_id"] = "P044"
        for i, op in enumerate([*p["fixtures"], p["production"]]):
            op["cap_seconds"] = 8
            src = self.output / ("input%d.mph" % i)
            src.write_bytes(("test %d" % i).encode())
            op["preparation"].update(model_path=str(src),
                mph_sha256=hashlib.sha256(src.read_bytes()).hexdigest(), output_root=str(self.output),
                result_path=str(self.output / ("output%d.mph" % i)),
                progress_path=str(self.output / ("progress%d.log" % i)))
        policy.data = validate_policy(p)
        self.policy = policy
        ControlledWorker.created = []
        from functools import partial
        self.real_runner = entry.run_one
        patcher = patch.object(entry, "run_one", side_effect=partial(self.real_runner, worker_factory=ControlledWorker))
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_first_fixture_entry_runs_and_does_not_spend_production_budget(self):
        result = self.entry.run(self.policy)
        self.assertEqual(result["status"], "PHASE_CONTRACT_UNVERIFIED")
        self.assertEqual([r["status"] for r in result["fixtures"]],
                         ["OBSERVATION_COMPLETE", "OBSERVATION_COMPLETE"])
        self.assertFalse(Path(self.policy.data["production_clock"]).exists())
        self.assertEqual(result["fixtures"][1]["terminal"]["exit_code"], 124)
        self.assertEqual(result["fixtures"][1]["stop"]["reason"], "SOLVE_BUDGET")
        self.assertEqual(len(ControlledWorker.created), 2)
        again = self.entry.run(self.policy)
        self.assertEqual(again, result)
        self.assertEqual(len(ControlledWorker.created), 2)

    def test_reviewed_controlled_production_reuses_fixtures_and_real_clock(self):
        from server.review_authority import content_digest
        from server.pc10_native_policy import sha_file
        first = self.entry.run(self.policy)
        # Explicitly synthetic evidence/approval for controlled callbacks.
        # This must never be treated as commercial phase acceptance.
        evidence = self.root / "synthetic-phase.json"
        evidence.write_text('{"fixture": true}')
        review = self.root / "synthetic-review.json"
        review.write_text(json.dumps({
            "method": "COMSOL_RUNALL_CALL", "decision": "ORIGINAL_CONTRACT_PHASE_VERIFIED",
            "contract_sha256": self.policy.data["clock_contract"]["contract_sha256"],
            "production_mph_sha256": self.policy.data["production"]["preparation"]["mph_sha256"],
            "source_sha256": self.policy.data["source_sha256"],
            "worker_python_sha256": self.policy.data["worker_python_sha256"],
            "fixture_digests": [content_digest(r) for r in first["fixtures"]],
            "vendor_build": "test-build", "production_solver_tag": "sol1",
            "reviewer": "synthetic test only",
            "phase_observations": [{"path": str(evidence), "sha256": sha_file(evidence)}],
        }))
        self.policy.data["phase_review"] = {"path": str(review), "sha256": sha_file(review)}
        result = self.entry.run(self.policy)
        self.assertEqual(result["production"]["status"], "OBSERVATION_COMPLETE")
        state = result["production"]["case_clock"]
        self.assertGreater(state["verified_elapsed_ns"], 0)
        self.assertEqual(state["budget_ns"], 14400*10**9)
        self.assertEqual(state["pending_operations"], [])
        self.assertTrue(result["production"]["resource_released"])
        self.assertEqual(len(ControlledWorker.created), 3)

    def test_original_domain_cannot_be_reset_after_verified_binding(self):
        c, _ = self.entry.open_domain(self.policy)
        c.path.unlink()
        with self.assertRaisesRegex(PermissionError, "no replacement"):
            self.entry.open_domain(self.policy)

    def test_early_return_is_not_stop_acceptance(self):
        from unittest.mock import patch
        from server.pc10_comsol_worker import serve
        original = ControlledWorker.solve_once
        def early(self, *, arm, started, returned, record):
            import time
            arm({"phase":"ready"})
            started({"at_ns": time.time_ns()})
            returned({"call_end_ns":time.time_ns(), "call_end_mono_ns":time.monotonic_ns()})
        with patch.object(ControlledWorker, "solve_once", early):
            result = self.entry.run(self.policy)
        self.assertEqual(result["status"], "FIXTURE_NOT_COMPLETE")
        self.assertEqual(result["fixtures"][-1]["status"], "BLOCKED_OR_FAILED")
        self.assertFalse(Path(self.policy.data["production_clock"]).exists())

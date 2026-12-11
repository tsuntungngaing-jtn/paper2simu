"""No commercial license required; these are controlled protocol tests."""
import copy
import os
import json
import time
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
        from server.comsol_held_solve import HeldComsolSolve
        adapter.state = "held"
        adapter.solve_once.side_effect = HeldComsolSolve.solve_once.__get__(adapter)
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
        adapter.sequence.runAll.side_effect = lambda: order.append("solve")
        pipe = Pipe([{"action": "prepare"}, {"action": "solve", "nonce": nonce},
                     {"action": "release", "nonce": nonce}, {"action": "save"}, {"action": "exit"}], sent)
        serve(pipe, prepare_model=lambda req: adapter, save_model=lambda a: {"reopened_nonempty": True})
        self.assertEqual(order, ["ready", "start", "solve"])
        self.assertEqual(sum(m.get("phase") == "call_return" for m in pipe.sent), 1)

    def test_short_native_interval_survives_coarse_windows_clock_ticks(self):
        from unittest.mock import patch
        from server.pc10_comsol_worker import measured_call
        from server.persistent_native_clock import observed_duration
        evidence = {}
        with patch("time.time_ns", return_value=1000), patch("time.monotonic_ns", return_value=20), \
                patch("time.perf_counter_ns", side_effect=[100, 150]):
            with measured_call(evidence):
                pass
        self.assertEqual(observed_duration(evidence), 50)

    def test_wrong_release_never_solves(self):
        adapter = self.setup_worker()
        pipe = Pipe([{"action": "prepare"}, {"action": "solve", "nonce": "a"*32},
                     {"action": "release", "nonce": "b"*32}])
        with self.assertRaises(PermissionError):
            serve(pipe, prepare_model=lambda req: adapter)
        adapter.solve_once.assert_not_called()

    def test_failed_solve_retains_observed_return_time(self):
        adapter = self.setup_worker()
        adapter.sequence.runAll.side_effect = RuntimeError("native error")
        nonce = "a"*32
        pipe = Pipe([{"action": "prepare"}, {"action": "solve", "nonce": nonce},
                     {"action": "release", "nonce": nonce}])
        with self.assertRaises(RuntimeError):
            serve(pipe, prepare_model=lambda req: adapter)
        self.assertFalse(pipe.sent[-1]["ok"])
        self.assertEqual(pipe.sent[-1]["phase"], "call_return")
        self.assertEqual(pipe.sent[-1]["nonce"], nonce)
        self.assertGreaterEqual(pipe.sent[-1]["call_end_ns"], pipe.sent[-1]["call_start_ns"])

    def test_refusal_before_vendor_call_has_no_return_interval(self):
        adapter = self.setup_worker()
        adapter.state = "failed"
        nonce = "a"*32
        pipe = Pipe([{"action": "prepare"}, {"action": "solve", "nonce": nonce},
                     {"action": "release", "nonce": nonce}])
        with self.assertRaisesRegex(RuntimeError, "one held model required"):
            serve(pipe, prepare_model=lambda req: adapter)
        adapter.sequence.runAll.assert_not_called()
        self.assertIs(pipe.sent[-1]["ok"], False)
        self.assertNotIn("call_end_ns", pipe.sent[-1])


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

    def test_variable_fixture_plan_preserves_scope_and_identity(self):
        p = self.policy()
        extra = copy.deepcopy(p["fixtures"][0])
        extra.update(operation_id="repeat-normal", run_id="repeat-run", case_id="fixture:repeat")
        extra["preparation"].update(result_path="repeat-result", progress_path="repeat-progress")
        p["fixtures"].append(extra)
        self.assertEqual(len(validate_policy(p)["fixtures"]), 3)
        for mode in ("production", "unknown"):
            bad = copy.deepcopy(p)
            bad["fixtures"][-1]["mode"] = mode
            with self.assertRaises(PermissionError):
                validate_policy(bad)
        bad = copy.deepcopy(p)
        bad["fixtures"][-1]["operation_id"] = bad["fixtures"][0]["operation_id"]
        with self.assertRaises(PermissionError):
            validate_policy(bad)
        bad = copy.deepcopy(p)
        bad["fixtures"] = [bad["fixtures"][0]]
        with self.assertRaises(PermissionError):
            validate_policy(bad)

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
        start_wall, start_mono = time.time_ns(), time.perf_counter_ns()
        started({"at_ns": start_wall, "phase": "call_started"})
        if self.scope["case_id"] == "fixture:stop":
            if not self.job.exited.wait(3):
                raise AssertionError("actual host deadline timer did not fire")
            raise EOFError("controlled stop")
        # Windows Python 3.12 monotonic/time clocks can return identical ticks
        # for an immediate synthetic result. Observe a real positive interval
        # instead of fabricating nanoseconds or relaxing production admission.
        limit = time.perf_counter() + 1
        while True:
            end_wall, end_mono = time.time_ns(), time.perf_counter_ns()
            if end_wall > start_wall and end_mono > start_mono:
                break
            if time.perf_counter() >= limit:
                raise AssertionError("controlled clocks did not advance")
            # Resource-wait tests patch time.sleep at the module boundary;
            # use an independent Event wait for the controlled Worker clock.
            from threading import Event
            Event().wait(.002)
        returned({"phase": "call_return", "call_start_ns": start_wall, "call_start_mono_ns": start_mono,
                  "call_end_ns": end_wall, "call_end_mono_ns": end_mono})

    def save_and_close(self, record):
        from server.pc10_native_policy import sha_file
        target = Path(self.preparation["result_path"])
        target.write_bytes(b"controlled result")
        self.job.code = 0
        self.job.exited.set()
        return {"reopened_nonempty": True, "result_path": str(target),
                "result_sha256": sha_file(target), "parameter_readback": {}}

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
        policy.check_integrity = policy.recheck = lambda: None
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

    def test_read_only_domain_never_initializes_or_pins(self):
        from server.coordination import initialize
        from server.pc10_native_policy import sha_file
        p=self.policy
        path=Path(p.data["coordination_db"])
        pin=p.audit/"domain.json"
        self.assertFalse(path.exists())
        with self.assertRaisesRegex(PermissionError,"diagnostic does not initialize"):
            self.entry.open_domain(p,read_only=True)
        self.assertFalse(path.exists())
        self.assertFalse(pin.exists())
        initialize(path,p.data["resource_id"],roots=p.roots)
        before=sha_file(path)
        with self.assertRaisesRegex(PermissionError,"diagnostic does not create"):
            self.entry.open_domain(p,read_only=True)
        self.assertFalse(pin.exists())
        self.assertEqual(sha_file(path),before)
        self.entry.open_domain(p)
        before=sha_file(path)
        pin_before=sha_file(pin)
        c,_=self.entry.open_domain(p,read_only=True)
        self.assertEqual(set(c.roots()),set(p.roots))
        self.assertEqual(c.inspect(),[])
        from server.coordination import CoordinationError
        with self.assertRaises(CoordinationError):
            c.register_root(self.root/"unapproved")
        self.assertEqual(sha_file(path),before)
        self.assertEqual(sha_file(pin),pin_before)
        self.assertEqual(ControlledWorker.created,[])

    def test_retained_clock_duration_must_match_original_return_observation(self):
        from server.review_authority import content_digest
        contract = self.policy.data["clock_contract"]
        observation = dict(phase="call_return", call_start_ns=40, call_end_ns=50,
                           call_start_mono_ns=8, call_end_mono_ns=26)
        verifier = self.policy.authority(contract)
        for reported in (18, 10):
            event = dict(operation_id="op", native_run_id="run", at_ns=50, call_start_ns=40,
                         elapsed_mono_ns=reported, evidence_sha256=content_digest(observation))
            self.policy.clock_receipt(contract, "end", event, observation)
            payload = dict(contract_sha256=contract["contract_sha256"], phase="end", event=event)
            self.assertEqual(verifier.verify("native_clock_event", payload), reported == 18)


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

    def test_fixture_only_does_not_open_production_clock_or_submit(self):
        from unittest.mock import patch
        with patch.object(self.entry, "open_clock", side_effect=AssertionError("production clock forbidden")), \
             patch.object(self.entry, "production_phase_review", side_effect=AssertionError("production review forbidden")):
            result = self.entry.run_fixtures(self.policy)
            self.assertEqual(result["status"], "FIXTURE_OBSERVATIONS_COMPLETE")
            self.assertEqual(result["production"], "NOT_RUN")
            self.assertFalse(Path(self.policy.data["production_clock"]).exists())
            self.assertEqual(len(ControlledWorker.created), 2)
            self.assertEqual(self.entry.run_fixtures(self.policy), result)
            self.assertEqual(len(ControlledWorker.created), 2)

    def test_two_normal_and_one_stop_use_original_executor(self):
        p = self.policy.data
        extra = copy.deepcopy(p["fixtures"][0])
        extra.update(operation_id="repeat-normal", run_id="repeat-run", case_id="fixture:repeat")
        extra["preparation"].update(result_path=str(self.output / "repeat.mph"),
                                    progress_path=str(self.output / "repeat.log"))
        p["fixtures"].append(extra)
        validate_policy(p)
        result = self.entry.run_fixtures(self.policy)
        self.assertEqual(result["status"], "FIXTURE_OBSERVATIONS_COMPLETE")
        self.assertEqual([row["mode"] for row in result["fixtures"]], ["normal", "normal", "stop"])
        self.assertEqual(len(ControlledWorker.created), 3)
        self.assertEqual(result["production"], "NOT_RUN")
        self.assertFalse(Path(p["production_clock"]).exists())
        self.assertEqual(self.entry.run_fixtures(self.policy), result)
        self.assertEqual(len(ControlledWorker.created), 3)

    def test_unlisted_fixture_rejected_before_reservation(self):
        p = self.policy.data
        op = copy.deepcopy(p["fixtures"][0])
        op["operation_id"] = "outside-original-plan"
        c, check = self.entry.open_domain(self.policy)
        with self.assertRaisesRegex(PermissionError, "outside approved fixture scope"):
            self.real_runner(self.policy, c, check, op, worker_factory=ControlledWorker)
        self.assertEqual(c.inspect(), [])
        self.assertEqual(ControlledWorker.created, [])

    def independent_fixture_policy(self):
        from server.pc10_native_policy import FIXTURE_SCHEMA, PRODUCTION_FIELDS
        p = self.policy.data
        for field in PRODUCTION_FIELDS:
            p.pop(field)
        p.update(schema=FIXTURE_SCHEMA, authorization_expires_ns=p["submission_window_expires_ns"])
        return validate_policy(p)

    def test_independent_fixture_fenced_replay_without_production_identity(self):
        from unittest.mock import patch
        p = self.independent_fixture_policy()
        with patch.object(self.entry, "open_clock", side_effect=AssertionError("production clock")):
            with self.assertRaises(PermissionError):
                self.entry.run(self.policy)
            first = self.entry.run_fixtures(self.policy)
            self.assertEqual(first["status"], "FIXTURE_OBSERVATIONS_COMPLETE")
            self.assertEqual(first["fixtures"][1]["stop"]["reason"], "SOLVE_BUDGET")
            self.assertEqual(self.entry.run_fixtures(self.policy), first)
            self.policy.sha = "f" * 64
            with self.assertRaisesRegex(PermissionError, "different grant"):
                self.entry.run_fixtures(self.policy)
        self.assertEqual(len(ControlledWorker.created), 2)
        with self.assertRaises(PermissionError):
            validate_policy(dict(p, production_clock="unapproved"))

    def test_independent_fixture_registration_scope(self):
        from unittest.mock import patch
        from server import pc10_enrollment as enrollment
        from server.pc10_native_policy import fixture_grant_digest, sha_file
        p = self.independent_fixture_policy()
        record = self.root / "allocator.txt"
        record.write_text("controlled offline allocator evidence")
        references = [{"path": str(record), "sha256": sha_file(record)}]
        binding = dict(allocation="INDEPENDENT_FIXTURES_ONLY", scope_sha256=fixture_grant_digest(p),
                       resource_inventory=references, fencing_evidence=references, test_authority=references)
        receipt = dict(disposition="EXCLUSIVE_ADMITTED", host=p["host"], resource_id=p["resource_id"],
                       administrator_sid=self.policy.sid, roots=p["roots"], independent_fixture_binding=binding)
        with patch.object(enrollment, "protected", side_effect=lambda path, sid: Path(path)):
            enrollment.verify_fixture_binding(p, receipt, self.policy.sid)
            for changed in (dict(receipt, current_admission={"status": "UNKNOWN"}),
                            dict(receipt, independent_fixture_binding=dict(binding, fencing_evidence=[])),
                            dict(receipt, roots=[])):
                with self.assertRaises(PermissionError):
                    enrollment.verify_fixture_binding(p, changed, self.policy.sid)
            with self.assertRaises(PermissionError):
                enrollment.verify_fixture_binding(dict(p, max_submissions=999), receipt, self.policy.sid)

    def test_independent_fixture_register_and_read_back(self):
        import socket
        import sys
        from unittest.mock import patch
        from server import pc10_native_policy as native
        from server import pc10_enrollment as enrollment
        p = self.independent_fixture_policy()
        p.update(administrator_sid=self.policy.sid, host=socket.gethostname(),
                 worker_python=str(Path(sys.executable).resolve()), worker_python_sha256=native.sha_file(sys.executable),
                 source_sha256=native.source_digest())
        record = self.root / "offline-test-observation"
        record.write_text("controlled allocation")
        refs = [{"path": str(record), "sha256": native.sha_file(record)}]
        receipt = self.root / "resource.json"
        receipt.write_text(json.dumps(dict(
            disposition="EXCLUSIVE_ADMITTED", resource_id=p["resource_id"], host=p["host"],
            administrator_sid=self.policy.sid, roots=p["roots"], observations=refs,
            independent_fixture_binding=dict(scope_sha256=native.fixture_grant_digest(p),
                allocation="INDEPENDENT_FIXTURES_ONLY", resource_inventory=refs,
                fencing_evidence=refs, test_authority=refs))))
        p["resource_receipt"] = {"path": str(receipt), "sha256": native.sha_file(receipt)}
        request = self.root / "request.json"
        native.durable(request, p)
        target = self.root / "registered.json"
        with patch.object(native, "windows_admin", return_value=self.policy.identity), \
             patch.object(enrollment, "protected", side_effect=lambda path, sid: Path(path)):
            result = native.register_policy(request, target)
            self.assertEqual(result["status"], "LOCAL_POLICY_REGISTERED")
            loaded = native.LocalPolicy(target)
            self.assertEqual(loaded.data, p)
            loaded.recheck()
            # A software update must not erase visibility of the original
            # authorization/evidence. It also must not launch unverified code.
            with patch.object(native,"source_digest",return_value="c"*64):
                with self.assertRaisesRegex(native.DeploymentMismatch,"technical deployment mismatch"):
                    native.LocalPolicy(target)
                observed = native.LocalPolicy(target, observation_only=True)
                self.assertEqual(observed.sha, loaded.sha)
                self.assertEqual(observed.data, p)
                self.assertEqual(observed.deployment["status"],"TECHNICAL_DEPLOYMENT_MISMATCH")
                with self.assertRaisesRegex(native.DeploymentMismatch,"technical deployment mismatch"):
                    observed.check_submission([])
                with self.assertRaisesRegex(PermissionError,"observation-only"):
                    self.entry.open_domain(observed)
            with patch.object(native.time, "time_ns", return_value=p["authorization_expires_ns"] + 1):
                retained = native.LocalPolicy(target, observation_only=True)
                self.assertEqual(retained.sha, loaded.sha)
                with self.assertRaisesRegex(PermissionError, "actual task authorization expired"):
                    retained.check_submission([])
            record.write_text("superseded allocation")
            with self.assertRaisesRegex(PermissionError, "resource observation drift"):
                loaded.recheck()
            self.assertFalse(Path(p["coordination_db"]).exists())
            self.assertFalse((self.root / "native-clock.sqlite").exists())
            with self.assertRaises(PermissionError):
                native.register_policy(request, target)

    def test_fixture_only_respects_original_domain_failure(self):
        from unittest.mock import patch
        with patch.object(self.entry, "open_domain", side_effect=PermissionError("unverified original domain")):
            with self.assertRaises(PermissionError):
                self.entry.run_fixtures(self.policy)
        self.assertEqual(len(ControlledWorker.created), 0)

    def prepare_reviewed_production(self):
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

    def test_preapproved_phase_method_qualifies_without_manual_attachment(self):
        from server.review_authority import content_digest
        from server.pc10_native_policy import sha_file
        p=self.policy
        evidence=self.root/"independent-method-evidence.txt"
        evidence.write_text("controlled method interpretation; not vendor evidence")
        review=self.root/"approved-method.json"
        approved=dict(schema="pc10-approved-phase-method/1",method="COMSOL_RUNALL_CALL",
            decision="ORIGINAL_CONTRACT_METHOD_APPROVED_FOR_QUALIFICATION",
            contract_sha256=p.data["clock_contract"]["contract_sha256"],
            production_mph_sha256=p.data["production"]["preparation"]["mph_sha256"],
            source_sha256=p.data["source_sha256"],worker_python_sha256=p.data["worker_python_sha256"],
            fixture_plan_sha256=content_digest(p.data["fixtures"]),
            vendor_build="test-build",production_solver_tag="sol1",reviewer="controlled independent method evidence",
            phase_observations=[dict(path=str(evidence),sha256=sha_file(evidence))])
        review.write_text(json.dumps(approved))
        p.receipt={"phase_method_review":dict(path=str(review),sha256=sha_file(review))}
        result=self.entry.run(p)
        self.assertEqual(result["production"]["status"],"OBSERVATION_COMPLETE")
        self.assertTrue(result["production"]["resource_released"])
        self.assertEqual(result["production"]["case_clock"]["budget_ns"],14400*10**9)
        self.assertGreater(result["production"]["case_clock"]["verified_elapsed_ns"],0)
        self.assertIsNone(p.data["phase_review"])
        self.assertFalse((p.audit/"attached-phase-review.json").exists())
        self.assertEqual(len(ControlledWorker.created),3)
        from unittest.mock import patch
        from server import pc10_research
        with patch.object(pc10_research,"protected",side_effect=lambda path,sid:Path(path)):
            self.assertEqual(self.entry.run(p),result)
        self.assertEqual(len(ControlledWorker.created),3)
        evidence.write_text("changed")
        with self.assertRaisesRegex(PermissionError,"approved method evidence changed"):
            self.entry.run(p)
        self.assertEqual(len(ControlledWorker.created),3)

    def test_worker_disappears_after_start_retains_original_claim_and_clock(self):
        from unittest.mock import patch
        self.prepare_reviewed_production()
        def disappear(worker, *, arm, started, returned, record):
            arm({"phase": "ready"})
            started({"at_ns": time.time_ns(), "phase": "call_started"})
            worker.job.code = 7
            worker.job.exited.set()
            raise EOFError("controlled worker exited without call return")
        with patch.object(ControlledWorker, "solve_once", disappear):
            production = self.entry.run(self.policy)["production"]
        self.assertEqual(production["status"], "BLOCKED_OR_FAILED")
        self.assertFalse(production["resource_released"])
        self.assertEqual(production["error"]["type"],"EOFError")
        self.assertEqual(production["error"]["frames"][-1]["function"],"disappear")
        self.assertTrue(production["error"]["frames"][-1]["file"].endswith("test_pc10_native_entry.py"))
        self.assertGreater(production["error"]["frames"][-1]["line"],0)
        self.assertIn(production["operation_id"], production["case_clock"]["pending_operations"])
        created = list(ControlledWorker.created)
        with self.assertRaises((PermissionError, ValueError)):
            self.entry.run(self.policy)
        self.assertEqual(ControlledWorker.created, created)

    def test_solver_error_after_observed_return_settles_only_measured_call(self):
        from unittest.mock import patch
        self.prepare_reviewed_production()
        perform = ControlledWorker.solve_once
        def fail_on_return(worker, **callbacks):
            perform(worker, **callbacks)
            raise RuntimeError("controlled numerical exception")
        with patch.object(ControlledWorker, "solve_once", fail_on_return):
            production = self.entry.run(self.policy)["production"]
        self.assertEqual(production["status"], "BLOCKED_OR_FAILED")
        self.assertIsNone(production["saved"])
        self.assertTrue(production["resource_released"])
        self.assertGreater(production["case_clock"]["verified_elapsed_ns"], 0)
        self.assertEqual(production["case_clock"]["pending_operations"], [])

    def test_spawned_production_protocol_settles_original_persistent_clock(self):
        from functools import partial
        import sys
        from unittest.mock import patch
        # Both pytest and unittest discover the sibling test module by its directory.
        from test_pc10_worker_process import LedgerTestWorker
        self.prepare_reviewed_production()
        self.policy.python = Path(sys.executable).resolve()
        # The scoped test Worker answers the real host hello on a private child pipe.
        with patch.object(self.entry, "run_one",
                          side_effect=partial(self.real_runner, worker_factory=LedgerTestWorker)):
            result = self.entry.run(self.policy)["production"]
        self.assertEqual(result["status"], "OBSERVATION_COMPLETE")
        self.assertEqual(result["operation"], self.policy.data["production"])
        self.assertNotEqual(result["terminal"]["pid"], os.getpid())
        self.assertEqual(result["terminal"]["active_processes"], 0)
        self.assertTrue(result["saved"]["reopened_nonempty"])
        self.assertAlmostEqual(result["saved"]["controlled_integral"], 1/3, places=6)
        self.assertTrue(result["resource_released"])
        self.assertEqual(result["case_clock"]["pending_operations"], [])
        self.assertGreater(result["case_clock"]["verified_elapsed_ns"], 0)

    def test_unverified_saved_solution_cannot_complete_production(self):
        from unittest.mock import patch
        self.prepare_reviewed_production()
        with patch.object(ControlledWorker, "save_and_close", return_value={"reopened_nonempty": False}):
            production = self.entry.run(self.policy)["production"]
        self.assertNotEqual(production["status"], "OBSERVATION_COMPLETE")
        self.assertTrue(production["resource_released"])
        self.assertGreater(production["case_clock"]["verified_elapsed_ns"], 0)
        self.assertEqual(production["case_clock"]["pending_operations"], [])

    def test_reviewed_controlled_production_reuses_fixtures_and_real_clock(self):
        self.prepare_reviewed_production()
        result = self.entry.run(self.policy)
        self.assertEqual(result["production"]["status"], "OBSERVATION_COMPLETE")
        state = result["production"]["case_clock"]
        self.assertGreater(state["verified_elapsed_ns"], 0)
        self.assertEqual(state["budget_ns"], 14400*10**9)
        self.assertEqual(state["pending_operations"], [])
        self.assertTrue(result["production"]["resource_released"])
        self.assertEqual(len(ControlledWorker.created), 3)
        # Replay a lost caller acknowledgment using the same persisted claim
        # and clock. Files and recorded charges must remain unchanged.
        from unittest.mock import patch
        from server import pc10_research
        with patch.object(pc10_research, "protected", side_effect=lambda path, sid: Path(path)):
            replay = self.entry.run(self.policy)
            self.assertEqual(replay, result)
            self.assertEqual(len(ControlledWorker.created), 3)
            target = Path(self.policy.data["production"]["preparation"]["result_path"])
            target.write_bytes(b"changed")
            with self.assertRaisesRegex(PermissionError, "artifact changed"):
                self.entry.run(self.policy)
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
            returned({"call_end_ns":time.time_ns(), "call_end_mono_ns":time.perf_counter_ns()})
        with patch.object(ControlledWorker, "solve_once", early):
            result = self.entry.run(self.policy)
        self.assertEqual(result["status"], "FIXTURE_NOT_COMPLETE")
        self.assertEqual(result["fixtures"][-1]["status"], "BLOCKED_OR_FAILED")
        self.assertFalse(Path(self.policy.data["production_clock"]).exists())


    def configure_research(self, policy=None, *, exhausted=False):
        from server.pc10_native_policy import sha_file
        from server.review_authority import content_digest
        from unittest.mock import patch
        import time
        p=policy or self.policy
        root=Path(p.data["audit_dir"])/"workflow-cases"
        root.mkdir()
        criteria=[{"id":"q%d"%i,"metric":"relative_error","reference":100,
                   "tolerance":.15,"unit":"K"} for i in range(6)]
        assignment={"quantity_id":"velocity","value":1.0,"unit":"m/s","origin":"assumption",
                    "range":[.5,2.0],"basis":"controlled hypothesis","constraints":["positive"],
                    "evidence_refs":["synthetic source"],"falsifier":"mass imbalance",
                    "calibration_refs":[],"validation_refs":[]}
        p.data["research"]={"controller_root":str(root),"case_spec":{
            "current_task":"solve","exploration_policy":{"mode":"UNATTENDED_CONDITIONAL",
                "authorization_ref":"controlled original contract","max_candidates":2},
            "missing_information":[{"quantity_id":"velocity","description":"unknown velocity",
                "kind":"paper_parameter","unit":"m/s","affects":["solve","claim_validation"]}],
            "acceptance_spec":{"criteria":criteria}},
            "seed_assignments":[[assignment]],"parameter_bindings":{"velocity":{"name":"u_in","unit":"m/s","range":[.5,2.0]}},
            "qois":{q["id"]:{"expression":"T","unit":"K","dataset_tag":"dset1","solution_tag":"sol1","inner":1,"outer":1} for q in criteria},
            "expand_endpoints":True}
        if exhausted:
            now=time.time_ns()
            p.data["clock_contract"]["history"]=[{"case_id":p.data["clock_contract"]["case_id"],
                 "operation_id":"historic-exact","native_run_id":"historic-run","interval_id":"1",
                 "start_ns":now-14401*10**9,"end_ns":now-10**9,
                 "start_evidence_sha256":"d"*64,"end_evidence_sha256":"e"*64}]
        validate_policy(p.data)
        first=self.entry.run(p)
        self.assertEqual(first["status"],"PHASE_CONTRACT_UNVERIFIED")
        evidence=Path(p.data["audit_dir"])/"test-phase.txt"
        evidence.write_text("controlled synthetic observation")
        review=Path(p.data["audit_dir"])/"test-review.json"
        review.write_text(json.dumps({"method":"COMSOL_RUNALL_CALL","decision":"ORIGINAL_CONTRACT_PHASE_VERIFIED",
            "contract_sha256":p.data["clock_contract"]["contract_sha256"],
            "production_mph_sha256":p.data["production"]["preparation"]["mph_sha256"],
            "source_sha256":p.data["source_sha256"],"worker_python_sha256":p.data["worker_python_sha256"],
            "fixture_digests":[content_digest(r) for r in first["fixtures"]],
            "vendor_build":"test-build","production_solver_tag":"sol1","reviewer":"synthetic only",
            "research_sha256":content_digest(p.data["research"]),
            "phase_observations":[{"path":str(evidence),"sha256":sha_file(evidence)}]}))
        p.data["phase_review"]={"path":str(review),"sha256":sha_file(review)}
        return p

    def research_worker(self):
        from server.pc10_native_policy import sha_file
        class Worker(ControlledWorker):
            def prepare_held(self, record):
                res=super().prepare_held(record)
                res["parameter_readback"]=self.preparation.get("parameter_updates",{})
                return res
            def save_and_close(self,record):
                res=super().save_and_close(record)
                if "parameter_updates" in self.preparation:
                    result=self.preparation["result_path"]
                    val=110 if self.preparation["parameter_updates"]["u_in"]=="1[m/s]" else 120
                    res.update(result_path=result,result_sha256=sha_file(result),
                        parameter_readback=self.preparation["parameter_updates"],
                        qoi_observations={k:{"value":val,"unit":"K"} for k in self.preparation["qoi_readbacks"]})
                return res
        return Worker

    def test_research_hold_preserves_original_runner_exception_and_claim(self):
        from unittest.mock import patch
        from server import pc10_research
        import time
        p=self.configure_research()
        base=self.research_worker()
        class Interrupted(base):
            def solve_once(self, *, arm, started, returned, record):
                arm({"phase":"ready"})
                started({"at_ns":time.time_ns(),"phase":"call_started"})
                self.job.code=7
                self.job.exited.set()
                raise EOFError("controlled original research return lost")
        def run(*args,**kwargs):
            return self.real_runner(*args,**kwargs,worker_factory=Interrupted)
        with patch.object(pc10_research,"protected",side_effect=lambda p,sid:Path(p)), \
             patch.object(self.entry,"run_one",side_effect=run):
            final=self.entry.run(p)["production"]
        self.assertEqual(final["status"],"HOLD_ORIGINAL_NATIVE_OPERATION")
        diagnostic=final["native_diagnostic"]
        self.assertEqual(diagnostic["error"]["type"],"EOFError")
        self.assertEqual(diagnostic["error"]["frames"][-1]["function"],"solve_once")
        self.assertFalse(diagnostic["resource_released"])
        self.assertIn(final["operation_id"],final["clock"]["pending_operations"])
        self.assertEqual(ControlledWorker.created.count(final["operation_id"]),1)
        self.assertFalse(final["handoff"])

    def test_two_candidates_same_clock_lost_ack_and_restart(self):
        from unittest.mock import patch
        from server.orchestrator import ClosedLoopController
        from server import pc10_research
        p=self.configure_research()
        Worker=self.research_worker()
        hit=[]
        def lost_ack(*args,**kwargs):
            result=self.real_runner(*args,**kwargs,worker_factory=Worker)
            if args[3]["mode"]=="production" and not hit:
                hit.append(result["operation_id"])
                raise ConnectionError("controlled lost completed native reply")
            return result
        with patch.object(pc10_research,"protected",side_effect=lambda p,sid:Path(p)), \
             patch.object(self.entry,"run_one",side_effect=lost_ack):
            with self.assertRaisesRegex(ConnectionError,"lost completed"):
                self.entry.run(p)
            partial=ClosedLoopController(p.data["research"]["controller_root"]).state("P044")
            self.assertEqual(partial["budgets"]["solve_count"],0)
            result=self.entry.run(p)
            final=result["production"]
            self.assertEqual(final["status"],"CANDIDATES_COMPLETED",final)
            self.assertEqual(final["clock"]["budget_ns"],14400*10**9)
            self.assertEqual(final["clock"]["unique_intervals"],2)
            self.assertGreater(final["clock"]["verified_elapsed_ns"],0)
            self.assertEqual(len(final["candidate_archive"]),2)
            self.assertEqual(final["scientific_status"],"CONDITIONAL")
            self.assertAlmostEqual(final["best_observed"]["J"],2/3)
            self.assertTrue(final["handoff"])
            count=len(ControlledWorker.created)
            self.assertEqual(self.entry.run(p)["production"],final)
            self.assertEqual(len(ControlledWorker.created),count)
            reopened=ClosedLoopController(p.data["research"]["controller_root"]).state("P044")
            self.assertEqual(reopened["budgets"]["solve_count"],2)
            self.assertEqual(ControlledWorker.created.count(hit[0]),1)
            from server import pc10_progress
            with patch.object(pc10_progress,"protected",side_effect=lambda p,sid:Path(p)):
                progress=pc10_progress.progress(p)
            self.assertEqual(progress["evidence_status"],"ORIGINAL_LEDGER_READBACK")
            self.assertEqual(progress["counts"]["submitted_observed"],2)
            self.assertEqual(progress["counts"]["native_terminal_observed"],2)
            self.assertEqual(progress["counts"]["comparable_results_observed"],2)
            self.assertEqual(progress["counts"]["strict_numeric_target_met"],1)
            self.assertIsNone(progress["counts"]["independent_scientific_pass"])


    def test_original_exhausted_clock_archives_and_does_not_submit(self):
        from unittest.mock import patch
        from server import pc10_research
        p=self.configure_research(exhausted=True)
        with patch.object(pc10_research,"protected",side_effect=lambda p,sid:Path(p)):
            result=self.entry.run(p)
        final=result["production"]
        self.assertEqual(final["status"],"BUDGET_EXHAUSTED")
        self.assertEqual(final["clock"]["remaining_settled_ns"],0)
        self.assertEqual(final["clock"]["verified_elapsed_ns"],14400*10**9)
        self.assertEqual(final["candidate_archive"],{})
        self.assertTrue(final["handoff"])
        self.assertEqual(len(ControlledWorker.created),2)

    def test_scoped_candidate_outside_range_rejected(self):
        from server.pc10_research import planned_trials
        p=self.configure_research()
        self.assertEqual(len(planned_trials(p.data)),2)
        changed=copy.deepcopy(p.data)
        changed["research"]["parameter_bindings"]["velocity"]["range"]=[.8,1.2]
        with self.assertRaises(PermissionError):
            validate_policy(changed)

    def test_queue_handoff_uses_only_original_authorized_policies(self):
        # Full commercial queue remains a site test. These are actual queue
        # validation/dispatch calls with controlled policy/run readbacks.
        from unittest.mock import patch
        from types import SimpleNamespace
        from server.pc10_native_policy import sha_file
        p=self.configure_research()
        q=copy.deepcopy(p.data)
        q["clock_contract"]["case_id"]="P045"
        q["production"]["case_id"]="P045"
        q["production_clock"]=str(self.root/"next-clock.sqlite")
        q["audit_dir"]=str(self.root/"next-audit")
        for op in [*q["fixtures"],q["production"]]:
            op["operation_id"]+=":next"
            op["run_id"]+=":next"
            for key in ("result_path","progress_path"):
                path=Path(op["preparation"][key])
                op["preparation"][key]=str(path.with_name("next-"+path.name))
        policies=[]
        for i,data in enumerate((p.data,q)):
            path=self.root/("queue-policy%d.json"%i)
            path.write_text(json.dumps(data))
            policies.append(SimpleNamespace(path=path,data=data,sha=sha_file(path),recheck=lambda:None,
                effective_submission_window_ns=lambda data=data:data["submission_window_expires_ns"]))
        queue=self.root/"queue.json"
        queue.write_text(json.dumps({"schema":"pc10-research-queue/1",
            "policies":[{"path":str(x.path),"sha256":x.sha} for x in policies]}))
        with patch.object(self.entry,"windows_admin",return_value={"sid":p.sid}), \
             patch.object(self.entry,"LocalPolicy",side_effect=lambda path, **kwargs:next(x for x in policies if x.path==Path(path))), \
             patch.object(self.entry,"run",side_effect=[{"production":{"handoff":True}},{"production":{"handoff":True}}]) as run:
            result=self.entry.run_queue(queue)
            self.assertEqual(result["status"],"QUEUE_COMPLETE")
            self.assertEqual([x["case_id"] for x in result["cases"]],["P044","P045"])
            self.assertEqual(run.call_count,2)
        with patch.object(self.entry,"windows_admin",return_value={"sid":p.sid}), \
             patch.object(self.entry,"LocalPolicy",side_effect=lambda path, **kwargs:next(x for x in policies if x.path==Path(path))), \
             patch.object(self.entry,"run",return_value={"production":{"handoff":False}}) as run:
            self.assertEqual(self.entry.run_queue(queue)["status"],"QUEUE_HOLD")
            self.assertEqual(run.call_count,1)
        def renew_first_only(_):
            policies[0].effective_submission_window_ns = lambda: q["submission_window_expires_ns"] + 2
            return {"production": {"handoff": True}}
        with patch.object(self.entry, "windows_admin", return_value={"sid": p.sid}), \
             patch.object(self.entry, "LocalPolicy", side_effect=lambda path, **kwargs: next(x for x in policies if x.path == Path(path))), \
             patch.object(self.entry, "run", side_effect=renew_first_only) as dispatch:
            with self.assertRaisesRegex(PermissionError, "queue effective management windows differ"):
                self.entry.run_queue(queue)
            self.assertEqual(dispatch.call_count, 1)
        policies[0].effective_submission_window_ns = lambda: p.data["submission_window_expires_ns"]
        # Identical registered windows are not sufficient when one policy
        # has a different attached management authorization.
        policies[1].effective_submission_window_ns = lambda: q["submission_window_expires_ns"] + 1
        with patch.object(self.entry,"windows_admin",return_value={"sid":p.sid}), \
             patch.object(self.entry,"LocalPolicy",side_effect=lambda path, **kwargs:next(x for x in policies if x.path==Path(path))), \
             patch.object(self.entry,"run") as run:
            with self.assertRaisesRegex(PermissionError,"queue effective management windows differ"):
                self.entry.run_queue(queue)
            run.assert_not_called()


    def test_busy_owned_claim_releases_then_original_fixture_runs(self):
        from unittest.mock import patch
        p=self.policy
        c, check=self.entry.open_domain(p)
        expected={"pid":4321,"birth_ns":123,"sid":p.sid}
        old=c.reserve("other-op",{"scope":{"resource_id":c.resource_id,
                        "expires_ns":time.time_ns()+10**12}},"other-owner","native_fixture")
        c.transition(old["job_id"],old["owner"],"launching")
        c.transition(old["job_id"],old["owner"],"running",details={"worker":expected})
        def settle(_delay):
            c.release(old["job_id"],old["owner"],{"native_stopped":True,"evidence":{"controlled":True}})
        with patch.object(self.entry,"_observe_busy_worker",return_value=expected) as observe, \
             patch.object(self.entry.time,"sleep",side_effect=settle):
            result=self.real_runner(p,c,check,p.data["fixtures"][0],worker_factory=ControlledWorker)
        self.assertEqual(result["status"],"OBSERVATION_COMPLETE")
        self.assertEqual(observe.call_count,1)
        self.assertTrue(c.get(job_id=old["job_id"])["released"])
        self.assertEqual(len(ControlledWorker.created),1)
        self.assertFalse(Path(p.data["production_clock"]).exists())

    def test_waits_for_original_reserved_launching_and_stopping_transition(self):
        from unittest.mock import patch
        p=self.policy
        c,_=self.entry.open_domain(p)
        row=c.reserve("transition-op",{"scope":{"resource_id":c.resource_id,
                         "expires_ns":time.time_ns()+10**12}},"owner","native_fixture")
        expected={"pid":4321,"birth_ns":123,"sid":p.sid}
        def launch(_):
            c.transition(row["job_id"],"owner","launching")
        with patch.object(self.entry.time,"sleep",side_effect=launch):
            self.assertEqual(self.entry.wait_for_known_claim(p,c),row["job_id"])
        def running(_):
            c.transition(row["job_id"],"owner","running",details={"worker":expected})
        with patch.object(self.entry.time,"sleep",side_effect=running):
            self.assertEqual(self.entry.wait_for_known_claim(p,c),row["job_id"])
        c.transition(row["job_id"],"owner","stopping")
        with patch.object(self.entry.time,"sleep",return_value=None):
            with self.assertRaisesRegex(PermissionError,"transition not confirmed"):
                self.entry.wait_for_known_claim(p,c)
        self.assertFalse(c.get(job_id=row["job_id"])["released"])
        def release(_):
            c.release(row["job_id"],"owner",{"native_stopped":True,"evidence":{"controlled":True}})
        with patch.object(self.entry.time,"sleep",side_effect=release):
            self.assertEqual(self.entry.wait_for_known_claim(p,c),row["job_id"])
        self.assertTrue(c.get(job_id=row["job_id"])["released"])

    def test_unknown_busy_claim_does_not_start_or_release(self):
        p=self.policy
        c, check=self.entry.open_domain(p)
        old=c.reserve("unknown",{},"other-owner","native_fixture")
        with self.assertRaisesRegex(PermissionError,"no verified live local owner"):
            self.real_runner(p,c,check,p.data["fixtures"][0],worker_factory=ControlledWorker)
        self.assertFalse(c.get(job_id=old["job_id"])["released"])
        self.assertEqual(len(c.inspect()),1)
        self.assertEqual(ControlledWorker.created,[])

    def test_queue_distinct_explicit_task_lifetimes(self):
        from unittest.mock import patch
        from types import SimpleNamespace
        from server.pc10_native_policy import sha_file
        from server.review_authority import content_digest
        p=self.configure_research()
        policies=[]
        for i in range(2):
            data=copy.deepcopy(p.data)
            case="case"+str(i)
            data["clock_contract"]["case_id"]=case
            data["production"]["case_id"]=case
            data["production_clock"]=str(self.root/("clock"+str(i)))
            data["audit_dir"]=str(self.root/("audit"+str(i)))
            data["submission_window_expires_ns"]=None
            data["authorization_expires_ns"]=time.time_ns()+(i+1)*10**12
            for op in [*data["fixtures"],data["production"]]:
                op["operation_id"]+=":"+case
                op["run_id"]+=":"+case
                for key in ("result_path","progress_path"):
                    path=Path(op["preparation"][key])
                    op["preparation"][key]=str(path.with_name(case+"-"+path.name))
            receipt=dict(current_admission=dict(schema="current-resource-admission/task/1",
                resource_id=data["resource_id"],host=data["host"],roots=data["roots"],
                authorization_expires_ns=data["authorization_expires_ns"]),
                enrollment_binding=dict(case_id=case,clock_contract_sha256=content_digest(data["clock_contract"])))
            path=self.root/(case+".json")
            path.write_text(json.dumps(data))
            policies.append(SimpleNamespace(path=path,data=data,receipt=receipt,sha=sha_file(path),
                recheck=lambda:None,effective_submission_window_ns=lambda data=data:data["authorization_expires_ns"]))
        queue=self.root/"lifetime-queue.json"
        queue.write_text(json.dumps(dict(schema="pc10-research-queue/1",policies=[
            dict(path=str(x.path),sha256=x.sha) for x in policies])))
        with patch.object(self.entry,"windows_admin",return_value={"sid":p.sid}), \
             patch.object(self.entry,"LocalPolicy",side_effect=lambda path, **kwargs:next(x for x in policies if x.path==Path(path))), \
             patch.object(self.entry,"run",return_value={"production":{"handoff":True}}) as dispatch:
            self.assertEqual(self.entry.run_queue(queue)["status"],"QUEUE_COMPLETE")
            self.assertEqual(dispatch.call_count,2)
        # A later task has become ineligible; inspection does not authorize
        # it, but the first valid case must still be dispatched.
        def load(path, *, observation_only=False):
            item=next(x for x in policies if x.path==Path(path))
            if item is policies[1] and not observation_only:
                raise PermissionError("actual task authorization expired")
            return item
        with patch.object(self.entry,"windows_admin",return_value={"sid":p.sid}), \
             patch.object(self.entry,"LocalPolicy",side_effect=load), \
             patch.object(self.entry,"run",return_value={"production":{"handoff":True}}) as dispatch:
            result=self.entry.run_queue(queue)
            self.assertEqual(result["status"],"QUEUE_HOLD")
            self.assertTrue(result["blocked_before_dispatch"])
            self.assertEqual(result["next_case"],"case1")
            self.assertEqual(dispatch.call_count,1)
            self.assertEqual(result["cases"][0]["case_id"],"case0")

    def test_attach_actual_review_preserves_immutable_policy_and_reuses_fixtures(self):
        from server.review_authority import content_digest
        from server.pc10_native_policy import sha_file
        p=self.policy
        first=self.entry.run(p)
        self.assertEqual(first["status"],"PHASE_CONTRACT_UNVERIFIED")
        self.assertFalse(Path(p.data["production_clock"]).exists())
        evidence=self.root/"phase-observation.txt"
        evidence.write_text("synthetic fixture evidence, not COMSOL approval")
        review=self.root/"phase.json"
        record={"method":"COMSOL_RUNALL_CALL","decision":"ORIGINAL_CONTRACT_PHASE_VERIFIED",
                "contract_sha256":p.data["clock_contract"]["contract_sha256"],
                "production_mph_sha256":p.data["production"]["preparation"]["mph_sha256"],
                "source_sha256":p.data["source_sha256"],"worker_python_sha256":p.data["worker_python_sha256"],
                "fixture_digests":[content_digest(r) for r in first["fixtures"]],
                "vendor_build":"test-build","production_solver_tag":"sol1","reviewer":"synthetic only",
                "phase_observations":[{"path":str(evidence),"sha256":sha_file(evidence)}]}
        review.write_text(json.dumps(dict(record,contract_sha256="f"*64)))
        with self.assertRaises(PermissionError):
            self.entry.attach_phase_review(p,review)
        self.assertFalse((p.audit/"attached-phase-review.json").exists())
        review.write_text(json.dumps(record))
        old_bytes=p.path.read_bytes()
        attached=self.entry.attach_phase_review(p,review)
        self.assertEqual(attached["status"],"PHASE_REVIEW_ATTACHED")
        self.assertEqual(self.entry.attach_phase_review(p,review),attached)
        self.assertIsNone(p.data["phase_review"])
        self.assertEqual(p.path.read_bytes(),old_bytes)
        self.assertEqual(len(ControlledWorker.created),2)
        self.assertFalse(Path(p.data["production_clock"]).exists())
        result=self.entry.run(p)
        self.assertEqual(result["production"]["status"],"OBSERVATION_COMPLETE")
        self.assertEqual(len(ControlledWorker.created),3)
        self.assertEqual(result["production"]["case_clock"]["budget_ns"],14400*10**9)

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

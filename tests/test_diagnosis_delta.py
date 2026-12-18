"""Offline observations replayed on the scientific entry. No solver."""

import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

import test_science_workflow as fx
from server.round_events import converged
from server.science_review import evaluate


class Diagnostic(unittest.TestCase):
    def setUp(self):
        self.f = fx.Workflow()
        self.f.setUp()
        self.addCleanup(self.f.doCleanups)

    def test_save_failure(self):
        f = self.f
        f.row.update(
            state="FAILED",
            solver="fluent",
            returned={"iteration_limit": 450, "iteration_delta": 450},
        )
        result = f.go(built=True)
        self.assertEqual(result["verdict"], "FAILED")
        self.assertEqual(result["metrics"]["T"]["status"], "NOT_RUN")
        self.assertEqual(
            [x["domain"] for x in result["queue"]],
            ["solver", "numerics", "metric", "thermal"],
        )
        self.assertIn("自动存档", result["next"][0])
        self.assertTrue(all(item["read_only"] for item in result["queue"]))
        f.go()
        self.assertEqual(f.calls, 1)

    def test_cap(self):
        f = self.f
        f.row.update(
            solver="fluent",
            returned={"iteration_limit": 600, "iteration_delta": 600},
            readback={"raw": [{"T": [100]}]},
        )
        result = f.go(built=True)
        self.assertEqual(result["verdict"], "REVIEW")
        self.assertEqual(result["queue"][0]["domain"], "numerics")

    def test_transaction_timeout(self):
        f = self.f
        f.row.update(state="TIMEOUT")
        result = f.go(built=True)
        self.assertEqual(result["verdict"], "TIMEOUT")
        self.assertIn("不再提交", result["next"][0])

    def test_real_line(self):
        with TemporaryDirectory() as folder:
            log = Path(folder) / "run.trn"
            row = {"folder": folder, "solver": "fluent"}
            for message, expected in [
                ("!  135 solution is converged", True),
                ("135 solution is NOT converged", False),
                ("echo: solution is converged", False),
            ]:
                log.write_text(message)
                from server.round_events import _matches
                self.assertEqual(_matches(message, 135), expected)
                self.assertFalse(converged(row))  # unbound directory files never count

    def test_component(self):
        f = self.f
        f.row.update(solver="fluent", readback={"raw": [{"T": [295.72137, 0]}]})
        m = f.doc["metrics"]["T"]
        for index, source, expected in [
            (0, None, "MISSING"),
            (False, "ref", "MISSING"),
            (2, "ref", "MISSING"),
            (0, "ref", "FAIL"),
        ]:
            m.update(component=index, component_source=source)
            self.assertEqual(evaluate({"T": m}, f.row)["T"]["status"], expected)

    def test_missing_never_fits(self):
        f = self.f
        f.doc["diagnosis"] = {"domain": "calibration", "evidence": "prior"}
        f.row["readback"] = {}
        self.assertEqual([x["domain"] for x in f.go(built=True)["queue"]], ["metric"])

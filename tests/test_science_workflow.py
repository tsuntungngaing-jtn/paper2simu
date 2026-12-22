"""Offline project CLI plus synthetic native receipts. Never launch a vendor."""

import hashlib
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from server import science_workflow as wf
from server.science_inputs import reconstruct, topology
from server.science_review import evaluate

ROOT = Path(__file__).resolve().parents[1]
METRIC = {
    "unit": "K",
    "definition": "surface average",
    "source": "Table 1",
    "reference": 100,
}


class Workflow(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.path = self.root / "task.json"
        self.doc = {
            "paper": "heat",
            "case_id": "A",
            "metrics": {"T": dict(METRIC)},
            "model": {"required": ["wall"], "built": {"wall": "build log"}},
            "physics": {"wall": "flux"},
            "plan": "plan.json",
            "inputs": {
                "x": {"options": [{"kind": "reported", "value": 2, "source": "p3"}]}
            },
        }
        self.plan = {"paper": "heat", "case_id": "A", "recipe": "NativeRecipe.java"}
        self.write("plan.json", self.plan)
        (self.root / "NativeRecipe.java").write_bytes(b"offline")
        self.row = {
            "state": "CLOSED",
            "solver": "comsol",
            "exit_code": 0,
            "active_at_close": 0,
            "input_sha256": hashlib.sha256(b"offline").hexdigest(),
            "submissions": 1,
            "first_submit_ns": 123,
            "readback": {"quantities": {"T": {"reopened": 114}}},
        }
        self.current = {"state": "NOT_STARTED"}
        self.calls = 0

    def mock(self, path, status=False):
        if not status:
            self.calls += 1
            self.current = self.row
        return [self.current]

    def write(self, key, value):
        (self.root / key).write_text(json.dumps(value), encoding="utf8")

    def go(self, execute=True, built=False):
        self.write("task.json", self.doc)
        with patch.object(wf.local_cases, "run", self.mock):
            return wf.run(self.path, execute, built)[0]

    def test_cli_offline(self):
        self.doc.update(environment_block="offline", paper_file="paper.txt")
        (self.root / "paper.txt").write_text(
            "Fig. 1. cavity\fTable 3 values\f", encoding="utf8"
        )
        self.write("task.json", self.doc)
        for _ in range(2):
            out = subprocess.check_output(
                [
                    sys.executable,
                    "-I",
                    "-B",
                    "-X",
                    "utf8",
                    str(ROOT / "scripts/project_cli.py"),
                    "workflow",
                    str(self.path),
                ],
                cwd=self.root,
            )
        path = Path(json.loads(out)["report"])
        r = wf.read(path.with_suffix(".json"))
        self.assertEqual(
            r["discovered"],
            {
                "pages": ["p1", "p2", "p3"],
                "visual": ["p3"],
                "figures": ["p1/1"],
                "tables": ["p2/3"],
            },
        )
        self.assertEqual(len(r["stages"]), 13)
        self.assertEqual(len(list((path.parent / "history").glob("*.json"))), 2)
        self.assertTrue((path.parent / "index.html").is_file())
        self.assertEqual(r["submitted"], 0)

    def test_bound_success_stop(self):
        self.assertEqual(self.go(built=True)["verdict"], "PASS")
        self.assertEqual(self.go()["queue"], [])
        self.assertEqual(self.calls, 1)
        self.doc["metrics"]["T"]["reference"] = 112
        self.assertEqual(self.go()["verdict"], "INPUT_CHANGED")

    def test_auxiliary_rise_cannot_override_frozen_temperature(self):
        self.doc["metrics"]["T"]["reference"] = 310
        # Against 300 K, the rise is 20 K vs 10 K. Only T was requested.
        self.row["readback"]["quantities"] = {
            "T": {"reopened": 320}, "rise": {"reopened": 20}
        }
        report = self.go(built=True)
        self.assertEqual(set(report["metrics"]), {"T"})
        self.assertEqual(report["verdict"], "PASS")
        self.assertEqual(report["queue"], [])
        self.assertIsNone(wf.continue_authorized(self.path, report, True))
        self.doc["metrics"]["rise"] = dict(METRIC, reference=10)
        self.assertEqual(self.go()["verdict"], "INPUT_CHANGED")
        self.assertEqual(self.calls, 1)

    def test_unbound_history(self):
        self.current = self.row
        for value in (114, 115, 175):
            self.row["readback"]["quantities"]["T"]["reopened"] = value
            report = self.go()
            self.assertEqual(report["verdict"], "POSTHOC")
            self.assertEqual(report["metrics"]["T"]["status"], "NOT_RUN")
            comparison = report["diagnostic_comparisons"]["T"]
            self.assertEqual(comparison["actual"], value)
            self.assertFalse({"status", "error"} & comparison.keys())
            self.assertEqual(report["queue"], [])
            self.assertEqual([s["status"] for s in report["stages"]
                              if s["owner"] == "A07"], ["NOT_RUN"])
            self.assertIsNone(wf.continue_authorized(self.path, report, True))
        self.assertEqual(self.calls, 0)

    def test_failed_metrics(self):
        self.row["readback"]["quantities"]["T"]["reopened"] = 115
        self.doc["attempts"] = {"case": {"outcome": "ruled_out", "evidence": "checked"}}
        report = self.go(built=True)
        self.assertEqual(report["verdict"], "REVIEW")
        self.assertEqual(report["queue"][0]["domain"], "metric")
        self.assertIn("repair:metric", report["searches"])

    def test_missing_metric(self):
        self.doc["metrics"]["U"] = dict(METRIC)
        report = self.go(built=True)
        self.assertEqual(report["metrics"]["U"]["status"], "MISSING")
        self.assertEqual(report["verdict"], "REVIEW")

    def test_timeout(self):
        self.row.update(state="TIMEOUT", exit_code=124)
        self.assertEqual(self.go(built=True)["verdict"], "TIMEOUT")
        self.go()
        self.assertEqual(self.calls, 1)

    def test_changed_input(self):
        self.go(False, True)
        self.doc["inputs"]["x"]["options"][0]["value"] = 3
        self.go()
        self.assertEqual(self.calls, 0)

    def test_identity(self):
        self.doc["case_id"] = "other"
        with self.assertRaises(ValueError):
            self.go(built=True)

    def test_synthetic_fluent(self):
        self.row.update(solver="fluent", readback={"raw": [{"T": [0.001]}]})
        m = dict(METRIC, reference=0, abs_tol=0.002)
        self.assertEqual(evaluate({"T": m}, self.row)["T"]["status"], "PASS")
        m["native_unit"] = "C"
        self.assertEqual(evaluate({"T": m}, self.row)["T"]["status"], "MISSING")
        self.row["readback"]["raw"] *= 2
        self.assertEqual(evaluate({"T": METRIC}, self.row)["T"]["status"], "MISSING")

    def test_incomplete(self):
        self.doc["model"].update(routes=[["in", "out"]])
        self.go()
        self.assertEqual(self.calls, 0)
        self.assertFalse(
            topology(
                {
                    "required": ["a"],
                    "built": {"a": "x", "b": "y", "c": "z"},
                    "routes": [["a", "c"]],
                    "links": [["a", "b"], ["b", "a"], ["b", "c"]],
                }
            )
        )

    def test_missing_abs(self):
        self.doc["metrics"]["T"].update(reference=0)
        self.go(built=True)
        self.assertEqual(self.calls, 0)

    def test_conditional(self):
        self.doc["inputs"]["x"] = {
            "positive": True,
            "domain": "material",
            "question": "density",
            "options": [
                {"kind": "reported", "source": "p2", "value": -1},
                {"kind": "assumption", "basis": "similar", "value": 2, "source": "p3"},
                {"kind": "reference", "basis": "at same T", "value": 3, "source": "p4"},
            ],
        }
        self.doc["experience"] = [
            {
                "status": "verified",
                "source": "old",
                "domain": "material",
                "method": "density fit",
                "model": "old",
            }
        ]
        self.write("base.json", {"rho": {"$input": "x"}})
        self.doc["template"] = "base.json"
        r = self.go(built=True)
        self.assertEqual(r["conditional"], ["x"])
        self.assertEqual(r["verdict"], "PASS")
        self.assertNotIn("model", r["searches"]["x"]["methods"][0])
        self.assertEqual(wf.read(next(self.root.rglob("model-*.json"))), {"rho": 3})

    def test_bad_pack(self):
        self.doc.update(packs=["missingpack"], inputs={"gap": {}})
        _, q, v = reconstruct(self.root, self.doc)
        self.assertTrue(q["gap"]["warnings"])
        self.assertFalse(v)

    def test_no_relabel(self):
        self.go(False, True)
        self.doc["inputs"]["x"]["options"][0]["value"] = 3
        with self.assertRaises(ValueError):
            self.go(built=True)
        self.assertEqual(self.calls, 0)

    def test_offline_model(self):
        self.doc["environment_block"] = "no session"
        report = self.go(built=True)
        self.assertTrue(report["model"])
        self.assertEqual(self.calls, 0)

    def test_early_failure_retry(self):
        self.row = {"state": "FAILED", "submissions": 0}
        self.go(built=True)
        self.assertEqual(self.calls, 1)
        self.go()
        self.assertEqual(self.calls, 2)

    def test_missing_physics(self):
        self.doc["physics"]["wall"] = None
        self.assertIn("physics:wall", self.go(built=True)["searches"])
        self.assertEqual(self.calls, 0)

    def test_diagnosis_order(self):
        self.doc["diagnosis"] = {"domain": "material", "evidence": "invalid density"}
        self.row["readback"]["quantities"]["T"]["reopened"] = 132
        report = self.go(built=True)
        self.assertEqual(report["queue"][0]["domain"], "material")
        self.assertTrue(report["next"][0].startswith("S12"))

    def test_calibration_routed_without_new_solve(self):
        plan = wf.read(ROOT / "examples/channel-fit.json")
        self.write("fit.json", plan)
        self.doc.update(
            calibration_plan="fit.json",
            diagnosis={"domain": "calibration", "evidence": "prior interval"},
        )
        self.row["readback"]["quantities"]["T"]["reopened"] = 130
        result = self.go(built=True)
        self.assertEqual(result["queue"][0]["budget"], plan["budget"])
        self.assertEqual(self.calls, 1)

    def test_channel_template_without_plan(self):
        self.doc = wf.read(ROOT / "examples/science-task.json")
        self.write(
            "science-template.json", wf.read(ROOT / "examples/science-template.json")
        )
        result = self.go(False)
        self.assertTrue(result["model"])
        self.assertTrue(result["searches"]["question:表达式"]["hits"])
        self.assertEqual(result["native_state"], "NOT_RUN")

    def test_same_rank(self):
        self.doc["inputs"]["x"].update(prefer="p7", rationale="same configuration")
        self.doc["inputs"]["x"]["options"].append(
            {"kind": "reported", "source": "p7", "value": 5}
        )
        result = self.go(False)
        self.assertEqual(result["inputs"]["x"]["selected"]["value"], 5)
        self.assertEqual(result["conditional"], ["x"])

    def test_research_pairing_and_trial_decisions(self):
        from server.science_report import markdown

        report = dict(paper="p", case="c", verdict="UNKNOWN", native_state="NOT_RUN",
                      submitted=0, conditional=[], model=[], next=[], stages=[],
                      inputs={}, searches={}, metrics={}, queue=[], attempts={})
        doc = dict(research_rounds=[
            dict(round=1, analysis="sensitivity", hypothesis="mixing",
                 basis="method A", trial="trial | A", objective="fixed input",
                 decision="hold <A>", unknown="cause"),
            dict(round=2, decision="recheck"),
        ])
        for blank in (None, "", {}, "  ", []):
            with self.subTest(pairing=blank):
                doc["comparison"] = blank
                out = markdown(report, doc)
                self.assertIn("未指定，禁止推断两轮改善", out)
                self.assertIn("sensitivity | mixing | method A | trial &#124; A | fixed input | hold &lt;A&gt; | cause", out)
                self.assertLess(out.index("hold"), out.index("recheck"))
        self.assertIn("same point", markdown(report, dict(comparison="same point")))

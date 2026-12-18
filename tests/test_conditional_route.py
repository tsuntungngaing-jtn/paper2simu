"""No prefilled recommendation. Native processes are synthetic Windows fixtures."""

import os
import unittest
from unittest.mock import patch

import test_improve_case as fx

from server import improve_case as loop
from server import local_cases as local
from server import science_workflow as workflow


@unittest.skipUnless(os.name == "nt", "Windows Job")
class ConditionalRoute(unittest.TestCase):
    def setUp(self):
        self.f = f = fx.Loop()
        f.setUp()
        self.addCleanup(f.doCleanups)
        del f.doc["diagnosis"]

    def test_unseeded(self):
        f = self.f
        f.baseline()
        with patch.object(local, "command", return_value=f.cmd) as launch:
            report, _ = workflow.run(f.task, False)
            first = report["queue"][0]
            self.assertEqual(first["mode"], "EXPLORE_ASSUMPTIONS")
            self.assertEqual(first["failed"], ["mean_temperature_K"])
            self.assertEqual(first["variables"]["r"]["bounds"], [0.2, 0.8])
            self.assertIn("repair:calibration", report["searches"])
            self.assertEqual(loop.run(f.task)["state"], "PROPOSED")
            launch.assert_not_called()
            r = loop.run(f.task, True)
            self.assertEqual(r["state"], "CONDITIONAL_PASS")
            self.assertEqual(r["new_submissions"], 3)
            self.assertEqual(loop.run(f.task, True)["new_submissions"], 0)
            self.assertEqual(launch.call_count, 3)

    def test_no_authority(self):
        f = self.f
        f.doc.pop("revision")
        f.baseline()
        with patch.object(local, "command", side_effect=AssertionError):
            self.assertEqual(loop.run(f.task, True)["state"], "NO_REVISION_AUTHORITY")

    def test_lead(self):
        f = self.f
        f.doc["inputs"]["r"]["labels"] = ["radius"]
        f.doc["paper_file"] = "source.txt"
        (f.f.root / "source.txt").write_text("radius = 0.5 mm")
        f.baseline()
        with patch.object(local, "command", side_effect=AssertionError):
            r = loop.run(f.task, True)
            self.assertEqual(r["state"], "DIAGNOSE")
            self.assertEqual(r["actions"][0]["source_trace"]["leads"][0]["value"], 0.5)

    def test_plan_conflict(self):
        f = self.f
        f.doc["calibration_plan"] = "fit.json"
        (f.f.root / "fit.json").write_text("{}")
        f.baseline()
        with patch.object(local, "command", side_effect=AssertionError):
            r = loop.run(f.task, True)
            self.assertEqual(r["state"], "DIAGNOSE")
            self.assertTrue(r["actions"][0]["read_only"])

    def test_conflict_without_guess(self):
        f = self.f
        f.doc["inputs"]["wall"] = {
            "unit": "K",
            "options": [
                {"kind": "reported", "value": 300, "source": "table"},
                {"kind": "reported", "value": 330, "source": "text"},
            ],
        }
        f.doc["diagnosis"] = {"domain": "calibration", "evidence": "suspected"}
        f.baseline()
        with patch.object(local, "command", side_effect=AssertionError):
            r = loop.run(f.task, True)
            self.assertEqual(r["state"], "DIAGNOSE")
            self.assertIn("原文冲突", r["actions"][0]["action"])

    def test_observation(self):
        f = self.f
        f.doc["diagnostic_readbacks"] = {
            "mean_temperature_K": {
                "domain": "thermal",
                "reference": 120,
                "unit": "K",
                "definition": "fixture",
                "source": "fixture",
                "abs_tol": 1,
            }
        }
        f.baseline()
        with patch.object(local, "command", side_effect=AssertionError):
            r = loop.run(f.task, True)
            self.assertEqual(r["state"], "DIAGNOSE")
            self.assertEqual(r["actions"][0]["domain"], "thermal")
            key = r["actions"][0]["observation_id"]
            del f.doc["diagnostic_readbacks"]
            f.write()
            self.assertEqual(loop.run(f.task, True)["actions"][0]["domain"], "thermal")
            resolved = {"outcome": "ruled_out", "evidence": "synthetic measurement audit"}
            f.doc["attempts"] = {
                key: resolved,
                "geometry": {"outcome": "confirmed", "evidence": "wrong radius"}
            }
            f.write()
            self.assertEqual(loop.run(f.task, True)["actions"][0]["domain"], "geometry")
            f.doc["attempts"] = {key: resolved}
            f.doc["diagnosis"] = {"domain": "material", "evidence": "density mismatch"}
            f.write()
            self.assertEqual(loop.run(f.task, True)["actions"][0]["domain"], "material")

    def test_no_baseline_or_scope(self):
        f = self.f
        f.write()
        with patch.object(local, "command", side_effect=AssertionError):
            self.assertEqual(loop.run(f.task, True)["new_submissions"], 0)
        f.doc.pop("improvement")
        f.baseline()
        with patch.object(local, "command", side_effect=AssertionError):
            self.assertEqual(loop.run(f.task, True)["state"], "DIAGNOSE")

    def test_no_reentry(self):
        f = self.f
        f.baseline()
        with patch.object(local, "command", side_effect=AssertionError):
            f.doc["attempts"] = {
                "calibration": {"outcome": "ineffective", "evidence": "prior trial"}
            }
            f.write()
            self.assertEqual(loop.run(f.task, True)["state"], "DIAGNOSE")
            f.doc.pop("attempts")
            f.doc["metrics"]["mean_temperature_K"]["reference"] = 140
            f.write()
            self.assertEqual(loop.run(f.task, True)["state"], "INPUT_CHANGED")

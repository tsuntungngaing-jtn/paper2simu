"""Paired counterexamples from the frozen 07 review. No commercial launch."""
import json
import os
import unittest
from pathlib import Path
from unittest.mock import patch

import test_case_revision as revfx
import test_improve_case as improvefx
import test_science_workflow as sci
from server import case_revision, improve_case, local_cases, round_events
from server.science_inputs import reconstruct


class Evidence(unittest.TestCase):
    def setUp(self):
        self.f = f = sci.Workflow()
        f.setUp()
        self.addCleanup(f.doCleanups)

    def test_source(self):
        f = self.f
        (f.root / "paper.txt").write_text(
            "2.4 Validation Table 1 Drummond silicon HFE7100 diameter 150 um\f"
            "Fig.8 main text diameter 800 um")
        spec = dict(unit="um", labels=["diameter"])
        doc = dict(case_id="024-Fig8", paper_file="paper.txt", inputs={"d": spec})
        def decision():
            return reconstruct(f.root, doc)[0]["d"]
        bad, good = decision()["source_trace"]["leads"]
        spec["label_review"] = dict(verified=True, lead=bad, basis="Table 1")
        self.assertIsNone(decision()["selected"])
        spec["label_review"].update(lead=good, basis="Fig.8")
        self.assertEqual(decision()["selected"]["value"], 800)

    def test_foreign(self):
        f = self.f
        f.row.update(folder=str(f.root), solver="fluent",
                     returned=dict(iteration_limit=450, iteration_delta=450))
        (f.root / "unrelated.trn").write_text("operation_id=other\n! 450 solution is converged")
        self.assertFalse(round_events.converged(f.row))

    def test_heat(self):
        f = self.f
        f.doc["diagnostic_readbacks"] = dict(wall=dict(
            unit="kW", domain="thermal", compare_key="enthalpy", abs_tol=.1,
            definition="same control volume", source="synthetic"))
        f.doc["metrics"] = dict(Nu=dict(sci.METRIC, unit="1", reference=76))
        f.row.update(solver="fluent", readback={"raw":[dict(Nu=[76],wall=[75.185],enthalpy=[3.783])]})
        result = f.go(built=True)
        self.assertEqual(result["verdict"], "REVIEW")
        self.assertEqual(result["queue"][0]["domain"], "thermal")
        self.assertEqual(result["metrics"]["Nu"]["status"], "NOT_RUN")

    def test_saved_digest(self):
        f = self.f
        f.row.update(folder=str(f.root), solver="fluent",
                     readback=dict(raw=[dict(T=[100])]), saved={})
        for name in ("result.cas.h5", "result.dat.h5"):
            (f.root/name).write_bytes(b"saved")
            f.row["saved"][name] = local_cases.fr._hash(f.root/name)
        self.assertEqual(f.go(built=True)["verdict"], "PASS")
        (f.root/"result.dat.h5").write_bytes(b"changed")
        self.assertEqual(f.go()["verdict"], "REVIEW")

    @unittest.skipUnless(os.name == "nt", "Windows Job")
    def test_history(self):
        f = improvefx.Loop()
        f.setUp()
        self.addCleanup(f.doCleanups)
        f.doc.pop("diagnosis")
        spec = f.doc["inputs"]["r"]
        spec["options"] = [dict(kind="reported", value=.4, source="paper")]
        f.baseline()
        (f.folder/"history").rename(f.folder/"aside")
        del spec["options"]
        f.write()
        self.assertEqual(improve_case.run(f.task)["state"], "PROTECTED_INPUT")

    @unittest.skipUnless(os.name == "nt", "Windows Job")
    def test_stop(self):
        f = revfx.Revisions()
        f.setUp()
        self.addCleanup(f.doCleanups)
        f.baseline(True)
        original = json.loads(f.proof.read_bytes())
        self.assertEqual(case_revision.run(f.f.path, False, f.task)["state"], "REVISION_READY")
        for key, bad in dict(job_id="unrelated", operation_id="other", case_id="wrong",
                             deadline_ns=1, job_created=1, input_sha256="0"*64,
                             log_sha256="f"*64, exit_code=0).items():
            with self.subTest(key=key):
                f.proof.write_text(json.dumps(dict(original, **{key:bad})))
                with self.assertRaises(ValueError):
                    case_revision.run(f.f.path, False, f.task)

    @unittest.skipUnless(os.name == "nt", "Windows Job")
    def test_mutated_snapshot(self):
        f = improvefx.Loop()
        f.setUp()
        self.addCleanup(f.doCleanups)
        f.baseline()
        pin = f.folder / "submitted.json"
        record = json.loads(pin.read_bytes())
        record["adjustable"]["r"]["bounds"][1] = 2
        pin.write_text(json.dumps(record))
        self.assertEqual(improve_case.run(f.task)["state"], "INPUT_CHANGED")

    def test_receipt(self):
        target = Path("returned.json")
        with patch.object(local_cases.fr, "read", side_effect=[PermissionError(), {"ok":1}]) as read:
            self.assertEqual(local_cases._receipt(target, {}), {"ok":1})
            self.assertEqual(read.call_count, 2)
        with patch.object(local_cases.fr, "read", side_effect=PermissionError()) as read:
            with self.assertRaises(PermissionError):
                local_cases._receipt(target, {})
            self.assertEqual(read.call_count, 6)

import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from server.science_inputs import reconstruct


class ReferenceUse(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.spec = {
            "unit": "mm",
            "domain": "geometry",
            "question": "水力直径 hydraulic diameter",
            "options": [
                {
                    "kind": "assumption",
                    "source": n,
                    "value": i,
                    "basis": "synthetic geometry",
                }
                for i, n in enumerate(("A", "B"), 1)
            ],
        }
        self.doc = {"paper": "synthetic", "case_id": "test", "inputs": {"D": self.spec}}
        self.a, self.b = self.spec["options"]

    def review(self):
        hit = reconstruct(self.root, self.doc)[1]["D"]["hits"][0]
        self.assertEqual(hit["id"], "ED")
        self.b["review"] = dict(
            status="verified",
            value=2,
            unit="mm",
            applicability="synthetic wet perimeter",
            **{k: hit[k] for k in ("pack", "id", "source_sha256", "locator")},
        )

    def test_untouched(self):
        d, q, v = reconstruct(self.root, self.doc)
        self.assertEqual(v["D"], 1)
        self.assertTrue(q["D"]["page_leads"])
        self.assertTrue(all(h["use"] == "locator_only" for h in q["D"]["page_leads"]))
        self.assertEqual(d["D"]["reference_use"]["status"], "NO_REVIEW_APPLIED")

    def test_no_hit(self):
        self.spec.update(question="XYZZY", domain="material", options=[])
        _d, q, v = reconstruct(self.root, self.doc)
        self.assertFalse(v)
        self.assertTrue(q["D"]["fallback"])
        self.assertFalse(q["D"]["hits"])

    def test_stale_review(self):
        self.review()
        for key in self.b["review"]:
            old = self.b["review"][key]
            self.b["review"][key] = None
            self.assertEqual(reconstruct(self.root, self.doc)[2]["D"], 1, key)
            self.b["review"][key] = old

    def test_locked(self):
        self.review()
        for kind in ("reported", "derived"):
            self.a["kind"] = kind
            self.assertEqual(reconstruct(self.root, self.doc)[2]["D"], 1)
        self.a["kind"] = "assumption"
        self.spec.update(prefer="A", rationale="matching configuration")
        self.assertEqual(reconstruct(self.root, self.doc)[2]["D"], 1)

    def test_cli(self):
        self.review()
        task = self.root / "task.json"
        task.write_text(json.dumps(self.doc))
        cli = Path(__file__).resolve().parents[1] / "scripts/project_cli.py"
        raw = subprocess.check_output(
            [sys.executable, "-I", "-B", "-X", "utf8", str(cli), "workflow", str(task)],
            cwd=self.root,
        )
        report = Path(json.loads(raw)["report"])
        data = json.loads(report.with_suffix(".json").read_bytes())
        self.assertEqual(data["submitted"], 0)
        self.assertIn("REVIEW_APPLIED", report.read_text(encoding="utf8"))
        self.assertEqual(
            json.loads((report.parent / data["model"]).read_bytes()), {"D": 2}
        )

import json
import os
import subprocess
import sys
import tempfile
import unittest
from importlib.util import find_spec
from pathlib import Path

from server.science_inputs import reconstruct


class Recovery(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.paper = self.root / "paper.txt"
        self.paper.write_text("Base = 5 mm²\nBase = 3 mM\nBase = 9 mm/s\fBase = 1 mm", encoding="utf-8")
        self.bounds = {
            "lower": 0.2,
            "upper": 0.6,
            "initial": 0.4,
            "unit": "mm",
            "source": "test",
            "basis": "clearance",
        }
        self.spec = {
            "unit": "mm",
            "positive": True,
            "labels": ["Base"],
            "assumed_range": self.bounds,
        }
        self.doc = {
            "inputs": {"x": self.spec},
            "case_id": "A",
            "paper": "fixture",
            "paper_file": self.paper.name,
        }

    def decision(self):
        return reconstruct(self.root, self.doc)[0]["x"]

    def test_lead_then_review(self):
        d = self.decision()
        self.assertEqual(d["variable"]["bounds"], [0.2, 0.6])
        (lead,) = d["source_trace"]["leads"]
        self.assertEqual(lead["page"], 2)
        self.spec["label_review"] = {
            "lead": lead,
            "verified": True,
            "basis": "same test drawing",
        }
        d = self.decision()
        self.assertEqual(d["selected"]["value"], 1)
        self.assertIsNone(d["variable"])
        self.assertEqual(d["alternatives"][0]["value"], 0.4)
        self.doc["case_id"] = "B"
        self.assertEqual(
            self.decision()["source_trace"]["review"], "STALE_OR_INCOMPLETE"
        )
        self.doc["case_id"] = "A"
        self.paper.write_text("changed\fBase = 1 mm")
        self.assertEqual(self.decision()["selected"]["value"], 0.4)

    def test_null_range_and_existing_option(self):
        self.spec.update(
            assumed_range=None,
            options=[{"kind": "reported", "source": "paper", "value": 1}],
        )
        self.assertIsNone(self.decision()["variable"])

    def test_invalid_bounds(self):
        for k, v in [
            ("initial", True),
            ("lower", -1),
            ("upper", 0.3),
            ("unit", "m"),
            ("source", ""),
            ("basis", ""),
        ]:
            self.spec["assumed_range"] = {**self.bounds, k: v}
            self.assertIsNone(self.decision()["selected"], k)

    def test_physical_rejection(self):
        self.spec["options"] = [
            {"value": -1952.77, "kind": "reported", "source": "typo"}
        ]
        d = self.decision()
        self.assertEqual(d["selected"]["kind"], "assumption")
        self.assertEqual(len(d["rejected"]), 1)
        for k in ["reported", "derived"]:
            self.spec["options"] = [
                {"value": 1, "kind": k, "source": "paper", "basis": "unique"}
            ]
            self.assertIsNone(self.decision()["variable"])

    def workflow(self):
        path = self.root / "task.json"
        path.write_text(json.dumps(self.doc))
        cli = Path(__file__).resolve().parents[1] / "scripts/project_cli.py"
        result = json.loads(
            subprocess.check_output(
                [
                    sys.executable,
                    "-I",
                    "-B",
                    "-X",
                    "utf8",
                    str(cli),
                    "workflow",
                    str(path),
                ],
                cwd=self.root,
            )
        )
        p = Path(result["report"]).with_suffix(".json")
        r = json.loads(p.read_bytes())
        self.assertEqual(r["submitted"], 0)
        return r, json.loads((p.parent / r["model"]).read_bytes())

    def test_conditional_cli(self):
        self.spec["source_pages"] = [1]
        r, m = self.workflow()
        self.assertEqual(m, {"x": 0.4})
        self.assertFalse(r["inputs"]["x"]["source_trace"]["leads"])

    @unittest.skipUnless(
        find_spec("pymupdf") and os.environ.get("TESSDATA_PREFIX"), "local OCR data"
    )
    def test_mixed_pdf_cli(self):
        import pymupdf

        with pymupdf.open() as doc, pymupdf.open() as image:
            p = image.new_page(width=360, height=90)
            p.insert_text((28, 52), "Base thickness = 1 mm", fontsize=24)
            pg = doc.new_page(width=420, height=220)
            pg.insert_text((30, 38), "Microchannel example - synthetic fixture")
            pg.insert_image(
                pymupdf.Rect(30, 56, 390, 146), stream=p.get_pixmap(dpi=200).tobytes()
            )
            self.doc["paper_file"] = "mixed.pdf"
            doc.save(self.root / "mixed.pdf")
        self.spec["labels"] = ["Base thickness"]
        r, m = self.workflow()
        self.assertEqual(r["discovered"]["visual"], ["p1"])
        self.assertEqual(m["x"], 0.4)
        (lead,) = r["inputs"]["x"]["source_trace"]["leads"]
        self.assertEqual(lead["method"], "ocr")
        self.spec["label_review"] = {
            "lead": lead,
            "verified": True,
            "basis": "fixture visual check",
        }
        r, m = self.workflow()
        self.assertEqual(m["x"], 1)
        self.assertIsNone(r["inputs"]["x"]["variable"])

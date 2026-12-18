"""Mutations use in-memory source copies only. No vendor session."""

import unittest
from pathlib import Path

from scripts.check_module_scope import MODULES, compare

ROOT = Path(__file__).resolve().parents[1]
FILE = "server/science_inputs.py"


class ModuleScope(unittest.TestCase):
    def setUp(self):
        self.source = (ROOT / FILE).read_bytes()
        self.base = {FILE: self.source}

    def change(self, old, new, module="coverage"):
        self.assertIn(old, self.source)
        return compare(self.base, {FILE: self.source.replace(old, new, 1)}, module)

    def test_leaf(self):
        result = self.change(b"gaps = []", b"gaps = ['missing']")
        self.assertEqual(result["functions"], ["coverage"])
        self.assertEqual(result["result"], "IN_SCOPE")
        self.assertEqual(result["behavior"], "NOT_TESTED")

    def test_sibling(self):
        self.assertEqual(
            self.change(b"gaps = []", b"gaps = ['missing']", "lookup")["result"],
            "OUT_OF_SCOPE",
        )

    def test_contract(self):
        for old, new in [
            (b"found=None", b"found=True"),
            (b"import math", b"import os"),
            (b"ORDER =", b"OTHER ="),
        ]:
            self.assertEqual(self.change(old, new)["result"], "OUT_OF_SCOPE")

    def test_outside(self):
        for path in (
            "server/local_cases.py",
            "server/cli.py",
            "server/science_workflow.py",
            "server/vendor_connect.py",
            "tests/test_science_workflow.py",
            "scripts/check_module_scope.py",
        ):
            result = compare(self.base, {**self.base, path: b"new"}, "coverage")
            self.assertEqual(result["violations"], [path])

    def test_removed(self):
        self.assertTrue(compare(self.base, {}, "coverage")["violations"])

    def test_new_test(self):
        result = compare(
            self.base, {**self.base, "tests/test_lookup_delta.py": b"# new"}, "lookup"
        )
        self.assertEqual(result["result"], "IN_SCOPE")

    def test_all_registered(self):
        from scripts.check_module_scope import structure

        for name, functions in MODULES.values():
            structure((ROOT / "server" / (name + ".py")).read_bytes(), functions)

    def test_scoring(self):
        path = "server/science_review.py"
        data = (ROOT / path).read_bytes()
        self.assertIn(b"0.15", data)
        result = compare(
            {path: data}, {path: data.replace(b"0.15", b"0.18")}, "diagnosis"
        )
        self.assertEqual(result["result"], "OUT_OF_SCOPE")

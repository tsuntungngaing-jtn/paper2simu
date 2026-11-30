import tempfile
import unittest
from scripts.a04_pc10_acceptance import evaluate,MATRIX
class MatrixTests(unittest.TestCase):
    def test_empty_is_twenty_not_run(self):
        with tempfile.TemporaryDirectory() as tmp:
            result=evaluate(tmp,{})
            self.assertEqual(len(MATRIX),20)
            self.assertEqual(result["not_run"],20)
            self.assertEqual(result["status"],"BLOCKED")
    def test_wrong_duplicate_or_missing_evidence(self):
        with tempfile.TemporaryDirectory() as tmp:
            with self.assertRaises(ValueError):
                evaluate(tmp,{"cases":[{"case_id":"A04-create"},{"case_id":"A04-create"}]})
            result=evaluate(tmp,{"cases":[{"case_id":"A04-create","status":"PASS"}]})
            self.assertEqual(result["evidence_present"],0)
            self.assertFalse(result["p044_execution_authorized"])

"""Numerical projection never substitutes for independent scientific review."""
import unittest
from server.pc10_progress import numeric_comparison

class Metrics(unittest.TestCase):
    def test_separate_complete_and_strict_target(self):
        c=[{"id":str(i),"reference":100,"metric":"relative_error","tolerance":.15,"unit":"K"} for i in range(6)]
        values={q["id"]:{"value":110,"unit":"K"} for q in c}
        self.assertTrue(numeric_comparison(c,values)["numeric_target"])
        values["0"]["value"]=115
        result=numeric_comparison(c,values)
        self.assertTrue(result["comparable"])
        self.assertFalse(result["numeric_target"])
        values.pop("1")
        self.assertFalse(numeric_comparison(c,values)["comparable"])

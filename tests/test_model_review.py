"""Controlled offline inputs for model checks, without a solver, license or KB."""
from copy import deepcopy
import json
from pathlib import Path
import unittest

from server.model_review import review


class ModelReview(unittest.TestCase):
    def setUp(self):
        self.model = json.loads((Path(__file__).resolve().parents[1]/"examples"/"model-review.json").read_bytes())

    def test_load_and_missing_faces(self):
        result = review(self.model)
        self.assertAlmostEqual(result["heat_loads"]["q1"]["applied_w"],2)
        self.assertAlmostEqual(result["diagnostics"]["inlet"]["measured_re"],451.66)
        self.model["boundaries"][0]["specified_power_w"] = 3
        self.assertIn("POWER_DELTA",self.codes())
        del self.model["selections"]["heated_bottom"]["area_by_entity_m2"]["9"]
        self.assertIn("NEEDS_EVIDENCE",self.codes())
        self.assertFalse(review(self.model)["heat_loads"])

    def codes(self):
        return [issue["code"] for issue in review(self.model)["issues"]]

    def test_three_overlaps_only_within_physics(self):
        self.model["selections"]["alias"] = {"entities":[7],"dimension":2}
        for name in ("a","b","c"):
            self.model["boundaries"].append(dict(id=name,selection="alias",
                physics="heat" if name!="c" else "flow",kind="temperature"))
        self.assertEqual(self.codes().count("REVIEW_OVERLAP"),3)
        self.model["selections"]["alias"]["dimension"]=3
        self.assertEqual(self.codes().count("BOUNDARY_DIMENSION"),3)

    def test_revision_raw_and_receipt(self):
        for solver in ("comsol","fluent"):
            old = dict(self.model,solver=solver)
            receipt = review(old)
            candidate = dict(old,reports={"different":True},parent_revision=receipt["revision"])
            for prior in (old,receipt):
                self.assertEqual(review(candidate,prior)["affected"],["reports","comparison"])
                with self.assertRaisesRegex(ValueError,"REVISION_CONFLICT"):
                    review(dict(candidate,parent_revision="other"),prior)
            bad = deepcopy(receipt)
            bad["section_hashes"].pop("geometry")
            with self.assertRaises(ValueError):
                review(candidate,bad)

    def test_types_geometry_and_recovery(self):
        base = dict(self.model,physics={"enabled":True})
        revised = dict(base,physics={"enabled":1},parent_revision=review(base)["revision"])
        self.assertIn("solve",review(revised,base)["affected"])
        r = review(dict(revised,geometry={},fault="NEGATIVE_VOLUME"),base)
        self.assertIn("mesh",r["affected"])
        self.assertEqual(r["recovery"]["stage"],"mesh")
        self.assertFalse(r["execution_performed"])

    def test_residual_is_not_a_gate(self):
        for key in ("mass","energy"):
            entry = dict(expected_faces=["x"],outward={"x":1},source=0,accumulation=0)
            r = review(dict(self.model,diagnostics={key:entry}))
            self.assertEqual(r["issues"][0]["code"],"BALANCE_RESIDUAL")
            self.assertEqual(r["acceptance"],"NOT_EVALUATED")

    def test_optional_and_unknown(self):
        r = review(dict(solver="fluent",dimension=2))
        self.assertEqual(r["diagnostics"],{})
        with self.assertRaises(ValueError):
            review(dict(self.model,unknown=4))

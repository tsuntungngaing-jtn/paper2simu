import json
import tempfile
import unittest
from importlib.util import find_spec
from pathlib import Path

from server.channel_fit import residual, run, validate


def oracle(context, model, folder):
    assert set(context) == {"solver", "version"}
    return dict(
        phase="COMPLETE",
        solve_requested=True,
        convergence="REPORTED",
        applied_w=model["bottom_w_m2"] * model["width_m"] * model["length_m"],
        measured_re=model["re"],
        inlet_k=model["inlet_k"],
        thermal=dict(bulk_rise_k=0.06 / (6.675e-5 * model["re"] / 100 * model["water"]["cp"])),
        base_area_k=model["water"]["cp"] / 10,
    )


class Fit(unittest.TestCase):
    def setUp(self):
        self.plan = json.loads(
            (Path(__file__).resolve().parents[1] / "examples/channel-fit.json").read_bytes()
        )
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        self.root = Path(d.name) / "study"

    def test_endpoint(self):
        self.plan["method"] = "oat"
        result = run(self.plan, self.root, oracle)
        self.assertEqual([h["decision"] for h in result["history"]], ["BASELINE", "REVERT", "KEEP"])
        self.assertEqual(result["validation"], "PASS")
        self.assertEqual(len(result["runs"]), 4)
        self.assertEqual(result["ledger"]["params"]["water.cp"]["origin"], "fitted")
        self.assertEqual(
            result["runs"][-1]["params"], json.loads((self.root / "frozen.json").read_bytes())
        )
        self.assertTrue((self.root / "timeline.html").exists())
        with self.assertRaises(FileExistsError):
            run(self.plan, self.root, oracle)

    def test_no_feedback(self):
        self.plan["method"] = "oat"
        a = run(self.plan, self.root, oracle)
        self.plan["holdout"][0]["targets"]["bulk_rise_k"]["value"] = 20
        b = run(self.plan, self.root.parent / "second", oracle)
        self.assertEqual(a["history"], b["history"])
        self.assertEqual(b["validation"], "MISS")

    def test_invalid(self):
        p = self.plan
        for origin in ["derived", "numerical", "paper_reported", "fitted"]:
            p["variables"]["water.cp"]["origin"] = origin
            with self.assertRaises(ValueError):
                validate(p)
        p["variables"]["water.cp"]["origin"] = "tentative"
        p["locked"].append("water")
        with self.assertRaises(ValueError):
            validate(p)
        p["locked"].pop()
        p["holdout"][0]["re"] = 100
        with self.assertRaises(ValueError):
            validate(p)

    def test_strict(self):
        self.assertEqual(residual(0.23, {"value": 0.2}), 1.0)
        self.assertEqual(residual(-0.17, {"value": -0.2}), 1.0)
        self.assertEqual(residual(0.01, {"value": 0, "abs_tol": 0.01}), 1.0)
        with self.assertRaises(ValueError):
            residual(0, {"value": 0})

    def test_protection(self):
        self.plan["method"] = "oat"
        self.plan["train"][0]["targets"]["base_area_k"] = {"value": 320}
        r = run(self.plan, self.root, oracle)
        self.assertEqual(r["history"][-1]["decision"], "REVERT")
        self.assertFalse(r["train_pass"])

    def test_hold(self):
        def wrong(*args):
            return dict(oracle(*args), measured_re=84)

        r = run(self.plan, self.root, wrong)
        self.assertEqual(r["stop"], "INLET")
        self.assertEqual(len(r["runs"]), 1)
        self.assertFalse((self.root / "frozen.json").exists())

    def test_failure(self):
        def fail(*args):
            raise RuntimeError("missing expression")

        r = run(self.plan, self.root, fail)
        self.assertEqual(r["stop"], "FAILED")
        self.assertEqual(len(r["runs"]), 1)

    def test_budget(self):
        self.plan["budget"] = 2
        r = run(self.plan, self.root, oracle)
        self.assertEqual(r["stop"], "BUDGET")
        self.assertEqual(len(r["runs"]), 2)
        self.assertFalse(r["train_pass"])

    def test_grid(self):
        self.plan.update(method="grid", budget=7, measurement_sd=0.003, discrepancy_sd=0.01)
        r = run(self.plan, self.root, oracle)
        self.assertAlmostEqual(sum(p for _, p in r["search"]["posterior"]), 1)
        self.assertEqual(len(r["search"]["posterior"]), 5)
        self.assertLessEqual(len(r["runs"]), 7)

    def test_gp_and_screening(self):
        self.plan["train"][0]["targets"]["bulk_rise_k"]["value"] = 5
        self.plan["variables"]["water.k"] = dict(
            origin="tentative", bounds=[0.4, 0.8], unit="W/(m K)", evidence="synthetic"
        )
        self.plan["locked"].remove("water.k")
        for m in ("gp", "morris"):
            self.plan.update(method=m, budget=13)
            r = run(self.plan, self.root.parent / m, oracle)
            self.assertLessEqual(len(r["runs"]), 13)
            self.assertFalse(r["train_pass"])
            if m == "morris":
                self.assertEqual(r["search"]["mu_star"][1], [0.0])

    @unittest.skipUnless(find_spec("scipy"), "optional SciPy")
    def test_scipy(self):
        self.plan["variables"]["water.cp"]["bounds"] = [3000, 5500]
        for m in ("scalar", "least_squares"):
            self.plan.update(method=m, budget=12)
            r = run(self.plan, self.root.parent / m, oracle)
            self.assertTrue(r["train_pass"])
            self.assertLessEqual(len(r["runs"]), 12)

    def test_multiple_training_cases_share_parameters(self):
        self.plan.update(budget=7, method="oat")
        self.plan["train"].append(
            dict(id="additional", re=125, targets=dict(bulk_rise_k=dict(value=0.17203376)))
        )
        r = run(self.plan, self.root, oracle)
        self.assertEqual(len(r["runs"]), 7)
        for row in r["history"]:
            self.assertEqual(row["J"], max(map(abs, row["residuals"])))
            self.assertEqual(len(row["folders"]), 2)
        self.assertTrue(r["train_pass"])

    def test_bad_assumptions_never_submit(self):
        self.plan["issue"] = "METRIC"
        with self.assertRaises(ValueError):
            run(self.plan, self.root, oracle)
        self.assertFalse(self.root.exists())
        self.plan.pop("issue")
        self.plan["variables"]["water.cp"]["evidence"] = " "
        with self.assertRaises(ValueError):
            validate(self.plan)
        self.plan["variables"]["water.cp"]["evidence"] = "prior"
        self.plan["train"][0]["targets"]["bulk_rise_k"]["abs_tol"] = 1
        with self.assertRaises(ValueError):
            validate(self.plan)

    def test_missing_convergence_or_bad_boundary(self):
        for name, patch in [
            ("NUMERICAL", dict(convergence="NOT_CONFIRMED")),
            ("BOUNDARY", dict(applied_w=0.07)),
        ]:

            def wrong(*args, patch=patch):
                return dict(oracle(*args), **patch)

            r = run(self.plan, self.root.parent / name, wrong)
            self.assertEqual(r["stop"], name)
            self.assertEqual(len(r["runs"]), 1)

    def test_holdout_failure_no_refit(self):
        self.plan["method"] = "oat"

        def fail(context, model, folder):
            if model["re"] == 80:
                raise RuntimeError("no solution")
            return oracle(context, model, folder)

        r = run(self.plan, self.root, fail)
        self.assertEqual(r["validation"], "FAILED")
        self.assertTrue(r["train_pass"])
        self.assertEqual(len(r["runs"]), 4)
        self.assertFalse(any(r["ledger"]["holdouts"].values()))

    def test_no_holdout_no_validation(self):
        self.plan.update(method="oat", holdout=[])
        self.assertEqual(run(self.plan, self.root, oracle)["validation"], "NOT_RUN")

    @unittest.skipUnless(find_spec("scipy"), "optional SciPy")
    def test_unbracketed_scalar(self):
        self.plan.update(method="scalar", budget=6)
        self.plan["train"][0]["targets"]["bulk_rise_k"]["value"] = 3.0
        r = run(self.plan, self.root, oracle)
        self.assertEqual(r["search"]["method"], "bounded_scalar")
        self.assertFalse(r["train_pass"])
        self.assertEqual(len(r["runs"]), 6)

    def test_numerical_floor(self):
        self.plan.update(method="oat", min_improvement=2)
        r = run(self.plan, self.root, oracle)
        self.assertEqual(r["history"][-1]["decision"], "HOLD")
        self.assertEqual(r["validation"], "NOT_RUN")
        self.assertEqual(r["origin"], "baseline")

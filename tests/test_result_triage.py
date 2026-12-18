import unittest

import test_science_workflow as fx


class Triage(unittest.TestCase):
    def setUp(self):
        f = self.f = fx.Workflow()
        f.setUp()
        self.addCleanup(f.doCleanups)
        self.flow = {
            "unit": "mL/min",
            "domain": "flow",
            "reference": 1,
            "abs_tol": 0.01,
            "source": "fixture",
            "definition": "inlet",
        }
        f.doc.update(
            diagnostic_readbacks={"inlet": self.flow},
            diagnosis={"domain": "calibration", "evidence": "bound"},
        )
        f.row["readback"]["quantities"].update(
            T={"reopened": 140}, inlet={"reopened": 0.90113}
        )

    def test_flow_first_and_history(self):
        f = self.f
        f.doc["attempts"] = {"flow": {"outcome": "fixed", "evidence": "other model"}}
        r = f.go(built=True)
        (a,) = r["queue"]
        self.assertEqual(a["domain"], "flow")
        self.assertEqual(a["observation"]["delta"], "-0.09887")
        f.doc["attempts"][a["observation_id"]] = {
            "outcome": "ineffective",
            "evidence": "same measurement",
        }
        self.assertEqual(f.go()["queue"][0]["step"], 2)
        f.row["readback"]["quantities"]["inlet"]["reopened"] = 0.8
        self.assertEqual(f.go()["queue"][0]["step"], 1)
        self.assertEqual(f.calls, 1)

    def test_pass_requires_consistent_declared_observation(self):
        self.f.row["readback"]["quantities"]["T"]["reopened"] = 110
        r = self.f.go(built=True)
        self.assertEqual(r["verdict"], "REVIEW")
        self.assertEqual(r["metrics"]["T"]["status"], "NOT_RUN")
        self.assertEqual(r["queue"][0]["domain"], "flow")
        self.f.row["readback"]["quantities"]["inlet"]["reopened"] = 1
        self.assertEqual(self.f.go()["verdict"], "PASS")
        self.assertEqual(list(r["metrics"]), ["T"])

    def test_fluent_pair(self):
        f = self.f
        f.doc["diagnostic_readbacks"] = {
            "wall": {
                "unit": "kW",
                "domain": "thermal",
                "compare_key": "enthalpy",
                "abs_tol": 0.1,
                "source": "fixture",
                "definition": "control volume",
                "compare_component": 1,
                "compare_component_source": "native definition",
            }
        }
        f.row.update(
            solver="fluent",
            readback={
                "raw": [{"T": [150]}, {"wall": [75.185]}, {"enthalpy": [1, 3.783]}]
            },
        )
        (a,) = f.go(built=True)["queue"]
        self.assertEqual(a["observation"]["delta"], "71.402")
        self.assertTrue(a["read_only"])
        # A missing component in the live readback cannot be interpreted as a flux.
        f.row["readback"]["raw"][2]["enthalpy"] = []
        self.assertEqual(f.go()["queue"][0]["domain"], "metric")

    def test_missing_and_invalid(self):
        f = self.f
        self.flow["native_unit"] = "kg/s"
        r = f.go(built=True)
        self.assertEqual(r["queue"][0]["domain"], "metric")
        self.assertEqual(r["metrics"]["T"]["status"], "NOT_RUN")
        del f.row["readback"]["quantities"]["T"]
        self.assertEqual(f.go()["queue"][0]["domain"], "metric")

    def test_no_new_gate(self):
        f = self.f
        f.row["readback"]["quantities"]["inlet"]["reopened"] = 0.99
        self.assertEqual(f.go(built=True)["queue"][0]["domain"], "calibration")
        f.doc["metrics"]["T"]["reference"] = 99
        self.assertEqual(f.go()["verdict"], "INPUT_CHANGED")
        self.assertEqual(f.calls, 1)

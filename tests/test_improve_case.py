"""Real Windows Job supervision and SQLite, synthetic vendor programs only."""

import json
import os
import socket
import subprocess
import sys
import unittest
from unittest.mock import patch

import test_local_cases as fx

from server import assumption_search as search
from server import improve_case as loop
from server import local_cases as local
from server import science_workflow as wf
from server.revision_assets import java_recipe


class Search(unittest.TestCase):
    def test_protect(self):
        best = {"residuals": {"pressure": "0.2", "T": "5"}}
        self.assertFalse(
            search.retain(best, {"residuals": {"pressure": "1", "T": "2"}})
        )
        self.assertTrue(
            search.retain(best, {"residuals": {"pressure": "0.8", "T": "2"}})
        )

    def test_bracket(self):
        a = {"point": {"r": 0}, "residuals": {"T": "-2"}}
        b = {"point": {"r": 1}, "residuals": {"T": "2"}}
        self.assertEqual(search.propose({"r": [0, 1]}, [a, b], a)[0], {"r": 0.5})

    def test_many(self):
        a = {"point": {"r": 0.2, "w": 0.5}, "residuals": {"T": "-2"}}
        b = {"point": {"r": 0.8, "w": 0.5}, "residuals": {"T": "-1.5"}}
        point, _ = search.propose({"r": [0.2, 0.8], "w": [0, 1]}, [a, b], b)
        self.assertEqual(point, {"r": 0.8, "w": 0})
        point, _ = search.propose(
            {"r": [0.2, 0.8]},
            [dict(a, point={"r": 0.2}), dict(b, point={"r": 0.8})],
            dict(b, point={"r": 0.8}),
        )
        self.assertEqual(point, {"r": 0.5})

    def test_channel_scope(self):
        fit = wf.read(fx.ROOT / "examples/channel-fit.json")
        variables = {
            "water.cp": {"unit": "J/(kg K)", "value": 3200, "bounds": [3000, 4400]}
        }
        doc = {"metrics": {"bulk_rise_k": {"reference": 0.215042202}}}
        plan = {"case_id": "synthetic-100", "solver": "fluent", "version": "24.2"}
        self.assertEqual(loop.channel_limit(fit, variables, doc, plan), 2)
        plan["case_id"] = "synthetic-80"
        self.assertIsNone(loop.channel_limit(fit, variables, doc, plan))

    def test_bind(self):
        data = b"fixed=1.0; var=/*p2s:r*/1.0;"
        self.assertEqual(
            java_recipe(data, {"r": 1}, {"r": 0.5}), b"fixed=1.0; var=/*p2s:r*/0.5;"
        )
        with self.assertRaises(ValueError):
            java_recipe(data, {"r": 0.2}, {"r": 0.3})


@unittest.skipUnless(os.name == "nt", "Windows Job")
class Loop(unittest.TestCase):
    def setUp(self):
        self.f = f = fx.Ordinary()
        f.setUp()
        self.addCleanup(f.doCleanups)
        self.task = f.root / "task.json"
        self.recipe = f.root / "recipe.java"
        self.recipe.write_bytes(b"double r=/*p2s:r*/0.4;")
        self.doc = {
            "case_id": "A",
            "paper": "paper",
            "plan": f.path.name,
            "model": {"required": ["wall"], "built": {"wall": "test"}},
            "physics": {"wall": "heated"},
            "inputs": {
                "r": {
                    "unit": "mm",
                    "positive": True,
                    "assumed_range": {
                        "lower": 0.2,
                        "initial": 0.4,
                        "upper": 0.8,
                        "basis": "fixture clearance",
                        "unit": "mm",
                        "source": "test",
                    },
                }
            },
            "metrics": {
                "mean_temperature_K": {
                    "unit": "K",
                    "reference": 100,
                    "definition": "mean",
                    "source": "test",
                }
            },
            "diagnosis": {
                "domain": "calibration",
                "evidence": "synthetic input uncertainty",
            },
            "revision": {
                "authorized": True,
                "reason": "fixture only",
                "stop_receipt": "proof.json",
            },
            "improvement": {"max_revisions": 4},
        }
        f.write({"case_id": "A", "recipe": "recipe.java", "root": "fixture-root"})
        self.proof = {
            "host": socket.gethostname(),
            "solver": "comsol",
            "transport": "java-ownedjob",
            "route": "fixture-root",
            "exit_code": 124,
            "active_at_close": 0,
            "phase": "iteration",
            "job_id": "mock",
            "independent": True,
        }
        script = fx.COMSOL
        script = script.replace(
            "with patch(",
            """v=float(Path("NativeRecipe.java").read_text().split("*/")[1].split(";")[0])
sys.argv[2]=sys.argv[2].replace("300,300",str(220-200*v)+","+str(220-200*v))
with patch(""",
        )
        self.cmd = [sys.executable, "-I", "-B", "-c", script, str(fx.ROOT), fx.JAVA]

    def write(self):
        (self.f.root / "proof.json").write_text(json.dumps(self.proof))
        self.task.write_text(json.dumps(self.doc))

    def baseline(self):
        self.write()
        with patch.object(local, "command", return_value=self.cmd):
            r, self.folder = wf.run(self.task, True, True)
        self.assertEqual(r["native_state"], "CLOSED", r["next"])
        from test_case_revision import synthetic_stop
        (base,) = local.run(self.f.path, status=True)
        synthetic_stop(self.f.root, base, self.proof)
        self.pin = (self.folder / "submitted.json").read_bytes()

    def test_java(self):
        self.baseline()
        cli = fx.ROOT / "scripts/improve_case.py"
        raw = subprocess.check_output(
            [sys.executable, "-I", "-X", "utf8", "-B", str(cli), str(self.task)],
            cwd=self.f.root,
        )
        self.assertEqual(json.loads(raw)["state"], "PROPOSED")
        with patch.object(local, "command", return_value=self.cmd) as call:
            r = loop.run(self.task, True)
            self.assertEqual(r["state"], "CONDITIONAL_PASS", r)
            self.assertEqual(r["new_submissions"], 3)
            self.assertEqual(r["best"]["point"], {"r": 0.6})
            self.assertEqual(
                [i["decision"] for i in r["history"]],
                ["KEEP", "REVERT", "REVERT", "KEEP"],
            )
            again = loop.run(self.task, True)
            self.assertEqual(call.call_count, 3)
            self.assertEqual(again["best"], r["best"])
            self.assertEqual(again["new_submissions"], 0)
            self.assertEqual(r["deadline_ns"] - r["first_submit_ns"], 14400 * 10**9)
            self.assertEqual((self.folder / "submitted.json").read_bytes(), self.pin)
            self.assertEqual(self.recipe.read_bytes(), b"double r=/*p2s:r*/0.4;")

    def test_interrupt_after_real_ledger_write(self):
        self.baseline()
        original = loop.case_revision.run

        def interrupt(*args):
            original(*args)
            raise KeyboardInterrupt

        with patch.object(local, "command", return_value=self.cmd) as call:
            with (
                patch.object(loop.case_revision, "run", side_effect=interrupt),
                self.assertRaises(KeyboardInterrupt),
            ):
                loop.run(self.task, True)
            r = loop.run(self.task, True)
            self.assertEqual(r["state"], "CONDITIONAL_PASS", r)
            self.assertEqual(r["new_submissions"], 2)
            self.assertEqual(call.call_count, 3)
            self.assertEqual(len({t["asset"] for t in r["history"]}), 4)

    def test_first_pass(self):
        self.doc["metrics"]["mean_temperature_K"]["reference"] = 140
        self.baseline()
        with patch.object(local, "command", side_effect=AssertionError):
            self.assertEqual(loop.run(self.task, True)["state"], "PASS")

    def test_protect_known_input(self):
        self.doc["inputs"]["r"]["options"] = [
            {"kind": "reported", "value": 0.4, "source": "paper"}
        ]
        self.baseline()
        with patch.object(local, "command", side_effect=AssertionError):
            self.assertEqual(
                loop.run(self.task, True)["state"], "NO_BOUNDED_ASSUMPTIONS"
            )

    def test_relabel(self):
        self.doc["inputs"]["r"]["options"] = [
            {"kind": "reported", "value": 0.4, "source": "paper"}
        ]
        self.baseline()
        del self.doc["inputs"]["r"]["options"]
        self.write()
        with patch.object(local, "command", side_effect=AssertionError):
            self.assertEqual(loop.run(self.task, True)["state"], "PROTECTED_INPUT")

    def test_limit_and_resume(self):
        self.doc["improvement"]["max_revisions"] = 1
        self.baseline()
        with patch.object(local, "command", return_value=self.cmd) as call:
            r = loop.run(self.task, True)
            self.assertEqual(r["state"], "BUDGET_EXHAUSTED", r)
            self.assertEqual(r["best"]["point"], {"r": 0.4})
            self.assertEqual(loop.run(self.task, True)["new_submissions"], 0)
            self.assertEqual(call.call_count, 1)

    def test_no_authority_expansion(self):
        self.doc["revision"]["input_sha256"] = "a" * 64
        self.baseline()
        with patch.object(local, "command", side_effect=AssertionError):
            self.assertEqual(
                loop.run(self.task, True)["state"], "SPECIFIC_REVISION_ONLY"
            )

    def test_not_admitted(self):
        self.baseline()
        with patch.object(local, "command", side_effect=AssertionError):
            self.doc["revision"]["authorized"] = False
            self.write()
            self.assertEqual(
                loop.run(self.task, True)["state"], "NO_REVISION_AUTHORITY"
            )
            self.doc["revision"]["authorized"] = True
            self.write()
            (self.f.root / "proof.json").unlink()
            self.assertEqual(
                loop.run(self.task, True)["state"], "STOP_RECEIPT_UNAVAILABLE"
            )
            self.proof["phase"] = "mesh"
            self.write()
            self.assertEqual(loop.run(self.task, True)["state"], "REVISION_REVIEW")
            self.doc["improvement"]["reserve_s"] = 14400
            self.write()
            self.assertEqual(loop.run(self.task, True)["state"], "INSUFFICIENT_TIME")
            with patch.object(loop.time, "time_ns", return_value=10**20):
                self.assertEqual(loop.run(self.task, True)["state"], "EXPIRED")

    def test_fluent(self):
        f = self.f
        f.write(dict(f.plan, case_id="A"))
        self.doc["metrics"]["bulk"] = self.doc["metrics"].pop("mean_temperature_K")
        self.proof.update(transport="pyfluent-ownedjob", route="24.2", solver="fluent")
        script = fx.FLUENT.replace(
            "session.rp_vars.return_value=12",
            """session.rp_vars.side_effect=[0,3] if sys.argv[2]=="solve" else [3,3]
def register(cb):
    session.settings.solution.run_calculation.iterate.side_effect=lambda **kwargs: cb("! 3 solution is converged")
    return 1
session.transcript.register_callback.side_effect=register""",
        ).replace(
            '{"bulk":[298]}',
            '{"bulk":[100 if Path("current.cas.h5").read_bytes()==b"new" else 150]}',
        )
        self.cmd = [
            sys.executable,
            "-B",
            "-I",
            "-c",
            script,
            str(fx.ROOT),
            "solve",
            script,
        ]
        self.baseline()
        self.assertEqual(loop.run(self.task)["state"], "BUILD_REQUIRED")
        asset = f.root / "other.cas.h5"
        asset.write_bytes(b"new")
        self.doc["improvement"]["prepared"] = [
            {
                "point": {"r": 0.2},
                "case": asset.name,
                "sha256": local.fr._hash(asset),
                "source": "fixture",
                "origin": "NEW_FROM_PAPER",
                "parent_sha256": local.fr._hash(f.root / "new.cas.h5"),
            }
        ]
        self.write()
        with patch.object(local, "command", return_value=self.cmd) as call:
            r = loop.run(self.task, True)
            self.assertEqual(r["state"], "CONDITIONAL_PASS", r)
            self.assertEqual(call.call_count, 1)
            self.assertEqual(r["best"]["events"]["actual_iterations"], 3)

"""No commercial sessions. Use the original Windows worker fixtures."""

import json
import os
import socket
import sqlite3
import subprocess
import sys
import time
import unittest
from unittest.mock import patch

import test_local_cases as fixtures

from server import case_flow, round_events
from server import case_revision as rev
from server import local_cases as local


def synthetic_stop(root, base, proof):
    """Isolated simulated supervisor observation, never a commercial receipt."""
    for key in ("paper", "case_id", "operation_id", "input_sha256", "deadline_ns",
                "first_submit_ns", "job_root_pid", "job_created"):
        proof[key] = base[key]
    log = root / "simulated-stop.json"
    log.write_text(json.dumps(dict(proof, iteration=57, synthetic=True)))
    proof.update(log=log.name, log_sha256=local.fr._hash(log))
    (root / "proof.json").write_text(json.dumps(proof))


@unittest.skipUnless(os.name == "nt", "Windows Job")
class Revisions(unittest.TestCase):
    def setUp(self):
        f = self.f = fixtures.Ordinary()
        f.setUp()
        self.addCleanup(f.doCleanups)
        self.db = f.root / ".paper2simu-local/cases.sqlite3"

    def baseline(self, java=False):
        f = self.f
        if java:
            f.write(
                {"case_id": "P008", "recipe": "recipe.java", "root": "fixture-root"}
            )
        self.cmd = (
            [
                sys.executable,
                "-B",
                "-I",
                "-c",
                fixtures.COMSOL,
                str(fixtures.ROOT),
                fixtures.JAVA,
            ]
            if java
            else [
                sys.executable,
                "-B",
                "-I",
                "-c",
                fixtures.FLUENT,
                str(fixtures.ROOT),
                "solve",
                fixtures.FLUENT,
            ]
        )
        with patch.object(local, "command", return_value=self.cmd):
            code, rows = f.invoke()
            self.assertEqual(code, 0, rows)
        self.asset = f.root / ("recipe.java" if java else "new.cas.h5")
        self.base = rows[0]
        self.assertEqual(rev.run(f.path, True)["state"], "BASELINE_UNCHANGED")
        self.asset.write_bytes(b"revision")
        self.task = f.root / "task.json"
        self.proof = f.root / "proof.json"
        self.proof.write_text(
            json.dumps(
                {
                    "host": socket.gethostname(),
                    "transport": "java-ownedjob" if java else "pyfluent-ownedjob",
                    "solver": self.base["solver"],
                    "route": "fixture-root" if java else "24.2",
                    "exit_code": 124,
                    "active_at_close": 0,
                    "phase": "iteration",
                    "job_id": "fixture",
                    "independent": True,
                }
            )
        )
        self.write_request()
        self.assertEqual(f.invoke("--status")[1][0]["state"], "INPUT_CHANGED")

    def write_request(self):
        synthetic_stop(self.f.root, self.base, json.loads(self.proof.read_bytes()))
        metric = "mean_temperature_K" if self.base["solver"] == "comsol" else "bulk"
        self.task.write_text(
            json.dumps(
                {
                    "paper": "paper",
                    "case_id": self.base["case_id"],
                    "plan": self.f.path.name,
                    "revision": {
                        "authorized": True,
                        "reason": "fixture",
                        "parent_sha256": self.base["input_sha256"],
                        "input_sha256": local.fr._hash(self.asset),
                        "stop_receipt": self.proof.name,
                    },
                    "metrics": {
                        metric: {
                            "reference": 300,
                            "source": "table",
                            "unit": "K",
                            "definition": "mean",
                        }
                    },
                }
            )
        )

    def adjust(self, seconds):
        row = self.base
        row["deadline_ns"] = time.time_ns() + int(seconds * 1e9)
        row["first_submit_ns"] = row["deadline_ns"] - 14400 * 10**9
        with sqlite3.connect(self.db) as db:
            db.execute("UPDATE cases SET data=?", (json.dumps(row),))

    def check_route(self, java):
        self.baseline(java)
        f = self.f
        task = self.task
        r = subprocess.run(
            [
                sys.executable,
                "-I",
                "-B",
                str(fixtures.ROOT / "scripts/case_flow.py"),
                "revise",
                str(task),
            ],
            check=True,
            capture_output=True,
        )
        self.assertEqual(json.loads(r.stdout)["state"], "REVISION_READY")
        with patch.object(local, "command", return_value=self.cmd) as launch:
            result = rev.run(f.path, True, task)
            self.assertEqual(result["state"], "CLOSED", result)
            if java:
                self.assertTrue(result["all_metrics_pass"], result)
            else:
                self.assertFalse(result["all_metrics_pass"], result)
                self.assertEqual(result["scores"]["bulk"]["status"], "NOT_RUN")
            self.assertEqual(result["total_submissions"], 2)
            self.assertEqual(
                result["revision"]["deadline_ns"], self.base["deadline_ns"]
            )
            replay = rev.run(f.path, True)
            self.assertEqual(replay["state"], "REPLAY")
            self.assertEqual(replay["new_submissions"], 0)
            launch.assert_called_once()
        with sqlite3.connect(self.db) as db:
            self.assertEqual(
                json.loads(db.execute("SELECT data FROM cases").fetchone()[0]),
                self.base,
            )

    def test_comsol(self):
        self.check_route(True)

    def test_fluent(self):
        self.check_route(False)

    def test_expired(self):
        self.baseline()
        self.adjust(-1)
        with patch.object(local, "command", side_effect=AssertionError):
            self.assertEqual(rev.run(self.f.path, True)["state"], "EXPIRED")

    def test_close_deadline(self):
        self.baseline()
        for phase in ("save", "reopen", "exit"):
            with self.subTest(phase=phase):
                self.asset.write_bytes(phase.encode())
                self.adjust(0.85)
                self.write_request()
                with patch.object(
                    local, "command", return_value=self.f.synthetic(phase)
                ):
                    r = rev.run(self.f.path, True, self.task)
                self.assertEqual(r["state"], "TIMEOUT", r)
                self.assertEqual(r["revision"]["active_at_close"], 0)
                self.assertEqual(r["revision"]["exit_code"], 124)
                self.assertEqual(r["revision"]["deadline_ns"], self.base["deadline_ns"])

    def test_new_case(self):
        self.baseline()
        self.f.write(dict(self.f.plan, case_id="unselected"))
        with self.assertRaises(ValueError):
            rev.run(self.f.path, True)

    def test_managed(self):
        self.baseline()
        with (
            patch.dict(os.environ, {"PAPER2SIMU_REQUIRE_A04_GATE": "1"}),
            self.assertRaises(ValueError),
        ):
            rev.run(self.f.path, True)

    def test_no_ledger(self):
        with self.assertRaises(ValueError):
            rev.run(self.f.path, True)
        self.assertFalse(self.db.exists())

    def test_concurrent(self):
        from concurrent.futures import ThreadPoolExecutor

        self.baseline()
        with (
            patch.object(local, "command", return_value=self.cmd) as launch,
            ThreadPoolExecutor(2) as pool,
        ):
            rows = list(
                pool.map(lambda _: rev.run(self.f.path, True, self.task), range(2))
            )
            self.assertEqual(sum(x["new_submissions"] for x in rows), 1)
            launch.assert_called_once()

    def test_wrong_stop(self):
        self.baseline()
        proof = json.loads(self.proof.read_text())
        proof["phase"] = "mesh"
        self.proof.write_text(json.dumps(proof))
        with self.assertRaises(ValueError):
            rev.run(self.f.path, True, self.task)

    def test_resume_active(self):
        self.baseline()
        self.asset.write_bytes(b"mock")
        with sqlite3.connect(self.db) as db:
            db.execute(
                "UPDATE cases SET data=?",
                (json.dumps(dict(self.base, state="SUBMITTED")),),
            )
        with (
            patch(
                "server.windows_job.process_identity",
                side_effect=[self.base["supervisor_birth"], self.base["job_created"]],
            ),
            patch.object(local, "command", side_effect=AssertionError),
        ):
            result = case_flow.run("resume", self.task)
            self.assertEqual(result["monitor"], "ATTACHED_READ_ONLY")
            self.assertEqual(result["new_submissions"], 0)
        with patch("server.windows_job.process_identity", return_value=None):
            self.assertIn("UNCERTAIN", case_flow.run("resume", self.task)["monitor"])

    def test_audit(self):
        self.baseline()
        self.asset.write_bytes(b"mock")
        audit = case_flow.run("audit", self.task)
        self.assertEqual(audit["verdict"], "POSTHOC")
        self.assertTrue(audit["scores"])
        self.assertEqual({s["status"] for s in audit["scores"].values()}, {"NOT_RUN"})
        self.assertEqual(audit["diagnostic_comparisons"].keys(), audit["scores"].keys())
        with self.assertRaises(ValueError):
            case_flow.run("new", self.task, True)

    def test_new_and_cap(self):
        f = self.f
        f.write(dict(f.plan, origin="NEW_FROM_PAPER"))
        paper = f.root / "paper.txt"
        paper.write_text("Example geometry")
        task = f.root / "new.json"
        key = {"paper": "paper", "case_id": "021-A1"}
        ref = {"round_id": "approved", "paper_sha256": local.fr._hash(paper)}
        (f.root / "selection.json").write_text(
            json.dumps(dict(ref, authorized=True, cases=[key]))
        )
        doc = dict(
            key,
            plan=f.path.name,
            paper_file=paper.name,
            round_evidence=dict(
                ref,
                authorization_ref="original task",
                case_source="p1",
                metrics_source="p1",
                selection="selection.json",
                built_sha256=local.fr._hash(f.root / "new.cas.h5"),
            ),
            inputs={
                "x": {"options": [{"kind": "reported", "value": 2, "source": "p1"}]}
            },
            model={"required": ["wall"], "built": {"wall": "evidence"}},
            physics={"wall": "flux"},
            metrics={
                "bulk": {
                    "reference": 300,
                    "source": "p1",
                    "unit": "K",
                    "definition": "mean",
                }
            },
        )
        task.write_text(json.dumps(doc))
        child = fixtures.FLUENT.replace(
            "session.rp_vars.return_value=12",
            "session.rp_vars.side_effect=[0,5] if sys.argv[2]=='solve' else [5,5]",
        )
        cmd = [
            sys.executable,
            "-B",
            "-I",
            "-c",
            child,
            str(fixtures.ROOT),
            "solve",
            child,
        ]
        with patch.object(local, "command", return_value=cmd) as launch:
            result = case_flow.run("new", task, True)
            self.assertEqual(
                result["events"]["termination"], "LIMIT_UNCONFIRMED", result
            )
            self.assertIs(result["events"]["iteration_started"], True)
            self.assertEqual(result["verdict"], "REVIEW")
            with self.assertRaises(ValueError):
                case_flow.run("new", task, True)
            launch.assert_called_once()

    def test_save_capability(self):
        from types import SimpleNamespace
        from unittest.mock import Mock

        method = Mock()
        api = SimpleNamespace(
            settings=SimpleNamespace(file=SimpleNamespace()),
            tui=SimpleNamespace(file=SimpleNamespace(write_case_data=method)),
        )
        with self.assertRaises(ValueError):
            round_events.save231(api, "path")
        method.assert_not_called()
        round_events.save231(api,"result.cas.h5")
        method.assert_called_once_with("result.cas.h5")
        api.settings.file.write_case_data = Mock(side_effect=RuntimeError)
        with self.assertRaises(RuntimeError):
            round_events.save231(api, "path")
        method.assert_called_once()

    def test_no_time_guess(self):
        info = round_events.describe({"state": "SUBMITTED"})
        self.assertIsNone(info["iteration_started"])
        self.assertTrue(all(v is None for v in info["timing"].values()))

    def test_time_key(self):
        self.baseline()
        events = round_events.describe(self.base)
        for _ in range(2):
            round_events.record(self.f.root, events)
        with sqlite3.connect(self.db) as db:
            self.assertEqual(
                db.execute("SELECT count(*) FROM case_timings").fetchone()[0], 1
            )

    def test_unknown_save(self):
        self.assertEqual(
            round_events.describe(
                {"solver": "fluent", "state": "FAILED", "returned": {"at_ns": 1}}
            )["save"],
            "FAILED",
        )

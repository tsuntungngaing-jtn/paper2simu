"""Run the real mesh writer, build worker and Windows Jobs with a synthetic PyFluent API."""

import json
import os
import socket
import sys
import time
import unittest
from pathlib import Path
from unittest.mock import patch

import test_improve_case as previous
import test_local_cases as fx

from server import (
    channel,
    improve_case,
)
from server import channel_revision as builder
from server import local_cases as local
from server import science_workflow as wf

FAKE = (
    fx.BOOT
    + """
import json
from server import channel
cfg=json.loads(Path("input.json").read_bytes())
assert cfg['solve'] is False
legacy=cfg["version"].startswith("23")
api=MagicMock()
api.__version__="0.37.0" if legacy else "0.40.1" if cfg["version"]=="25.2" else "0.43.0"
session=api.launch_fluent.return_value
session.get_fluent_version.return_value=cfg['version']
s=session.settings
def track(node):
    node.get_state.side_effect=lambda: node.set_state.call_args.args[0]
for kind,zone,label in [('fluid','liquid','water'),('solid','base','silicon')]:
    mat=getattr(s.setup.materials,kind)[label]
    mat.get_state.return_value=cfg["model"][label]
    for prop in ['density','viscosity','specific_heat','thermal_conductivity']:
        track(getattr(mat,prop).value)
    region=getattr(s.setup.cell_zone_conditions,kind)[zone]
    track(region.material if legacy else region.general.material)
bc=s.setup.boundary_conditions
bc.wall.get_object_names.return_value=['contact','contact-shadow','heater']
(bc.wall['contact'].thermal_bc if legacy else bc.wall['contact'].thermal.thermal_condition).get_state.return_value='Coupled'
inlet=bc.velocity_inlet['inlet']
track(inlet.vmag.value if legacy else inlet.momentum.velocity_magnitude.value)
track(inlet.t.value if legacy else inlet.thermal.temperature.value)
track(bc.wall['heater'].q.value if legacy else bc.wall['heater'].thermal.heat_flux.value)
track(s.solution.monitor.residual.equations['energy'].absolute_criteria)
def save(file_name):
    assert not s.solution.run_calculation.iterate.called
    assert api.launch_fluent.call_args.kwargs['ui_mode']==('hidden_gui' if legacy else 'no_gui')
    Path(file_name).write_bytes(b'fixture'+Path('channel.msh').read_bytes())
s.file.write_case.side_effect=save
s.file.write.side_effect=lambda file_type,file_name:save(file_name) if file_type=='case' else None
mods={"ansys":MagicMock(),"ansys.fluent":MagicMock(),"ansys.fluent.core":api}
mods["ansys"].fluent.core=api
with patch.dict(sys.modules,mods):
    channel.worker()
    session.exit.assert_called_once()
"""
)


@unittest.skipUnless(os.name == "nt", "Windows Job")
class ChannelRebuild(unittest.TestCase):
    def setUp(self):
        self.t = t = previous.Loop()
        t.setUp()
        self.addCleanup(t.doCleanups)
        f = t.f
        self.root = f.root
        self.model = wf.read(fx.ROOT / "examples/channel.json")
        self.cfg = {
            "version": "24.2",
            "model": self.model,
            "solver": "fluent",
            "solve": False,
        }
        template = dict(self.model, base_m={"$input": "base_m"})
        (f.root / "template.json").write_text(json.dumps(template))
        t.doc.update(
            template="template.json",
            template_type="channel",
            inputs={
                "base_m": {
                    "unit": "m",
                    "positive": True,
                    "assumed_range": {
                        "unit": "m",
                        "basis": "test",
                        "source": "fixture",
                        "lower": 0.0002,
                        "initial": 0.00025,
                        "upper": 0.0003,
                    },
                }
            },
        )
        t.doc["metrics"]["bulk"] = t.doc["metrics"].pop("mean_temperature_K")
        t.proof.update(transport="pyfluent-ownedjob", route="24.2", solver="fluent")
        f.write(dict(f.plan, case_id="A", case="prepared.cas.h5"))
        self.fake = [sys.executable, "-B", "-I", "-c", FAKE, str(fx.ROOT)]
        script = fx.FLUENT.replace(
            "session.rp_vars.return_value=12",
            """session.rp_vars.side_effect=[0,3] if sys.argv[2]=="solve" else [3,3]
def register(cb):
    session.settings.solution.run_calculation.iterate.side_effect=lambda **kwargs: cb("! 3 solution is converged")
    return 1
session.transcript.register_callback.side_effect=register""",
        ).replace(
            '{"bulk":[298]}',
            '{"bulk":[100 if Path("current.cas.h5").read_bytes().startswith(b"fixture") else 150]}',
        )
        t.cmd = [
            sys.executable,
            "-B",
            "-I",
            "-c",
            script,
            str(fx.ROOT),
            "solve",
            script,
        ]

    def start(self):
        root = self.root
        (root / "prepared.cas.h5").write_bytes(b"mock baseline")
        (root / "input.json").write_text(json.dumps(self.cfg))
        (root / "status.json").write_text(
            json.dumps(
                {
                    "phase": "COMPLETE",
                    "host": socket.gethostname(),
                    "solve_requested": False,
                    "derived": channel.compile_case(self.model),
                }
            )
        )
        hashes = {
            n: local.fr._hash(root / n)
            for n in ["prepared.cas.h5", "input.json", "status.json"]
        }
        (root / "manifest.json").write_text(
            json.dumps({"exit_code": 0, "active_at_close": 0, "sha256": hashes})
        )
        self.t.baseline()

    def test_build_then_revise(self):
        self.start()
        t = self.t
        with (
            patch.object(builder, "command", return_value=self.fake) as build,
            patch.object(local, "command", return_value=t.cmd) as solve,
        ):
            preview = improve_case.run(t.task)
            self.assertEqual(preview["state"], "BUILD_PROPOSED", preview)
            self.assertFalse(build.called)
            r = improve_case.run(t.task, True)
            self.assertEqual(r["state"], "CONDITIONAL_PASS", r)
            self.assertEqual(r["new_submissions"], 1)
            self.assertEqual(r["best"]["point"], {"base_m": 0.0002})
            folder = Path(r["builds"][0]["source"]).parent
            self.assertFalse(wf.read(folder / "status.json")["solve_requested"])
            self.assertEqual(
                wf.read(folder / "job.json")["deadline_ns"], r["deadline_ns"]
            )
            self.assertEqual(improve_case.run(t.task, True)["new_submissions"], 0)
            self.assertEqual((build.call_count, solve.call_count), (1, 1))
            (folder / "prepared.cas.h5").write_bytes(b"modified")
            self.assertEqual(
                improve_case.run(t.task, True)["state"], "REVISION_MISMATCH"
            )

    def test_interrupt_after_build(self):
        self.start()
        with (
            patch.object(builder, "command", return_value=self.fake) as build,
            patch.object(local, "command", return_value=self.t.cmd) as solve,
        ):
            with (
                patch.object(builder, "check", side_effect=KeyboardInterrupt),
                self.assertRaises(KeyboardInterrupt),
            ):
                improve_case.run(self.t.task, True)
            self.assertFalse(solve.called)
            result = improve_case.run(self.t.task, True)
            self.assertEqual(result["state"], "CONDITIONAL_PASS", result)
            self.assertEqual(build.call_count, 1)
            self.assertEqual(solve.call_count, 1)

    def test_managed(self):
        self.start()
        with (
            patch.dict(os.environ, {"PAPER2SIMU_REQUIRE_A04_GATE": "1"}),
            patch.object(builder, "command", side_effect=AssertionError),
        ):
            self.assertEqual(
                improve_case.run(self.t.task, True)["state"], "BUILD_REVIEW"
            )

    def test_two_rebuilds(self):
        self.t.doc["improvement"]["max_revisions"] = 2
        self.start()
        script = self.t.cmd[-1].replace("100 if Path", "160 if Path")
        cmd = [*self.t.cmd[:4], script, *self.t.cmd[5:-1], script]
        with (
            patch.object(builder, "command", return_value=self.fake) as build,
            patch.object(local, "command", return_value=cmd) as solve,
        ):
            result = improve_case.run(self.t.task, True)
            self.assertEqual(result["state"], "BUDGET_EXHAUSTED", result)
            self.assertEqual(result["best"]["point"], {"base_m": 0.00025})
            self.assertEqual(len({t["asset"] for t in result["history"]}), 3)
            self.assertEqual(improve_case.run(self.t.task, True)["new_submissions"], 0)
            self.assertEqual(build.call_count, 2)
            self.assertEqual(solve.call_count, 2)

    def test_baseline_inferred_version(self):
        self.t.f.write(
            {
                "case_id": "A",
                "case": "prepared.cas.h5",
                "reports": ["bulk"],
                "iterations": 5,
            }
        )
        with patch("server.vendor_connect.PC7", socket.gethostname().upper()), patch(
            "server.vendor_connect.PC8", "UNUSED-SYNTHETIC"
        ):
            self.start()
        with (
            patch.object(builder, "command", return_value=self.fake),
            patch.object(local, "command", return_value=self.t.cmd) as solve,
        ):
            result = improve_case.run(self.t.task, True)
            self.assertEqual(result["state"], "CONDITIONAL_PASS")
            self.assertEqual(improve_case.run(self.t.task, True)["new_submissions"], 0)
            self.assertEqual(solve.call_count, 1)

    def test_legacy_worker(self):
        self.cfg["version"] = "23.1.0"
        (self.root / "input.json").write_text(json.dumps(self.cfg))
        with patch.object(builder, "command", return_value=self.fake):
            job = builder.build(self.root, time.time_ns() + 30 * 10**9)
        self.assertTrue(builder.check(self.root, self.cfg, job))
        s = wf.read(self.root / "status.json")
        s["heater"] *= 2
        (self.root / "status.json").write_text(json.dumps(s))
        with self.assertRaises(ValueError):
            builder.check(self.root, self.cfg, job)

    def test_proof_and_identity(self):
        self.start()
        t = self.t
        with (
            patch.object(builder, "command", side_effect=AssertionError),
            patch.object(local, "command", side_effect=AssertionError),
        ):
            t.proof["phase"] = "mesh"
            t.write()
            self.assertEqual(improve_case.run(t.task, True)["state"], "BUILD_REVIEW")
            (self.root / "status.json").write_bytes(b"{}")
            self.assertEqual(improve_case.run(t.task, True)["state"], "BUILD_REQUIRED")

    def test_deadline(self):
        with (
            patch.object(
                builder,
                "command",
                return_value=[
                    sys.executable,
                    "-I",
                    "-c",
                    "import time; time.sleep(20)",
                ],
            ),
            self.assertRaises(TimeoutError),
        ):
            builder.build(self.root, time.time_ns() + 500_000_000)
        job = wf.read(self.root / "job.json")
        self.assertEqual(job["active_at_close"], 0)
        self.assertEqual(job["exit_code"], 124)

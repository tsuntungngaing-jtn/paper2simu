"""Offline protocol tests only. No external solver or source corpus."""
import hashlib
import tempfile
import unittest
from pathlib import Path
from unittest.mock import MagicMock

from server.fluent_held_cht import HeldFluentCHT
from server.scientific_readback import balance, diagnose, inlet, semantics


class Diagnostics(unittest.TestCase):
    def test_measured(self):
        result = inlet(area_m2=1,volume_in_m3_s=0.45166,rho_kg_m3=1000,
                       mu_pa_s=0.001,target_re=600,length_m=0.001)
        self.assertAlmostEqual(result["measured_re"],451.66)
        self.assertAlmostEqual(result["relative_error"],148.34/600)

    def test_missing_outlet_and_storage(self):
        self.assertEqual(balance(expected_faces=["a","b"],outward={"a":-5,"b":3},
                                 source=0,accumulation=2)["residual"],0)
        row = diagnose({"mass":dict(expected_faces=["a","b"],outward={"a":-5},
                                    source=0,accumulation=0)})
        self.assertEqual(row["diagnostics"]["mass"]["status"],"NEEDS_EVIDENCE")
        self.assertEqual(row["acceptance"],"NOT_EVALUATED")

    def test_incomplete_metric(self):
        self.assertIn("weighting", semantics(reference={},observed={})["unresolved_or_different"])


class Held(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name).resolve()
        mesh = root/"flow.msh.h5"
        mesh.write_bytes(b"mesh")
        self.scope = dict(output_root=str(root),model_sha256=hashlib.sha256(b"mesh").hexdigest(),
                          solver="fluent",route="fluent_pyfluent",operation="solve")
        facts = dict(build="fixture",cells=10,units="m",bounds=[0,1],
                     fluid=["f"],solid=["s"],wall_shadow=[["w","shadow"]])
        self.observe = MagicMock(return_value=dict(facts,coupled_pairs=facts["wall_shadow"]))
        self.recipe = dict(mesh=str(mesh),mesh_facts=facts,iterations=2,
            materials={"fluid":{"water":{"density":998}},"solid":{"silicon":{"density":2330}}},
            zones={"fluid":{"f":{"material":"water"}},"solid":{"s":{"material":"silicon"}}},
            boundaries={"velocity_inlet":{"in":{"value":1}},"pressure_outlet":{"out":{"value":0}},"wall":{"w":{"thermal":{"thermal_condition":"Coupled"}}}},
            reports={"flux":{"mass":{"boundaries":["in"]}}})
        self.session = MagicMock()
        self.s = self.session.settings
        self.s.setup.models.energy.enabled.get_state.return_value = True
        for name,parent in [("materials",self.s.setup.materials),("zones",self.s.setup.cell_zone_conditions),
                            ("boundaries",self.s.setup.boundary_conditions),("reports",self.s.solution.report_definitions)]:
            for kind,items in self.recipe[name].items():
                for key,state in items.items():
                    getattr(parent,kind)[key].get_state.return_value = state
        self.s.file.write_case.side_effect = lambda file_name: Path(file_name).write_bytes(b"prepared")
        def save(file_name):
            Path(file_name).write_bytes(b"case")
            (root/"result.dat.h5").write_bytes(b"data")
        self.s.file.write_case_data.side_effect = save
        self.adapter = HeldFluentCHT(scope=self.scope,recipe=self.recipe,
            open_owned=lambda:self.session,observe_mesh=self.observe)

    def test_checkpoint_before_readback(self):
        a = self.adapter
        a.prepare_held()
        iterate = self.s.solution.run_calculation.iterate
        iterate.assert_not_called()
        self.assertEqual(a.receipt["stages"]["build"],"PREPARED")
        self.assertEqual(a.receipt["stages"]["submission"],"NOT_RUN")
        a.solve_once()
        a.save_and_close()
        with self.assertRaises(RuntimeError):
            a.solve_once()
        fresh = MagicMock()
        fresh.settings.setup = self.s.setup
        fresh.settings.solution.report_definitions = self.s.solution.report_definitions
        fresh.settings.solution.report_definitions.compute.side_effect = ValueError("expression")
        with self.assertRaisesRegex(ValueError,"expression"):
            a.reopen(lambda:fresh)
        iterate.assert_called_once_with(iter_count=2)
        fresh.settings.solution.run_calculation.iterate.assert_not_called()
        fresh.exit.assert_called_once()
        self.assertEqual(a.receipt["stages"], dict(connection="SESSION_RETURNED",
            build="PREPARED",submission="ITERATE_RETURNED",stop="NOT_RUN",
            save="PAIR_HASHED",reopen="FRESH_READ_RETURNED"))
        self.assertEqual((a.root/"result.dat.h5").read_bytes(),b"data")

    def test_iteration_return_does_not_prove_save(self):
        a=self.adapter
        a.prepare_held()
        a.solve_once()
        self.s.file.write_case_data.side_effect=OSError("no storage")
        with self.assertRaises(OSError):
            a.save_and_close()
        self.assertEqual(a.receipt["stages"]["submission"],"ITERATE_RETURNED")
        self.assertNotIn("pair",a.receipt)
        self.assertNotEqual(a.receipt["stages"]["save"],"PAIR_HASHED")
        self.assertEqual(a.receipt["stages"]["reopen"],"NOT_RUN")

    def test_mismatched_coupling(self):
        self.observe.return_value["coupled_pairs"] = []
        with self.assertRaisesRegex(ValueError,"coupled"):
            self.adapter.prepare_held()
        self.s.file.write_case.assert_not_called()
        self.s.solution.run_calculation.iterate.assert_not_called()

    def test_wrong_build(self):
        self.observe.return_value["build"] = "wrong"
        with self.assertRaisesRegex(ValueError,"build"):
            self.adapter.prepare_held()
        self.s.setup.models.energy.enabled.set_state.assert_not_called()

    def test_three_attempts_no_leakage(self):
        a = self.adapter
        a.prepare_held()
        a.solve_once()
        a.save_and_close()
        def fresh():
            session = MagicMock()
            session.settings.setup = self.s.setup
            session.settings.solution.report_definitions = self.s.solution.report_definitions
            return session
        self.s.solution.report_definitions.compute.side_effect = [
            {"mass":123},ValueError("bad expression"),{"mass":321}]
        first = a.reopen(fresh)
        with self.assertRaises(ValueError):
            a.reopen(fresh)
        failed = a.receipt
        self.assertEqual(failed["extraction"],"FAILED")
        self.assertNotIn("raw_reports",failed)
        final = a.reopen(fresh)
        self.assertEqual(len({r["attempt_id"] for r in [first,failed,final]}),3)
        self.assertNotIn("readback_error",final)
        self.assertEqual(final["raw_reports"],{"mass":321})
        self.assertEqual(first["raw_reports"],{"mass":123})
        (a.root/"result.dat.h5").write_bytes(b"changed")
        with self.assertRaises(ValueError):
            a.reopen(fresh)
        self.assertNotIn("raw_reports",a.receipt)
        self.assertFalse(a.receipt["reopened"])

    def test_cli_fluent_dispatch(self):
        import contextlib, io, json
        from unittest.mock import patch
        from server.cli import main
        bridge = MagicMock()
        bridge.authority.verify.return_value = True
        bridge.finalize.return_value = {"scientific_status":"NOT_RUN"}
        host = MagicMock()
        host.name = "site"
        self.scope["operation_id"] = "op"
        host.load.return_value.return_value = dict(scope=self.scope,bridge=bridge,
            native_run_id="run",capability_receipt={},recipe=self.recipe,
            open_owned=lambda:self.session,observe_mesh=self.observe)
        output = io.StringIO()
        with patch("server.cli.metadata.entry_points",return_value=[host]),contextlib.redirect_stdout(output):
            main(["native","run","site","op"])
        self.assertIn("pair",json.loads(output.getvalue())["checkpoint"])
        bridge.reserve.assert_called_once()
        bridge.before_native_solve.assert_called_once()
        self.s.solution.run_calculation.iterate.assert_called_once()
        bridge.finalize.assert_called_once()

    def test_invalid_diagnostic_isolated(self):
        import json
        found = diagnose(dict(metric=dict(reference=None,observed={}),
            mass=dict(expected_faces="ab",outward={"a":-1,"b":1},source=0,accumulation=0),
            heat=dict(area_m2=1e308,flux_w_m2=10,specified_power_w=1),
            energy=dict(expected_faces=["a"],outward={"a":0},source=0,accumulation=0)))
        json.dumps(found,allow_nan=False)
        for key in ("metric","mass","heat"):
            self.assertEqual(found["diagnostics"][key]["status"],"NEEDS_EVIDENCE")
        self.assertEqual(found["diagnostics"]["energy"]["residual"],0)

    def test_distributed_skill_navigation(self):
        import re
        import posixpath
        from scripts.release import public_files
        files = dict(public_files())
        for path in ("paper2simu/SKILL.md","paper2simu/procedures.md","docs/v070.md"):
            for target in re.findall(r"\]\(([^)]+)\)",files[path].decode()):
                if target.startswith(("https:","http:","#")):
                    continue
                link = posixpath.join(posixpath.dirname(path),target.split("#")[0])
                self.assertIn(posixpath.normpath(link),files)

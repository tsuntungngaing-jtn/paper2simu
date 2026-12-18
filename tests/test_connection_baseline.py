"""Offline observations only. No vendor import or network operations."""

import sys
import unittest
from copy import deepcopy
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

from server.channel_fluent import _configure_zone, build
from server.connection_baseline import (
    SCHEMA,
    STAGES,
    absolute_deadline,
    paired_scope,
    summarize,
)

H = "a" * 64


def pair():
    path = {
        "host": "fixture",
        "build": "24.2 mock",
        "api": "PyFluent",
        "api_version": "mock",
        "route": "fluent_pyfluent",
        "command": "channel fluent double no_gui",
        "cores": 1,
        "mpi": "local",
        "isolation": "OwnedJob",
        "executable_sha256": H,
        "code_sha256": H,
        "package_sha256": H,
    }
    normal = {
        "id": "normal",
        "kind": "normal",
        "layer": "fixture",
        "path": path,
        "asset_sha256": H,
        "job_id": "job1",
        "receipt_sha256": H,
        "stages": dict.fromkeys(STAGES, "NOT_RUN"),
    }
    for name in (
        "connection",
        "iterations",
        "solve_return",
        "save",
        "same_session_zero",
        "release",
    ):
        normal["stages"][name] = "OBSERVED"
    stop = deepcopy(normal)
    stop.update(
        id="expiry",
        kind="expiry",
        job_id="job2",
        receipt_sha256="b" * 64,
        exit_code=124,
        load="MESH",
        stages=dict.fromkeys(STAGES, "NOT_RUN"),
    )
    stop["stages"].update(mesh_stop="OBSERVED", release="OBSERVED")
    return normal, stop


class Freeze(unittest.TestCase):
    def test_stage_boundaries(self):
        a, b = pair()
        report = summarize({"schema": SCHEMA, "records": [a, b], "pairs": [["normal", "expiry"]]})
        self.assertFalse(report["native_execution_authorized"])
        self.assertEqual(report["pairs"][0]["scope"], "MESH_STOP_ONLY")
        self.assertEqual(report["observations"][0]["stages"]["fresh_process_zero"], "NOT_RUN")
        b["stages"]["iteration_stop"] = "OBSERVED"
        with self.assertRaises(ValueError):
            summarize({"schema": SCHEMA, "records": [a, b], "pairs": []})
        b["load"] = "ITERATION"
        b["stages"]["mesh_stop"] = "NOT_RUN"
        self.assertEqual(paired_scope(a, b), "ITERATION_STOP_ONLY")
        a["stages"]["save"] = "NOT_RUN"
        self.assertEqual(paired_scope(a, b), "INCOMPLETE_NORMAL")

    def test_no_transfer(self):
        for key, value in {
            "host": "PC8",
            "route": "fluent_journal_batch",
            "api": "MCP",
            "build": "23.1",
            "cores": 8,
            "mpi": "parallel",
            "code_sha256": "c" * 64,
        }.items():
            a, b = pair()
            b["path"][key] = value
            self.assertEqual(paired_scope(a, b), "UNMATCHED_PATH")
        a, b = pair()
        self.assertEqual(paired_scope(a, dict(b, asset_sha256="b" * 64)), "UNMATCHED_MODEL")
        self.assertEqual(paired_scope(a, dict(b, job_id=a["job_id"])), "UNPAIRED")
        self.assertEqual(paired_scope(a, dict(b, receipt_sha256=H)), "UNPAIRED")
        b["stages"]["release"] = "PARTIAL"
        self.assertEqual(paired_scope(a, b), "UNCONFIRMED_STOP")
        a["path"]["mpi"] = None
        self.assertEqual(paired_scope(a, b), "INCOMPLETE_PATH")

    def test_absolute_not_relative(self):
        self.assertIsNone(absolute_deadline(None))
        first = 2_000_000_000
        reconnect = first + 10_000 * 10**9
        self.assertEqual(absolute_deadline(first) - reconnect, 4400 * 10**9)
        self.assertLess(absolute_deadline(first), first + 14401 * 10**9)

    def test_versioned_launch_and_mesh_timeout(self):
        for version, ui in (("23.1", "hidden_gui"), ("24.2", "no_gui")):
            core = MagicMock()
            session = core.launch_fluent.return_value
            session.settings.file.read_mesh.side_effect = TimeoutError()
            phases = []

            def update(phase, phases=phases, **values):
                phases.append(phase)

            with (
                patch.dict(
                    sys.modules,
                    {
                        "ansys": SimpleNamespace(fluent=SimpleNamespace(core=core)),
                        "ansys.fluent": SimpleNamespace(core=core),
                        "ansys.fluent.core": core,
                    },
                ),
                patch("server.channel_fluent.write_mesh"),
                self.assertRaises(TimeoutError),
            ):
                build({}, {"version": version, "solve": True}, update)
            self.assertEqual(core.launch_fluent.call_args.kwargs["ui_mode"], ui)
            self.assertEqual(phases, ["MESH_CREATED", "CONNECTED", "READING_MESH"])
            session.settings.solution.run_calculation.iterate.assert_not_called()
            session.exit.assert_called_once()

    def test_v231_no_optional_label_but_readback_mandatory(self):
        properties = {"rho": 997, "mu": 0.00089, "cp": 4180, "k": 0.6}
        mat = SimpleNamespace()
        for name, key in zip(
            ("density", "viscosity", "specific_heat", "thermal_conductivity"),
            properties,
            strict=True,
        ):
            prop = MagicMock()
            prop.value.get_state.return_value = properties[key]
            setattr(mat, name, prop)
        region = SimpleNamespace(material=MagicMock())
        region.material.get_state.return_value = "water"
        _configure_zone(mat, region, "water", properties, True)
        region.material.set_state.assert_called_once_with("water")
        region.material.get_state.return_value = "air"
        with self.assertRaisesRegex(ValueError, "wrong material"):
            _configure_zone(mat, region, "water", properties, True)
        mat.specific_heat.value.get_state.return_value = 1
        with self.assertRaisesRegex(ValueError, "specific_heat"):
            _configure_zone(mat, region, "water", properties, True)

    def test_v242_binding_unchanged(self):
        mat, region = MagicMock(), MagicMock()
        region.general.material.get_state.return_value = "silicon"
        _configure_zone(mat, region, "silicon", {}, False)
        region.general.material.set_state.assert_called_once_with("silicon")
        mat.chemical_formula.set_state.assert_called_once_with("si")

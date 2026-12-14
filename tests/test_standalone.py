"""Offline only. Fixtures exercise orchestration, never vendor execution."""
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from server import standalone as s
from server.cli import native


class Standalone(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name).resolve()
        (self.root/"license").mkdir()
        self.idle = dict(processes=[], freeKiB=6000000, load=5)

    def test_cli_no_policy(self):
        with patch.object(s,"run_heat",return_value=dict(state="CHECK_ONLY")) as run:
            self.assertEqual(native(["standalone","--check-only"]),0)
            run.assert_called_once_with(None,True)
            with self.assertRaises(SystemExit):
                native(["standalone","case.mph"])
            with self.assertRaises(SystemExit):
                native(["local"])

    def test_no_mcp_inheritance_or_managed_downgrade(self):
        self.assertFalse(s.managed({"COMSOL_OUTPUT_ROOT":"old","PAPER2SIMU_ALLOW_ISOLATED":"1"}))
        for key in ("PAPER2SIMU_COORDINATION_DB","PAPER2SIMU_REQUIRE_A04_GATE",
                    "PAPER2SIMU_REQUIRE_CASE_CLOCK","PAPER2SIMU_RESOURCE_ID","COMSOL_TOOL_ROLE"):
            self.assertTrue(s.managed({key:"1"}))

    def test_process_inventory(self):
        class Reply:
            stdout = b'{"processes":[]}'
        with patch.dict(os.environ,SystemRoot="C:/Windows"), patch.object(
                s.subprocess,"run",return_value=Reply()) as probe:
            s.observe()
            script = probe.call_args.args[0][-1]
            self.assertIn("comsol",script)
            self.assertNotIn("|ansys|",script)
        busy = dict(self.idle,processes=[dict(ProcessId=7)])
        self.assertEqual(s.resources(busy,8),"SIMULATION_BUSY")
        self.assertIsNone(s.resources(busy,7))
        for override in (dict(load=None),dict(freeKiB=1),dict(load=95)):
            self.assertEqual(s.resources(dict(self.idle,**override)),"RESOURCE_HEADROOM")

    @patch.dict(os.environ,{},clear=True)
    def test_license_discovery_is_not_entitlement(self):
        path = self.root/"license/license.dat"
        self.assertEqual(s.license_source(self.root),("UNKNOWN",None))
        path.write_text("SERVER test host")
        self.assertEqual(s.license_source(self.root)[0],"FILE")
        with patch.object(s.sys.stdin,"isatty",return_value=False):
            self.assertFalse(s.holder_confirmation(self.root,dict(source="FILE")))
        path.write_text("ISSUER=Team SolidSQUAD")
        os.environ["LMCOMSOL_LICENSE_FILE"]="1718@host"
        self.assertEqual(s.license_source(self.root)[0],"SUSPECT")
        self.assertFalse(s.holder_confirmation(self.root,dict(source="SUSPECT")))

    def fake(self,phase):
        if phase != "verify":
            (self.root/("Original.mph" if phase=="build" else "Modified.mph")).write_text(phase)
        for name in {"build":["T01"],"edit":["T02","T04"],"verify":["T05"]}[phase]:
            (self.root/(name+".csv")).write_text("min_K,290\nmax_K,310\nmean_K,300\ncenter_K,300\nflux_W_m2,2000\n")

    def test_mock_lifecycle(self):
        report={}
        phases=[]
        def launch(stage):
            phases.append(stage)
            self.fake(stage)
        s.lifecycle(self.root,report,launch,lambda:None)
        self.assertEqual(phases,["build","edit","verify"])
        self.assertEqual(len(report["mph_sha256"]),2)
        self.assertNotIn("T03",report)

    def test_original_tamper(self):
        def launch(stage):
            self.fake(stage)
            if stage=="edit":
                (self.root/"Original.mph").write_text("changed")
        with self.assertRaisesRegex(ValueError,"saved MPH changed"):
            s.lifecycle(self.root,{},launch,lambda:None)

    def test_reopen_mismatch(self):
        def launch(stage):
            self.fake(stage)
            if stage=="verify":
                p=self.root/"T05.csv"
                p.write_text(p.read_text().replace("300","301"))
        with self.assertRaisesRegex(ValueError,"reopened results"):
            s.lifecycle(self.root,{},launch,lambda:None)

    @unittest.skipUnless(os.name=="nt","Windows launcher")
    def test_busy_never_launches(self):
        with patch.dict(os.environ,LOCALAPPDATA=str(self.root)), patch.object(
                s,"discover",return_value=self.root), patch.object(s,"tools",return_value=self.root), patch.object(
                s,"version",return_value=(6,4)),patch.object(s,"sha",return_value="mock"),patch.object(
                s,"observe",return_value=dict(self.idle,processes=[dict(ProcessId=5)])),patch.object(
                s,"owned") as run,patch.object(s,"holder_confirmation") as ask:
            report=s.run_heat()
            self.assertEqual(report["state"],"SIMULATION_BUSY")
            self.assertEqual(json.loads((Path(report["folder"])/"status.json").read_text()),report)
            run.assert_not_called()
            ask.assert_not_called()

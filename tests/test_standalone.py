"""Offline only. Fixtures exercise orchestration, never vendor execution."""
import json
import os
from pathlib import Path
import tempfile
import subprocess
import sys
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
                s,"owned") as run:
            report=s.run_heat()
            self.assertEqual(report["state"],"SIMULATION_BUSY")
            self.assertEqual(json.loads((Path(report["folder"])/"status.json").read_text()),report)
            run.assert_not_called()

    def test_delayed_accounting(self):
        from unittest.mock import Mock
        job = Mock()
        job.active.side_effect = [1,1,0]
        s.wait_empty(job)
        job.active.side_effect = None
        job.active.return_value = 1
        with self.assertRaisesRegex(RuntimeError,"did not drain"):
            s.wait_empty(job,grace=0)

    @unittest.skipUnless(os.name=="nt","Windows Job Object")
    def test_windows_owned_only(self):
        try:
            import win32job
        except ImportError:
            self.skipTest("optional isolated extra absent")
        def run(name,code,timeout):
            return s.owned([sys.executable,"-I","-S","-c","assert input()=='START';"+code],
                           self.root,os.environ,self.root/name,timeout,lambda pid: None)
        with self.assertRaises(subprocess.TimeoutExpired):
            run("timeout","import time; time.sleep(30)",.25)
        for i in range(5):
            self.assertGreater(run(str(i),"pass",10),0)

    @unittest.skipUnless(os.name=="nt","Windows launcher")
    def test_mock_fresh_context_without_policy(self):
        from contextlib import ExitStack, nullcontext
        from unittest.mock import Mock
        # No real launch or license. Exercise the full command with MOCK events.
        def worker(cmd,folder,env,log,timeout,release=None):
            if release is None:
                return 7
            release(8)
            stage=cmd[-1]
            self.root=folder
            self.fake(stage)
            if stage!="verify":
                with (folder/"events.log").open("a") as stream:
                    stream.write(stage+" SOLVE_CALL\n"+stage+" SOLVE_RETURN\n")
        with ExitStack() as stack:
            stack.enter_context(patch.dict(os.environ,{"LOCALAPPDATA":str(self.root)},clear=True))
            for name,result in dict(discover=self.root,tools=self.root,version=(6,4),
                     observe=self.idle,
                     exclusive=nullcontext(),compile_worker=["mock"]).items():
                stack.enter_context(patch.object(s,name,return_value=result))
            for name in ("java.exe","javac.exe"):
                (self.root/name).write_text("MOCK")
            stack.enter_context(patch.object(s,"owned",side_effect=worker))
            blocked=stack.enter_context(patch("server.java_local.run",side_effect=AssertionError))
            stack.enter_context(patch("builtins.input",side_effect=AssertionError))
            stack.enter_context(patch.object(s.sys,"stdin",None))
            result=s.run_heat()
            self.assertEqual(result["license"],"LICENSE_UNVERIFIED")
            self.assertEqual(result["vendor_checkout"],"NOT_OBSERVED")
            blocked.assert_not_called()
            self.assertEqual(result["state"],"API_PASS",result)
            self.assertEqual(result["T03"],"NOT_RUN")
            self.assertEqual(result["solve_returns"],2)

    @unittest.skipUnless(os.name=="nt","Windows launcher")
    def test_mock_vendor_refusal(self):
        from contextlib import nullcontext
        def refused(folder, report, launch, save):
            (folder/"events.log").write_text("edit CHECKOUT_REFUSED\n")
            raise RuntimeError("vendor refused")
        with patch.dict(os.environ,{"LOCALAPPDATA":str(self.root)},clear=True), patch.object(
                s,"discover",return_value=self.root), patch.object(s,"tools",return_value=self.root), patch.object(
                s,"version",return_value=(6,4)), patch.object(s,"sha",return_value="mock"), patch.object(
                s,"observe",return_value=self.idle), patch.object(s,"owned",return_value=7), patch.object(
                s,"exclusive",return_value=nullcontext()), patch.object(s,"compile_worker",return_value=["mock"]), patch.object(
                s,"lifecycle",side_effect=refused):
            report=s.run_heat()
            self.assertEqual(report["state"],"ERROR")
            self.assertEqual(report["vendor_checkout"],"REFUSED")
            self.assertEqual(report["license"],"LICENSE_UNVERIFIED")

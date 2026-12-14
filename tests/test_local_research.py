import os
from pathlib import Path
import sqlite3
import sys
import tempfile
import time
import unittest
from types import SimpleNamespace
from unittest.mock import patch

from server import local_research as r
from server.cli import native


class Research(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.folder = Path(tmp.name).resolve()
        self.db = sqlite3.connect(self.folder/"test.sqlite")
        self.addCleanup(self.db.close)
        self.args = SimpleNamespace(paper="paper",case="a",limit=3,prior=1)

    def reserve(self):
        budget=r.Budget(self.db,self.args)
        budget.check(self.folder,"digest")
        return budget

    def test_prior_duplicate_and_cap(self):
        self.reserve().returned()
        with self.assertRaisesRegex(ValueError,"duplicate"):
            self.reserve()
        self.args.case="b"
        self.args.limit=10
        with self.assertRaisesRegex(ValueError,"changed"):
            self.reserve()
        self.args.limit=3
        self.reserve().returned()
        self.args.case="c"
        with self.assertRaisesRegex(ValueError,"exhausted"):
            self.reserve()

    def test_uncertain_stays_reserved(self):
        self.reserve()
        self.args.case="b"
        with self.assertRaisesRegex(ValueError,"unresolved"):
            self.reserve()

    def test_preflight_costs_nothing(self):
        for _ in range(3):
            r.Budget(self.db,self.args).check()
        self.assertEqual(self.db.execute("SELECT count(*) FROM attempts").fetchone()[0],0)

    def test_recipe(self):
        p=self.folder/"case.java"
        p.write_bytes(r.sources()["NativeRecipe.java"])
        with self.assertRaises(ValueError):
            r.recipe_files(p)
        p.write_bytes(b"reviewed test double")
        self.assertEqual(r.recipe_files(p)["NativeRecipe.java"],p.read_bytes())

    def test_no_entry_points(self):
        with patch("server.cli.metadata.entry_points",side_effect=AssertionError), patch.object(
                r,"run",return_value=dict(state="CHECK_ONLY")):
            self.assertEqual(native(["research","case.java","--paper","p","--case","x",
                          "--prior","0","--limit","1","--seconds","60","--check-only"]),0)

    @unittest.skipUnless(os.name=="nt","Windows process")
    def test_mock_protocol_real_child(self):
        try:
            import win32job
        except ImportError:
            self.skipTest("Windows isolated extra absent")
        script=self.folder/"mock.py"
        script.write_text("""
import hashlib
from pathlib import Path
key=input()
for request,response in zip(("PREPARE","SOLVE","SAVE"),("HELD","RETURNED","REOPENED")):
    assert input()==request+" "+key
    if request=="SAVE":
        Path("model.mph").write_bytes(b"MOCK")
        Path("original.sha256.bin").write_bytes(hashlib.sha256(b"MOCK").digest())
        Path("edited.mph").write_bytes(b"MOCK_EDIT")
        Path("edit-copy.txt").write_text("edited.mph")
        Path("results.csv").write_text("quantity,computed,reopened\\nmock,1,1\\n")
    print("P2S "+response+" "+key,flush=True)
""")
        report={}
        idle=dict(processes=[],freeKiB=8000000,load=2)
        with patch("server.comsol_java.compile_worker",return_value=[sys.executable,"-I",str(script)]),patch.object(
                r,"observe",return_value=idle):
            r.execute(self.args,self.folder,r.sources(),self.folder,self.db,report,time.monotonic_ns()+30*10**9)
        self.assertEqual(report["solver"],"SOLVE_RETURNED")
        self.assertEqual(report["native_outputs"]["scientific_status"],"NOT_RUN")
        with self.assertRaisesRegex(ValueError,"duplicate"):
            self.reserve()

    @unittest.skipUnless(os.name=="nt","Windows launcher")
    def test_no_automatic_downgrade_or_busy_start(self):
        from contextlib import ExitStack
        self.args.root=None
        self.args.seconds=60
        self.args.check_only=False
        self.args.recipe="mock"
        for env,procs,state in [({"PAPER2SIMU_COORDINATION_DB":"managed"},[],"ERROR"),
                                ({},[dict(ProcessId=12)],"SIMULATION_BUSY")]:
            with ExitStack() as stack:
                stack.enter_context(patch.dict(os.environ,dict(env,LOCALAPPDATA=str(self.folder)),clear=True))
                for name,result in dict(discover=self.folder,tools=self.folder,version=(6,4),
                        sha="mock",recipe_files=r.sources(),observe=dict(processes=procs,load=1,freeKiB=8000000)).items():
                    stack.enter_context(patch.object(r,name,return_value=result))
                executor=stack.enter_context(patch.object(r,"execute"))
                report=r.run(self.args)
                executor.assert_not_called()
                self.assertEqual(report["state"],state)
                self.assertEqual(report["solver"],"SOLVER_NOT_STARTED")

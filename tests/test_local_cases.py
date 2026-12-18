"""Real local Windows jobs with synthetic vendor processes only."""
from contextlib import redirect_stdout, redirect_stderr
import io
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from unittest.mock import patch

from server import cli, local_cases as local, local_workers
import test_fluent_round as fake
from tests.test_comsol_java_lifecycle import CHILD as JAVA

ROOT = Path(__file__).resolve().parents[1]
BOOT = """import sys,os
sys.path.insert(0,sys.argv[1])
from server import local_workers as w
from pathlib import Path
from unittest.mock import patch,MagicMock
"""
FLUENT = BOOT + """
api=MagicMock()
session=api.launch_fluent.return_value
session.get_fluent_version.return_value="24.2"
session.rp_vars.return_value=12
session.settings.solution.report_definitions.compute.return_value=[{"bulk":[298]}]
def save(file_name):
    Path(file_name).write_bytes(b'fake case')
    Path('result.dat.h5').write_bytes(b'fake data')
session.settings.file.write_case_data.side_effect=save
mods={"ansys":MagicMock(),"ansys.fluent":MagicMock(),"ansys.fluent.core":api}
mods["ansys"].fluent.core=api
with patch.dict(sys.modules,mods),patch.object(w,"command",lambda mode: [sys.executable,'-I','-B','-c',sys.argv[3],sys.argv[1],mode,sys.argv[3]]):
    w.worker(sys.argv[2])
    assert session.exit.called
    assert api.launch_fluent.call_args.kwargs['ui_mode']=='no_gui'
    assert session.settings.solution.run_calculation.iterate.call_count==(1 if sys.argv[2]=='solve' else 0)
"""
COMSOL = BOOT + """
with patch('server.local_research.discover',return_value=Path.cwd()),patch('server.comsol_java.compile_worker',return_value=[sys.executable,'-I','-B','-u','-c',sys.argv[2],'ok']):
    w.worker('solve')
"""


@unittest.skipUnless(os.name=="nt","local Windows Job")
class Ordinary(unittest.TestCase):
    def setUp(self):
        temp=tempfile.TemporaryDirectory()
        # Job accounting may reach zero before Windows releases the last test log.
        # Only retry removal of this fixture directory, after all assertions.
        def cleanup_fixture():
            end=time.monotonic()+2
            while True:
                try:
                    temp.cleanup()
                    return
                except PermissionError as exc:
                    if getattr(exc,"winerror",None) not in (5,32) or time.monotonic()>=end:
                        raise
                    time.sleep(.05)
        self.addCleanup(cleanup_fixture)
        self.root=Path(temp.name).resolve()
        self.path=self.root/"reproduction-cases.json"
        (self.root/"new.cas.h5").write_bytes(b"mock")
        (self.root/"recipe.java").write_bytes(b"test double only")
        self.plan=dict(case_id="021-A1",case="new.cas.h5",reports=["bulk"],
                       iterations=5,version="24.2")
        self.write(self.plan)
        env = {k:v for k,v in os.environ.items() if not k.startswith("PAPER2SIMU_") and k!="COMSOL_TOOL_ROLE"}
        # Swap the mapping without clearing process-wide empty Git settings on Windows.
        p=patch.object(os,"environ",env)
        p.start()
        self.addCleanup(p.stop)

    def write(self,*rows):
        self.path.write_text(json.dumps(dict(paper="paper",cases=rows)),encoding="utf8")

    def synthetic(self,action="normal"):
        return [sys.executable,"-B","-I","-c",fake.CHILD,action,fake.READ]

    def invoke(self,*args):
        buf=io.StringIO()
        with patch.object(cli.metadata,"entry_points",side_effect=AssertionError),redirect_stdout(buf),redirect_stderr(buf):
            code=cli.main(["native","reproduce",str(self.path),*args])
        return code,json.loads(buf.getvalue())

    def test_actual_bootstrap_default_status_no_registration(self):
        result=subprocess.run([sys.executable,"-B","-I",str(ROOT/"scripts/project_cli.py"),
                               "native","reproduce","--status"],cwd=self.root,check=True,
                              capture_output=True,text=True,timeout=10)
        self.assertEqual(json.loads(result.stdout)[0]["state"],"NOT_STARTED")
        self.assertFalse((self.root/".paper2simu-local").exists())

    def test_cli_both_and_repeat(self):
        self.write(self.plan,dict(case_id="P056",recipe="recipe.java"))
        cmds=[[sys.executable,"-B","-I","-c",FLUENT,str(ROOT),"solve",FLUENT],
              [sys.executable,"-B","-I","-c",COMSOL,str(ROOT),JAVA]]
        with patch.object(local,"command",side_effect=cmds) as launch:
            code, rows = self.invoke()
            self.assertEqual(code,0,rows)
            for row in rows:
                self.assertEqual(row["submissions"],1)
                self.assertEqual(row["deadline_ns"]-row["first_submit_ns"],14400*10**9)
                self.assertEqual(row["active_at_close"],0)
                self.assertEqual(row["scientific_status"],"NOT_RUN")
            self.assertEqual(rows[0]["readback"]["iteration_evidence"],"MEASURED_ZERO")
            self.assertIn("mph_sha256",rows[1]["readback"])
            self.assertNotEqual(rows[0]["folder"],rows[1]["folder"])
            self.assertEqual(self.invoke("--status")[1],[dict(r,reused=True,execution_performed=False) for r in rows])
            code, again=self.invoke()
            self.assertTrue(all(row["reused"] for row in again))
            self.assertEqual(launch.call_count,2)

    def test_preparation_costs_nothing(self):
        self.write(dict(self.plan,case="missing.cas.h5"))
        with patch.object(local,"command",return_value=self.synthetic()) as launch:
            code,rows=self.invoke()
            self.assertEqual(code,1)
            self.assertEqual(rows[0]["submissions"],0)
            self.assertNotIn("first_submit_ns",rows[0])
            self.write(self.plan)
            self.assertEqual(self.invoke()[0],0)
            launch.assert_called_once()

    def test_concurrent_same_case(self):
        gate,ready=threading.Event(),threading.Event()
        original=local.stage
        def stage(*args):
            ready.set()
            gate.wait(5)
            return original(*args)
        first=[]
        with patch.object(local,"stage",stage),patch.object(local,"command",return_value=self.synthetic()) as issued:
            t=threading.Thread(target=lambda:first.extend(local.run(self.path)))
            t.start()
            try:
                self.assertTrue(ready.wait(4))
                self.assertTrue(local.run(self.path)[0]["reused"])
            finally:
                gate.set()
                t.join(8)
            self.assertEqual(first[0]["state"],"CLOSED")
            issued.assert_called_once()

    def test_timeout_across_phases_no_retry(self):
        for action in ("iterate","save","reopen","exit"):
            with self.subTest(action=action):
                self.write(dict(self.plan,case_id=action))
                cmd=self.synthetic(action)
                if action=="iterate":
                    cmd[4]=cmd[4].replace("write('returned',","time.sleep(20)\nwrite('returned',")
                with patch.object(local,"command",return_value=cmd) as launch,patch.object(
                        local,"FOUR_HOURS_NS",700_000_000):
                    code,rows=self.invoke()
                    row=rows[0]
                    self.assertEqual(code,124,row)
                    self.assertEqual(row["active_at_close"],0)
                    self.assertEqual(row["exit_code"],124)
                    self.assertGreaterEqual(row["stop_requested_ns"],row["deadline_ns"])
                    self.assertEqual(self.invoke()[1][0]["deadline_ns"],row["deadline_ns"])
                    launch.assert_called_once()

    def test_handoff_231(self):
        self.path.write_text(json.dumps(dict(operation_id="op",current_round=dict(
            self.plan,version="23.1",operation_id="op"))))
        with patch.object(local,"command",return_value=self.synthetic()) as start:
            self.assertEqual(self.invoke()[0],0)
            self.assertEqual(self.invoke("--status")[1][0]["state"],"CLOSED")
            self.assertTrue(self.invoke()[1][0]["reused"])
            start.assert_called_once()
        with tempfile.TemporaryDirectory() as d:
            with patch.object(Path,"cwd",return_value=Path(d)),patch.object(local_workers.fr,"worker") as worker:
                (Path(d)/"plan.json").write_text('{"version":"23.1.0","solver":"fluent"}')
                local_workers.worker("solve")
                worker.assert_called_once_with("solve")

    def test_changed_inputs_never_replayed(self):
        with patch.object(local,"command",return_value=self.synthetic()) as launch:
            old=self.invoke()[1][0]
            for changes in ({"iterations":6},{"reports":["other"]},{"case_sha256":"0"*64},{}):
                self.write(dict(self.plan,**changes))
                if not changes:
                    (self.root/"new.cas.h5").write_bytes(b"other")
                code,rows=self.invoke()
                self.assertEqual(code,1)
                self.assertEqual(rows[0]["state"],"INPUT_CHANGED")
                self.assertEqual(rows[0]["deadline_ns"],old["deadline_ns"])
            launch.assert_called_once()

    def test_wrong_version_not_submitted(self):
        other=FLUENT.replace('return_value="24.2"','return_value="23.1"')
        cmd=[sys.executable,"-B","-I","-c",other,str(ROOT),"solve",other]
        with patch.object(local,"command",return_value=cmd):
            code,rows=self.invoke()
            self.assertEqual(code,1)
            self.assertEqual(rows[0]["submissions"],0)
            self.assertIn("unexpected Fluent version",Path(rows[0]["worker_logs"][0]).read_text())

    def test_comsol_timeout_in_save(self):
        self.write(dict(case_id="P056",recipe="recipe.java"))
        slow=JAVA.replace('pathlib.Path("model.mph")','import time; time.sleep(20); pathlib.Path("model.mph")')
        cmd=[sys.executable,"-B","-I","-c",COMSOL,str(ROOT),slow]
        with patch.object(local,"command",return_value=cmd),patch.object(local,"FOUR_HOURS_NS",700_000_000):
            code,rows=self.invoke()
            self.assertEqual(code,124,rows)
            self.assertIn("returned",rows[0])
            self.assertEqual(rows[0]["active_at_close"],0)
            self.assertEqual(rows[0]["exit_code"],124)

    def test_bad_readback_stays_submitted(self):
        with patch.object(local,"command",return_value=self.synthetic("invalid")) as launch:
            self.assertEqual(self.invoke()[0],1)
            self.assertEqual(self.invoke()[1][0]["submissions"],1)
            launch.assert_called_once()

    def test_identity_hints_do_not_require_site(self):
        with patch.dict(os.environ,PAPER2SIMU_EXECUTOR_ID="old-role",
                        PAPER2SIMU_EXECUTION_PROFILE="BASELINE_SINGLE_WRITER",
                        COMSOL_TOOL_ROLE="old",PAPER2SIMU_REQUIRE_CASE_CLOCK="1"), patch.object(local,"command",return_value=self.synthetic()):
            self.assertEqual(self.invoke()[0],0)

    def test_second_process_status_does_not_restart(self):
        with patch.object(local,"command",return_value=self.synthetic()):
            row=self.invoke()[1][0]
        result=subprocess.run([sys.executable,"-B","-I",str(ROOT/"scripts/project_cli.py"),
                               "native","reproduce"],cwd=self.root,capture_output=True,text=True,timeout=10)
        self.assertEqual(result.returncode,0,result.stderr)
        other=json.loads(result.stdout)[0]
        self.assertTrue(other["reused"])
        self.assertEqual(row["deadline_ns"],other["deadline_ns"])

    def test_reject_managed(self):
        with patch.object(local,"command",side_effect=AssertionError):
            with patch.dict(os.environ,PAPER2SIMU_REQUIRE_A04_GATE="1"):
                self.assertEqual(self.invoke()[0],2)
            for fields in (dict(mode="strict"),dict(first_submit_ns=5),dict(strict=True),dict(execution_profile="STRICT_MULTI_AGENT")):
                self.write(dict(self.plan,**fields))
                self.assertEqual(self.invoke()[0],2)

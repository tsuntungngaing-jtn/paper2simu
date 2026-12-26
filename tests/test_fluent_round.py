"""Real local Job and SQLite clock, synthetic solver only."""
import os
import socket
import sys
import time
import unittest
from unittest.mock import patch

from server import fluent_round as fr
from server import cli
import test_native_execution_bridge as support


CHILD = """
import time, os, json, sys, hashlib, subprocess
from pathlib import Path
def write(name, data):
    tmp = Path(name+'.tmp')
    tmp.write_text(json.dumps(data))
    tmp.replace(name+'.json')
write('ready',dict(pid=os.getpid()))
while not Path('release.json').exists(): time.sleep(.01)
write('returned',dict(at_ns=time.time_ns()))
if sys.argv[1]=='save': time.sleep(30)
pair={}
for name in ('result.cas.h5','result.dat.h5'):
    Path(name).write_bytes(b'fake')
    pair[name]=hashlib.sha256(b'fake').hexdigest()
write('saved',pair)
while not Path('settled.json').exists(): time.sleep(.01)
if not json.loads(Path('settled.json').read_bytes())['recorded']: sys.exit(0)
subprocess.run([sys.executable,'-I','-c',sys.argv[2],sys.argv[1]],check=True)
if sys.argv[1]=='exit': time.sleep(30)
"""
READ = """
import sys, os, time, json
from pathlib import Path
if sys.argv[1]=='reopen': time.sleep(30)
pid = -1 if sys.argv[1]=='invalid' else os.getpid()
after = 6 if sys.argv[1]=='advanced' else 5
Path('tmp.json').write_text(json.dumps(dict(pid=pid,raw=[1],additional_iterations=0,
                                            iterations_before=5,iterations_after=after)))
Path('tmp.json').replace('readback.json')
while not Path('observed.json').exists(): time.sleep(.01)
"""


@unittest.skipUnless(os.name=="nt","Windows Job")
class RoundTests(unittest.TestCase):
    def setUp(self):
        host = self.host = support.NativeBridgeTests()
        host.setUp()
        self.addCleanup(host.doCleanups)
        host.now = time.time_ns()
        host.clock.now_ns = time.time_ns
        host.bridge.now_ns = time.time_ns
        host.bridge.observe_phase = lambda *args: dict(host.event(*args),at_ns=time.time_ns())
        scope = host.scope()
        scope.update(route="fluent_pyfluent", expires_ns=host.now+20000*10**9)
        case = host.out/"new.cas.h5"
        case.write_bytes(b"new model")
        scope["model_sha256"] = fr._hash(case)
        cap = host.capability(scope)
        cap["launch"] = dict(host=socket.gethostname(),build="23.1.0.10208",api="PyFluent 0.37.0",
                             cores=1,ui="hidden_gui",precision="double",isolation="Windows Job Object",
                             start_watchdog=False)
        cap["launch_sha256"] = fr.content_digest(cap["launch"])
        cap["stop_receipt"].update(launch_sha256=cap["launch_sha256"],model_sha256="b"*64, coverage="SAME_HOST_BUILD_API_JOB")
        self.ctx = dict(bridge=host.bridge,scope=scope,native_run_id="run1",capability_receipt=cap,
                        current_round=dict(origin="NEW_FROM_PAPER",round=1,case=str(case),
                                           case_sha256=scope["model_sha256"],reports=["bulk"],
                                           operation_id=scope["operation_id"],iterations=5))

    def run_job(self, action):
        with patch.object(fr, "command", return_value=[sys.executable,"-I","-c",CHILD,action,READ]):
            return fr.execute_round(**self.ctx)

    def test_cli_and_restart(self):
        from types import SimpleNamespace
        entry = SimpleNamespace(name="mock",load=lambda:lambda op:self.ctx)
        with patch.object(cli.metadata,"entry_points",return_value=[entry]), patch.object(
                fr,"command",return_value=[sys.executable,"-I","-c",CHILD,"normal",READ]):
            self.assertEqual(cli.native(["run","mock","op1"]),0)
        self.ctx["bridge"] = self.host.new_bridge()
        result = self.run_job("must-not-launch")
        self.assertFalse(result["execution_performed"])
        binding = result["binding"]
        self.assertEqual(binding["state"],"CLOSED")
        self.assertEqual(binding["deadline_ns"]-binding["first_submit_ns"],14400*10**9)
        self.assertEqual(binding["proof"]["active_processes"],0)
        self.assertEqual(len(self.host.c.inspect()),1)
        self.ctx["scope"]["operation_id"] = "changed"
        with self.assertRaises(ValueError):
            self.run_job("never")

    def check_timeout(self, action):
        with patch.object(fr,"FOUR_HOURS_NS",500_000_000), self.assertRaises(RuntimeError):
            self.run_job(action)
        binding = self.run_job("never")["binding"]
        self.assertEqual(binding["state"],"RECONCILE")
        self.assertEqual(binding["active"],0)
        self.assertTrue(binding["solve_returned"])
        self.assertGreaterEqual(binding["stop_requested_ns"],binding["deadline_ns"])
        self.assertIn("end",self.host.clock.attempt("op1")[1])

    def test_save_timeout(self):
        self.check_timeout("save")

    def test_precise_windows_wall_clock(self):
        # Exercise the older Python branch even on newer Windows runners.
        with patch.object(sys, "version_info", (3, 12)):
            utc_ns = fr._wall_clock()
        before = time.time_ns()
        time.sleep(.03)
        sample = utc_ns()
        time.sleep(.03)
        self.assertLessEqual(before, sample)
        self.assertLessEqual(sample, time.time_ns())

    def test_read_timeout(self):
        self.check_timeout("reopen")

    def test_coarse_tick_cannot_stop_reopen_early(self):
        # Emulate the legacy Windows tick changing just after submission.
        publish = fr.publish
        offset = 0

        def write(path, value):
            nonlocal offset
            publish(path, value)
            if path.name == "release.json":
                offset = 15_625_000

        with patch.object(fr, "time", wraps=time) as clock, patch.object(fr, "publish", write):
            clock.monotonic_ns.side_effect = lambda: time.monotonic_ns() + offset
            self.check_timeout("reopen")

    def test_exit_timeout(self):
        self.check_timeout("exit")

    def test_old_input(self):
        self.ctx["current_round"]["origin"]="REPLAY"
        with self.assertRaises(ValueError):
            self.run_job("never")
        self.assertFalse(self.host.c.inspect())

    def test_wrong_launch(self):
        self.ctx["capability_receipt"]["stop_receipt"]["launch_sha256"]="d"*64
        with self.assertRaises(PermissionError):
            self.run_job("never")
        self.assertFalse(self.host.c.inspect())


    def test_different_machine_build_and_protocol(self):
        cap = self.ctx["capability_receipt"]
        original = cap["launch"]
        for change in (dict(host="other"),dict(build="24.2"),dict(api="Journal"),
                       dict(ui="no_gui"),dict(cores=8),dict(isolation="Batch")):
            cap["launch"] = dict(original,**change)
            cap["launch_sha256"] = fr.content_digest(cap["launch"])
            cap["stop_receipt"]["launch_sha256"] = cap["launch_sha256"]
            with self.assertRaises(PermissionError):
                self.run_job("never")
        self.assertFalse(self.host.c.inspect())

    def test_case_tampered(self):
        from pathlib import Path
        Path(self.ctx["current_round"]["case"]).write_bytes(b"modified")
        with self.assertRaises(ValueError):
            self.run_job("never")
        self.assertFalse(self.host.c.inspect())

    def test_end_failure_preserves_checkpoint_without_reopen(self):
        from pathlib import Path
        with patch.object(self.host.bridge, "native_solve_ended", side_effect=OSError("end ledger")):
            with self.assertRaisesRegex(OSError, "end ledger"):
                self.run_job("normal")
        row = self.run_job("never")["binding"]
        self.assertEqual(row["state"], "RECONCILE")
        self.assertTrue(row["solve_returned"] and row["save_receipt_present"])
        self.assertFalse(row["end_recorded"])
        self.assertFalse((Path(row["folder"])/"readback.json").exists())

    def test_invalid_reopen_worker(self):
        with self.assertRaisesRegex(ValueError,"unverified independent"):
            self.run_job("invalid")

    def test_advanced_reopen(self):
        with self.assertRaisesRegex(ValueError,"changed iterations"):
            self.run_job("advanced")

    def test_preparation_before_reserve(self):
        with patch("shutil.copyfile",side_effect=OSError("copy")), self.assertRaises(OSError):
            self.run_job("normal")
        self.assertFalse(self.host.clock.attempt("op1")[1])
        self.assertFalse(self.host.c.inspect())
        self.assertFalse(list(self.host.out.glob("round1-*")))
        result=self.run_job("normal")
        self.assertEqual(result["binding"]["reopen"]["iteration_evidence"],"MEASURED_ZERO")

    def test_creation_error_stays_reserved(self):
        with patch("server.windows_job.OwnedJob",side_effect=OSError), self.assertRaises(OSError):
            self.run_job("normal")
        self.assertEqual(self.host.c.inspect()[0]["state"],"reserved")
        self.assertEqual(self.run_job("never")["binding"]["phase"],"CREATE_JOB")

    def test_worker_order(self):
        from pathlib import Path
        from unittest.mock import MagicMock

        root = self.host.out
        case = root/"current.cas.h5"
        case.write_bytes(b"new model")
        fr.publish(root/"plan.json", self.ctx["current_round"])
        fr.publish(root/"release.json",dict(operation_id="op1",deadline_ns=time.time_ns()+10**10))
        first, fresh = MagicMock(), MagicMock()
        first.get_fluent_version.return_value = fresh.get_fluent_version.return_value = "23.1.0"
        fresh.rp_vars.return_value = 5
        fr.publish(root/"settled.json", {"recorded": True})
        fr.publish(root/"observed.json", {})
        def save(file_name):
            Path(file_name).write_bytes(b"case")
            (root/"result.dat.h5").write_bytes(b"data")
        first.settings.file.write_case_data.side_effect = save
        fresh.settings.solution.report_definitions.compute.return_value = [{"bulk":[298,0]}]
        with patch.object(Path, "cwd", return_value=root), patch.object(
                fr,"launch",side_effect=[first,fresh]), patch.object(
                fr.subprocess,"run") as start:
            fr.worker("solve")
            self.assertGreaterEqual(fr.read(root/"returned.json")["iterate_elapsed_ns"],0)
            first.exit.assert_called_once()
            start.assert_called_once()
            fr.worker("reopen")
        first.settings.solution.run_calculation.iterate.assert_called_once_with(iter_count=5)
        fresh.settings.solution.run_calculation.iterate.assert_not_called()
        fresh.settings.file.read_case_data.assert_called_once()
        self.assertEqual(fr.read(root/"readback.json")["additional_iterations"],0)

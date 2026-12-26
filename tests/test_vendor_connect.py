"""Entry tests only. No commercial sessions, models or submissions."""
from contextlib import redirect_stdout
from io import StringIO
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import MagicMock, patch
from server import cli, standalone, vendor_connect as vc


def setUpModule():
    # _assigned returns None off the enrolled host. Never pass it as a hostname.
    assignments = patch.multiple(vc, PC7="FIXTURE-A", PC8="FIXTURE-B", PC9="FIXTURE-C")
    assignments.start()
    unittest.addModuleCleanup(assignments.stop)


class Entries(unittest.TestCase):
    def test_isolated_project_dispatch(self):
        script = Path(__file__).resolve().parents[1]/"scripts/project_cli.py"
        with tempfile.TemporaryDirectory() as directory:
            for action in ["research","standalone","connect"]:
                data = subprocess.check_output([sys.executable,"-I","-B","-X","utf8",str(script),
                                                "native",action,"--help"],cwd=directory)
                self.assertIn(action.encode(),data)

    def test_discovery_does_not_load_site_or_vendor(self):
        for host, expected in [(vc.PC7,"pyfluent"),(vc.PC8,"journal"),(vc.PC9,"java")]:
            buf=StringIO()
            with patch("socket.gethostname",return_value=host), redirect_stdout(buf), patch.object(
                    standalone,"discover",side_effect=FileNotFoundError), patch.object(
                    cli.metadata,"entry_points",side_effect=AssertionError):
                self.assertEqual(cli.native(["connect"]),0)
            row=json.loads(buf.getvalue())
            self.assertEqual(row["route"],expected)
            self.assertEqual(row["connection"],"NOT_RUN")
            self.assertFalse(row["solve_requested"])

    def test_pc9_configured_path_before_scan(self):
        with tempfile.TemporaryDirectory() as d, patch("socket.gethostname",return_value=vc.PC9), \
                patch.dict(os.environ,COMSOL_ROOT=d), patch.object(standalone,"tools") as check:
            folder = Path(d).resolve()
            explicit = folder/"project"
            explicit.mkdir()
            self.assertEqual(standalone.discover(), folder)
            self.assertEqual(standalone.discover(explicit), explicit)
            check.assert_called_with(explicit)
            self.assertEqual(vc.describe(explicit)["root"],str(explicit))
            buf = StringIO()
            with redirect_stdout(buf):
                self.assertEqual(cli.native(["connect"]),0)
            self.assertEqual(json.loads(buf.getvalue())["root"],str(folder))
            with patch("server.windows_job.OwnedJob",side_effect=RuntimeError("mock before launch")):
                with self.assertRaisesRegex(RuntimeError,"mock before launch"):
                    cli.native(["connect","--open",str(folder/"test")])
            row = json.loads((folder/"test/request.json").read_bytes())
            self.assertEqual(row["root"],str(folder))
            self.assertEqual(row["selection"],"COMSOL_ROOT")

    @patch.dict(sys.modules, {} if os.name=="nt" else {"win32api":MagicMock(),"win32file":MagicMock()})
    def test_pc9_no_root_uses_original_fixed_drive_order(self):
        with tempfile.TemporaryDirectory() as d, patch("socket.gethostname",return_value=vc.PC9), \
                patch.dict(os.environ,COMSOL_ROOT=""), patch("win32api.GetLogicalDriveStrings") as drives, \
                patch("win32file.GetDriveType",side_effect=lambda p: 2 if p.endswith("usb") else 3), \
                patch("win32api.GetFileVersionInfo") as version:
            folder = Path(d).resolve()
            drives.return_value = "\0".join(str(folder/n) for n in ("one","two","usb")) + "\0"
            def install(drive, name, complete=True):
                target = folder/drive/"Program Files"/"COMSOL"/name/"Multiphysics"
                java = target/"java/win64/jre/bin"
                java.mkdir(parents=True)
                (target/"plugins").mkdir()
                (java/"java.exe").touch()
                if complete:
                    (java/"javac.exe").touch()
                return target
            install("one","COMSOL61")
            chosen = install("two","COMSOL63")
            install("two","COMSOL99",False)
            install("usb","COMSOL80")
            def info(path, _):
                major = 3 if "COMSOL63" in path else 1 if "COMSOL61" in path else 9
                return {"FileVersionMS":6*65536+major, "FileVersionLS":290}
            version.side_effect=info
            self.assertEqual(standalone.discover(),chosen)
            buf=StringIO()
            with redirect_stdout(buf):
                self.assertEqual(cli.native(["connect"]),0)
            row=json.loads(buf.getvalue())
            self.assertEqual(row["root"],str(chosen))
            self.assertEqual(row["selection"],"AUTO_DISCOVERED")
            self.assertEqual(row["connection"],"NOT_RUN")
            with patch("server.windows_job.OwnedJob",side_effect=RuntimeError("mock before launch")):
                with self.assertRaisesRegex(RuntimeError,"mock before launch"):
                    cli.native(["connect","--open",str(folder/"test")])
            self.assertEqual(json.loads((folder/"test/request.json").read_bytes())["root"],str(chosen))

    @patch.dict(sys.modules, {} if os.name=="nt" else {"win32api":MagicMock(),"win32file":MagicMock()})
    def test_pc9_no_candidate(self):
        with patch("socket.gethostname",return_value=vc.PC9), patch.dict(os.environ,COMSOL_ROOT=""), \
                patch("win32api.GetLogicalDriveStrings",return_value="\0"):
            self.assertEqual(vc.describe()["selection"],"NOT_FOUND")
            with tempfile.TemporaryDirectory() as d:
                self.assertEqual(cli.native(["connect","--open",str(Path(d)/"missing")]),2)
                self.assertFalse((Path(d)/"missing").exists())

    def test_configured_invalid_path_does_not_fall_back(self):
        with tempfile.TemporaryDirectory() as d, patch.dict(os.environ,COMSOL_ROOT=d):
            with self.assertRaises(FileNotFoundError):
                standalone.discover(Path(d)/"missing")

    def test_pc8_only_exit_journal(self):
        with patch("socket.gethostname",return_value=vc.PC8):
            self.assertEqual(vc.describe()["command"],[vc.V231,"3ddp","-g","-t1","-wait","-i","connect.jou"])
        log="Welcome to ANSYS Fluent 2023 R1\nBuild Id: 10208\nReading journal file connect.jou...\n/exit yes"
        self.assertEqual(vc.batch_version(log),"23.1.0 build 10208")
        for invalid in [log.replace("10208","10192"),log.replace("/exit yes",""),log.replace("connect","old")]:
            with self.assertRaises(ValueError):
                vc.batch_version(invalid)

    def test_pc8_generated_journal_no_model(self):
        def batch(cmd, **kwargs):
            self.assertEqual(Path("connect.jou").read_bytes(),b"/exit yes\r\n")
            kwargs["stdout"].write("Fluent 2023 R1\nBuild Id: 10208\nReading journal file connect.jou...\n/exit yes\n")
        with tempfile.TemporaryDirectory() as d, patch("socket.gethostname",return_value=vc.PC8):
            old = os.getcwd()
            try:
                os.chdir(d)
                Path("request.json").write_text("{}")
                with patch.object(vc.subprocess,"run",side_effect=batch):
                    vc.worker()
                self.assertIn("10208",Path("readback.json").read_text())
            finally:
                os.chdir(old)

    def test_pc7_single_core_and_exit(self):
        pf=MagicMock()
        pf.__version__="0.43.0"
        session=pf.launch_fluent.return_value
        session.get_fluent_version.return_value="Ansys Fluent 2024 R2"
        modules={"ansys":MagicMock(),"ansys.fluent":MagicMock(),"ansys.fluent.core":pf}
        modules["ansys"].fluent=modules["ansys.fluent"]
        modules["ansys.fluent"].core=pf
        with tempfile.TemporaryDirectory() as d, patch("socket.gethostname",return_value=vc.PC7), patch.dict(sys.modules,modules):
            old=os.getcwd()
            try:
                os.chdir(d)
                Path("request.json").write_text("{}")
                vc.worker()
                kwargs=pf.launch_fluent.call_args.kwargs
                self.assertEqual((kwargs["product_version"],kwargs["processor_count"],kwargs["ui_mode"]),("24.2",1,"no_gui"))
                self.assertIs(kwargs["start_watchdog"],False)
                session.exit.assert_called_once()
            finally:
                os.chdir(old)

    def test_direct_java_readback_only(self):
        def start(cmd, **kwargs):
            self.assertEqual(cmd[-2:],["NativeComsol","connect"])
            self.assertEqual(kwargs["env"]["COMSOL_NUM_THREADS"],"1")
            kwargs["stdout"].write("P2S_BUILD synthetic-version\n")
        with tempfile.TemporaryDirectory() as d, patch("socket.gethostname",return_value=vc.PC9):
            old=os.getcwd()
            try:
                os.chdir(d)
                Path("request.json").write_text(json.dumps({"root":d}))
                with patch("scripts.check_comsol_java.compile_worker",return_value=["synthetic"]), patch.object(
                        vc.subprocess,"run",side_effect=start):
                    vc.worker()
                self.assertIn("synthetic-version",Path("readback.json").read_text())
            finally:
                os.chdir(old)

    def test_default_channel_version_only(self):
        from server import channel
        for host,version in [(vc.PC7,"24.2"),(vc.PC8,"23.1.0")]:
            with tempfile.TemporaryDirectory() as d, patch("socket.gethostname",return_value=host):
                output=Path(d)/"new"
                spec=Path(__file__).resolve().parents[1]/"examples/channel.json"
                with patch("server.windows_job.OwnedJob",side_effect=RuntimeError("stop before job")):
                    with self.assertRaisesRegex(RuntimeError,"stop before job"):
                        channel.main(["fluent",str(spec),str(output)])
                self.assertEqual(json.loads((output/"input.json").read_bytes())["version"],version)


class ShortEcho(unittest.TestCase):
    header = "Fluent 2023 R1\nBuild Id: 10208\n"
    body = "Reading journal file connect.jou...\n> /exit\nAuto-Transcript Stop Time: 17:10\nAutomatic transcript closed."

    def test_closed_short_echo(self):
        self.assertEqual(vc.batch_version(self.header, self.body), "23.1.0 build 10208")
        for old, new in [("10208","10192"),("2023 R1","2024 R2"),("connect.jou","other.jou"),
                         ("> /exit","> /exit no"),("Auto-Transcript Stop Time",""),
                         ("Automatic transcript closed.",""),("> /exit","/exit")]:
            with self.subTest(old=old), self.assertRaises(ValueError):
                vc.batch_version((self.header+self.body).replace(old,new))
        with self.assertRaises(ValueError):
            vc.batch_version(self.header, *self.body.split("Auto-Transcript"))
        with self.assertRaises(ValueError):
            vc.batch_version(self.header, self.body.replace("> /exit\n", "") + "\n> /exit")

    def test_failed_or_active_owned_job(self):
        from types import SimpleNamespace
        for code, active in [(1,0),(0,1)]:
            with tempfile.TemporaryDirectory() as d, patch("socket.gethostname",return_value=vc.PC8), \
                    patch("server.windows_job.OwnedJob") as ctor, redirect_stdout(StringIO()):
                root=Path(d)/"new"
                job=ctor.return_value
                job.pid, job.created_at = 100, 1
                job.resume.side_effect=lambda: (root/"readback.json").write_text("{}")
                job.active.side_effect=[0,0,active]
                job.exit_code.return_value=code
                self.assertNotEqual(vc.main(SimpleNamespace(root=None,open=root)),0)
                self.assertEqual(json.loads((root/"connection.json").read_bytes())["connection"],"FAILED")
                job.close.assert_called_once()

    def test_v231_native_split_streams(self):
        # Sanitized excerpt only. Do not feed the input journal as solver output.
        transcript = '              Welcome to ANSYS Fluent 2023 R1\nBuild Time: Nov 28 2022 09:52:02 EST  Build Id: 10208  \nReading journal file connect.jou...\n> /exit Auto-Transcript Stop Time:  17:13:33, 15 Dec 2026 [local timezone omitted]\nTotal Transcript Time: 0 Minute 6 Second.\n'
        vendor = 'Automatic transcript closed.\n'
        self.assertEqual(vc.batch_version(vendor, transcript), "23.1.0 build 10208")
        for parts in [("", transcript), (vendor, transcript, "other"),
                      (vendor, transcript.replace("10208","10192")),
                      (vendor, transcript.replace("2023 R1","2024 R2")),
                      (vendor, transcript.replace("connect.jou","unrelated.jou")),
                      (vendor, transcript.replace("Auto-Transcript Stop Time","missing")),
                      (vendor, transcript.replace("/exit","/exit no"))]:
            with self.subTest(parts=parts), self.assertRaises(ValueError):
                vc.batch_version(*parts)

    def test_both_echo_forms_exact_and_consistent(self):
        for body in (self.body, "Reading journal file connect.jou...\n/exit yes"):
            for prompt in ("", "> \n"):
                log = self.header + prompt + body
                self.assertEqual(vc.batch_version(log), "23.1.0 build 10208")
                for other in ("Build Id: 10192", "Fluent 2024 R2"):
                    with self.assertRaises(ValueError):
                        vc.batch_version(log, other)
                for wrong in ("connect.jou.bak", "xconnect.jou", "connect.journal"):
                    with self.assertRaises(ValueError):
                        vc.batch_version(log.replace("connect.jou", wrong))
        for bad in ("text > /exit", "> /exit yesplease", "> /exit no"):
            with self.assertRaises(ValueError):
                vc.batch_version(self.header+self.body.replace("> /exit",bad))

    def test_header_and_journal_cannot_be_borrowed(self):
        with self.assertRaises(ValueError):
            vc.batch_version("Fluent 2023 R1", "Build Id: 10208\n"+self.body)
        with self.assertRaises(ValueError):
            vc.batch_version(self.header+"Reading journal file connect.jou...", "/exit yes")

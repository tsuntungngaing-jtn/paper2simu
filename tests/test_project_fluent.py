"""CLI-only and resource-side tests. Never launch a vendor process."""
from contextlib import redirect_stdout, redirect_stderr
import io
import json
import os
from pathlib import Path
import socket
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

from server import cli, fluent_round as fr
from server.review_authority import ReviewAuthority
import test_fluent_round as fixtures


class Discovery(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        case = self.root / "new.cas.h5"
        case.write_bytes(b"synthetic")
        self.path = self.root / "handoff.json"
        self.data = dict(operation_id="one", case_bytes_reported=case.stat().st_size,
                         launch_candidate=dict(host=socket.gethostname()),
                         current_round=dict(operation_id="one", round=1, origin="NEW_FROM_PAPER",
                            case=str(case), case_sha256=fr._hash(case),profile="isothermal_duct_v231",
                            reports=["round-pin","round-pout"], iterations=1500,
                            duct=dict(Dh_m=.001,Re=100,rho=1,mu=.00001,U_m_s=1,xi_out=10)))

    def call(self, *args):
        self.path.write_text(json.dumps(self.data), encoding="utf8")
        return subprocess.run([sys.executable, "-S", "-B", "-m", "server.cli", "native", *args],
            env=dict(os.environ, PYTHONPATH=str(self.root)), cwd=Path(__file__).resolve().parents[1],
            text=True, capture_output=True, timeout=15)

    def test_no_registration(self):
        p = self.call("hosts")
        self.assertEqual(json.loads(p.stdout),["project-fluent"])
        self.assertIn("No installed",p.stderr)
        self.assertEqual(json.loads(self.call("hosts","--details").stdout)["installed_hosts"],[])

    def test_existing_plugin_and_prepare_without_import(self):
        dist = self.root/"local_test-1.dist-info"
        dist.mkdir()
        (dist/"METADATA").write_text("Name: local-test\nVersion: 1\n")
        (dist/"entry_points.txt").write_text("[paper2simu.native_hosts]\nfixture=for_test:factory\n")
        (self.root/"for_test.py").write_text("raise AssertionError('must not load')\n")
        self.assertEqual(json.loads(self.call("hosts").stdout),["fixture","project-fluent"])
        p = self.call("prepare","project-fluent","one","--handoff",str(self.path))
        self.assertEqual(p.returncode,0,p.stderr)
        self.assertEqual(json.loads(p.stdout)["stage"],"PREPARED_INPUT_ONLY")
        self.assertFalse(json.loads(p.stdout)["native_execution_authorized"])
        self.assertFalse(list(self.root.glob("*.sqlite*")))

    def test_changed_case_and_wrong_profile(self):
        args = ("prepare","project-fluent","one","--handoff",str(self.path))
        Path(self.data["current_round"]["case"]).write_bytes(b"different")
        self.assertIn("current build mismatch",self.call(*args).stderr)
        self.data["current_round"]["profile"]="fixture"
        self.assertIn("CURRENT_ROUND_MISMATCH",self.call(*args).stderr)

    def test_no_grant_or_wrong_loader(self):
        p = self.call("run","project-fluent","one")
        self.assertEqual(p.returncode,2)
        self.assertIn("GRANT_UNAVAILABLE",p.stderr)
        self.assertNotEqual(self.call("run","missing","one").returncode,0)

    def test_wrong_computer_and_operation(self):
        args = ("--handoff",str(self.path))
        self.assertIn("OPERATION_MISMATCH", self.call("prepare","project-fluent","other",*args).stderr)
        self.data["launch_candidate"]["host"]="wrong"
        self.assertIn("WRONG_COMPUTER", self.call("prepare","project-fluent","one",*args).stderr)


@unittest.skipUnless(os.name=="nt","real Windows Job with simulated child")
class Binding(unittest.TestCase):
    def setUp(self):
        self.fixture = fixtures.RoundTests()
        self.fixture.setUp()
        self.addCleanup(self.fixture.doCleanups)
        self.ctx = self.fixture.ctx
        self.host = self.fixture.host
        self.ctx["current_round"].update(profile="isothermal_duct_v231",
            reports=["round-pin","round-pout"],
            duct=dict(Dh_m=.001,Re=100,rho=1,mu=.00001,U_m_s=1,xi_out=10))

    def test_missing_profile_cannot_fall_back(self):
        del self.ctx["current_round"]["profile"]
        with patch.object(fr,"command",side_effect=AssertionError):
            self.assertIn("CURRENT_ROUND_MISMATCH",self.call(self.ctx)[1])
        self.assertEqual(self.host.c.inspect(),[])

    def call(self, ctx):
        log = io.StringIO()
        with redirect_stdout(log), redirect_stderr(log), patch.object(cli.metadata,"entry_points",return_value=[]):
            code = cli.native(["run","project-fluent","op1"],resource=lambda op:ctx)
        return code, log.getvalue()

    def test_no_grant_and_baseline_denied(self):
        b = self.ctx["bridge"]
        b.observe_baseline=lambda *args: {}
        self.assertIn("STRICT_A04_REQUIRED", self.call(self.ctx)[1])
        b.observe_baseline=None
        authority = ReviewAuthority("a"*64,"a"*64,lambda kind,payload:kind!="native_a04_write_grant")
        b.authority=b.clock.authority=authority
        self.assertIn("native_a04_write_grant",self.call(self.ctx)[1])
        self.assertEqual(self.host.c.inspect(),[])

    def test_resource_entry_rejects_mismatched_operation(self):
        from types import SimpleNamespace
        provider = SimpleNamespace(name="approved-test", load=lambda:lambda op:self.ctx)
        log = io.StringIO()
        with redirect_stderr(log), patch.object(cli.metadata,"entry_points",return_value=[provider]):
            code = cli.native(["run","project-fluent","other","--resource-host","approved-test"])
        self.assertEqual(code,2)
        self.assertIn("OPERATION_MISMATCH",log.getvalue())
        self.assertEqual(self.host.c.inspect(),[])

    def test_wrong_host(self):
        self.ctx["capability_receipt"]["launch"]["host"]="elsewhere"
        self.assertIn("WRONG_COMPUTER",self.call(self.ctx)[1])
        self.assertEqual(self.host.c.inspect(),[])

    def test_existing_resource_direct_no_plugin_then_duplicate(self):
        b = self.ctx.pop("bridge")
        self.ctx.update({key:getattr(b,key) for key in
                         ("clock","authority","runtime","observe_peer","observe_phase")})
        with patch.object(fr,"command",return_value=[sys.executable,"-I","-c",fixtures.CHILD,"normal",fixtures.READ]) as calls:
            code, result = self.call(self.ctx)
            self.assertEqual(code,0,result)
            binding=json.loads(result)["binding"]
            self.assertEqual(binding["deadline_ns"]-binding["first_submit_ns"],14400*10**9)
            self.assertEqual(binding["proof"]["active_processes"],0)
            code, result = self.call(self.ctx)
            self.assertNotEqual(code,0)
            self.assertIn("RECONCILE_ONLY",result)
            self.assertEqual(calls.call_count,1)
            self.assertEqual(len(self.host.c.inspect()),1)

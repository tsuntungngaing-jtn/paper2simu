"""MOCK: an actual child process speaks the lifecycle protocol; no COMSOL or license."""
import contextlib
import io
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch
from types import SimpleNamespace

from server import cli
from server.comsol_java import execute_java, read_results, ROUTE
from server.native_first import plan_route
from server.review_authority import ReviewAuthority
from scripts.check_comsol_java import fingerprint, sources
from tests import test_native_execution_bridge as fixtures

CHILD = r"""
import pathlib,sys
mode=sys.argv[1]
key=input()
assert input()=="PREPARE "+key
print("P2S HELD "+(key if mode!="stale" else "wrong"),flush=True)
assert input()=="SOLVE "+key
if mode=="failure": sys.exit(9)
print("P2S RETURNED "+key,flush=True)
assert input()=="SAVE "+key
pathlib.Path("model.mph").write_bytes(b"MOCK only")
import hashlib
pathlib.Path("original.sha256.bin").write_bytes(hashlib.sha256(b"MOCK only").digest())
pathlib.Path("edited.mph").write_bytes(b"MOCK edited")
pathlib.Path("edit-copy.txt").write_text("edited.mph")
pathlib.Path("results.csv").write_text("quantity,computed,reopened\nmean_temperature_K,300,300\n")
print("P2S REOPENED "+key,flush=True)
"""


class Lifecycle(unittest.TestCase):
    def setUp(self):
        fixture = fixtures.NativeBridgeTests()
        fixture.setUp()
        self.addCleanup(fixture.doCleanups)
        self.host = fixture
        self.scope = dict(fixture.scope("comsol"),route=ROUTE,model_sha256=fingerprint(sources()))
        self.cap = dict(fixture.capability(self.scope),lifecycle_sha256=fingerprint(sources()),
                        host_binding_sha256="b"*64)
        self.children = []
        self.mode = "ok"
        def bind(process, row, run):
            self.children.append(process)
            self.assertEqual(row["operation_id"],self.scope["operation_id"])
            return True
        def stop(job, run):
            fixture.stopped.append((job,run))
            for p in self.children:
                if p.poll() is None:
                    p.terminate()
                p.wait(timeout=5)
        fixture.bridge.owned_stop = stop
        self.args = dict(bridge=fixture.bridge,scope=self.scope,native_run_id="run",
                         capability_receipt=self.cap,root=fixture.root,cores=1,bind_owned=bind)

    def launch(self):
        def compile_mock(root,folder,files):
            return [sys.executable,"-S","-u","-c",CHILD,self.mode]
        with patch("server.comsol_java.tools"), patch("server.comsol_java.compile_worker",compile_mock):
            return execute_java(**self.args)

    def test_pipeline(self):
        result = self.launch()
        self.assertFalse(result["resource_retained"])
        data = result["native_outputs"]
        self.assertEqual(data["desktop_edit"],"NOT_RUN")
        self.assertEqual(data["quantities"]["mean_temperature_K"]["reopened"],300)
        self.assertEqual(data["scientific_status"],"NOT_RUN")
        self.assertTrue((Path(data["folder"])/"receipt.json").exists())
        self.assertEqual(self.children[0].returncode,0)
        with self.assertRaises(ValueError):
            self.launch()
        self.assertEqual(len(self.children),1)

    def test_failed_worker(self):
        self.mode = "failure"
        with self.assertRaisesRegex(RuntimeError, "before RETURNED"):
            self.launch()
        self.assertEqual(len(self.host.stopped),1)
        self.assertFalse(self.host.c.inspect()[0]["released"])

    def test_wrong_worker_response(self):
        self.mode = "stale"
        with self.assertRaisesRegex(RuntimeError,"unexpected worker"):
            self.launch()
        self.assertTrue(self.host.stopped)

    def test_denied_entitlement(self):
        self.host.bridge.authority=ReviewAuthority("a"*64,"a"*64,
                                        lambda kind,p: kind!="comsol_java_lifecycle")
        with self.assertRaisesRegex(ValueError,"comsol_java_lifecycle"):
            self.launch()
        self.assertFalse(self.host.c.inspect())
        self.assertFalse(self.children)

    def test_stale_source(self):
        self.cap["lifecycle_sha256"]="a"*64
        with self.assertRaises(PermissionError):
            self.launch()
        self.assertFalse(self.host.c.inspect())

    def test_reject_bad_result(self):
        root=self.host.root
        (root/"model.mph").write_bytes(b"MOCK")
        for content in ["a,1,2","a,nan,nan","a,1,1\na,1,1",""]:
            (root/"results.csv").write_text("quantity,computed,reopened\n"+content)
            with self.assertRaises(ValueError):
                read_results(root)

    def test_original_integrity_across_edit(self):
        import hashlib
        root = self.host.root
        original = root / "model.mph"
        original.write_bytes(b"MOCK original")
        (root / "results.csv").write_text("quantity,computed,reopened\na,1,1\n")
        (root / "edit-copy.txt").write_text("edited.mph")
        (root / "edited.mph").write_bytes(b"MOCK distinct")
        snapshot = root / "original.sha256.bin"
        with self.assertRaisesRegex(ValueError, "original digest"):
            read_results(root)
        snapshot.write_bytes(hashlib.sha256(original.read_bytes()).digest())
        self.assertEqual(read_results(root)["pre_edit_mph_sha256"], snapshot.read_bytes().hex())
        original.write_bytes(b"MOCK overwritten")
        with self.assertRaisesRegex(ValueError, "original MPH changed"):
            read_results(root)

    def test_existing_node_evidence_required(self):
        root=self.host.root
        (root/"model.mph").write_bytes(b"MOCK")
        (root/"results.csv").write_text("quantity,computed,reopened\na,1,1\n")
        (root/"edit-copy.txt").write_text("model.mph")
        with self.assertRaises(ValueError):
            read_results(root)
        (root/"copy.mph").write_bytes(b"MOCK")
        (root/"edit-copy.txt").write_text("copy.mph")
        with self.assertRaises(ValueError):
            read_results(root)

    def test_cli_without_site_packages(self):
        root=Path(__file__).resolve().parents[1]
        subprocess.run([sys.executable,"-S","-c",
            "import server.cli,server.comsol_java,server.runtime,sys; "
            "assert not {'mcp','mph','jpype','uvicorn'} & set(sys.modules)"],
            cwd=root,check=True)

    def test_cli_exact_host(self):
        host=SimpleNamespace(name="local",load=lambda:lambda op:self.args)
        with patch("server.cli.metadata.entry_points",return_value=[host]), \
                patch("server.comsol_java.execute_java",return_value={}) as run, \
                contextlib.redirect_stdout(io.StringIO()),contextlib.redirect_stderr(io.StringIO()):
            self.assertEqual(cli.main(["native","run","local",self.scope["operation_id"]]),0)
            run.assert_called_once_with(**self.args)
            for name,op in [("missing","op1"),("local","other")]:
                with self.assertRaises(SystemExit):
                    cli.main(["native","run",name,op])
            self.assertEqual(run.call_count,1)

    def test_route(self):
        from tests.test_native_first import request, cap
        q=request("comsol")
        q["routes"]={ROUTE:dict(cap("solve"),**self.cap),"comsol_mcp":cap("solve")}
        self.assertEqual(plan_route(q)["route"],ROUTE)
        del q["routes"][ROUTE]["lifecycle_sha256"]
        self.assertEqual(plan_route(q)["route"],"comsol_mcp")
        q["independent_veto"]=True
        self.assertEqual(plan_route(q)["status"],"BLOCKED")

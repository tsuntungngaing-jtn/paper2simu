import os
import json
import sys
import time
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from server import java_local as local
from server.coordination import initialize,Coordinator
from scripts.check_comsol_java import sources,fingerprint
from tests.test_comsol_java_lifecycle import CHILD


class MockJob:
    def __init__(self,child):
        self.pid=child.pid
        self.created_at=time.time_ns()
        self.child=child
        self.handle=self

    def Close(self):
        if self.active():
            self.terminate()

    def active(self):
        return int(self.child.poll() is None)

    def terminate(self):
        self.child.terminate()
        self.child.wait(timeout=10)

    def exit_code(self):
        return self.child.poll()


class TestLocal(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root=Path(tmp.name).resolve()
        output=self.root/"output"
        audit=self.root/"audit"
        output.mkdir()
        audit.mkdir()
        db=self.root/"ledger"
        initialize(db,"resource",[output])
        self.c=Coordinator(db,"resource")
        self.machine=dict(source_sha256=fingerprint(sources()),root=str(self.root),host="mock")
        self.policy=dict(schema="independent-java-test/1",identity=self.machine,operation_id="independent1",
            resource_id="resource",case_id="case1",coordination_db=str(db),output_root=str(output),
            audit_dir=str(audit),cores=1,expires_ns=time.time_ns()+120*10**9,budget_seconds=60,
            profile="BASELINE_SINGLE_WRITER",mode="SUPERVISED",review="ADVISORY",history=[],
            independent_veto=False,human_hold=False,strict_required=False,owner_sid="sid")
        self.file=self.root/"policy.json"
        bare=local.content_digest(self.policy)
        for key,state in [("license_evidence","COMMERCIAL_ENTITLEMENT_VERIFIED"),
                          ("allocation_evidence","DEDICATED_NEW_TEST_ONLY"),
                          ("capability_evidence","OWNED_JAVA_PHASE_STOP_VERIFIED")]:
            record=self.root/(key+".txt")
            record.write_text("MOCK ONLY")
            payload=dict(decision=state,expires_ns=self.policy["expires_ns"],binding_sha256=bare,
                         records=[dict(path=str(record),sha256=local.file_hash(record))])
            receipt=self.root/(key+".json")
            receipt.write_text(json.dumps(payload))
            self.policy[key]=dict(path=str(receipt),sha256=local.file_hash(receipt))
        for name,value in {
            "server.java_local.windows_admin":lambda:dict(sid="sid",pid=10,birth_ns=1),
            "server.java_local.identity":lambda root:self.machine,
            "server.java_local.protected":lambda p,sid:Path(p),
            "server.pc10_native_policy.protected":lambda p,sid:Path(p),
            "server.java_local.Job":MockJob,
            "server.java_local.observe_local":lambda:dict(processes=[dict(Name="idle")]),
            "server.comsol_java.tools":lambda root:None,
            "server.comsol_java.compile_worker":lambda *a:[sys.executable,"-u","-S","-c",CHILD,"ok"]
        }.items():
            p=patch(name,value)
            p.start()
            self.addCleanup(p.stop)
        clean=patch.dict(os.environ,{k:v for k,v in os.environ.items()
            if not k.startswith(("COMSOL_","PAPER2SIMU_"))},clear=True)
        clean.start()
        self.addCleanup(clean.stop)

    def launch(self):
        self.file.write_text(json.dumps(self.policy))
        return local.run(self.file)

    def test_one_shot(self):
        r=self.launch()
        self.assertFalse(r["resource_retained"])
        self.assertTrue(self.c.inspect()[0]["released"])
        with self.assertRaises(PermissionError):
            self.launch()

    def test_unknown_license(self):
        (self.root/"license_evidence.txt").write_text("changed")
        with self.assertRaises(PermissionError):
            self.launch()
        self.assertEqual(self.c.inspect(),[])

    def test_active_comsol(self):
        with patch("server.java_local.observe_local",return_value={"processes":[{"Name":"comsolbatch.exe"}]}):
            with self.assertRaisesRegex(PermissionError,"occupied"):
                self.launch()
        self.assertEqual(self.c.inspect(),[])

    def test_strict(self):
        with patch.dict(os.environ,{"PAPER2SIMU_REQUIRE_A04_GATE":"1"}):
            with self.assertRaises(PermissionError):
                self.launch()
        self.assertEqual(self.c.inspect(),[])

@unittest.skipUnless(os.name=="nt","Windows Job Object only")
class TestWindowsJob(unittest.TestCase):
    def test_only_new_child_is_bound(self):
        import importlib.util
        import subprocess
        if not importlib.util.find_spec("win32job"):
            self.skipTest("isolated Windows extra unavailable")
        with subprocess.Popen([sys.executable,"-S","-c","import sys; sys.stdin.read()"],
                              stdin=subprocess.PIPE,creationflags=subprocess.CREATE_NO_WINDOW) as child:
            try:
                job=local.Job(child)
                try:
                    self.assertEqual(job.active(),1)
                    job.terminate()
                    child.wait(timeout=10)
                    for _ in range(50):
                        if not job.active():
                            break
                        time.sleep(.05)
                    self.assertEqual(job.active(),0)
                finally:
                    job.handle.Close()
            finally:
                if child.poll() is None:
                    child.terminate()
                    child.wait(timeout=10)

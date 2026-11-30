import hashlib
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from server.native_replay_intake import verify_bundle, fluent_replay_binding, comsol_replay_binding

class IntakeTests(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root=Path(tmp.name).resolve()

    def fixture(self,name,role):
        p=self.root/name
        p.write_bytes(b"fixture:"+name.encode())
        return {"path":name,"role":role,"sha256":hashlib.sha256(p.read_bytes()).hexdigest()}

    def test_fluent_recipe_dependencies_and_drift(self):
        journal=self.fixture("run.jou","journal")
        mesh=self.fixture("tube.msh","mesh")
        exe=self.fixture("fluent.exe","dependency")
        req=dict(files=[journal,mesh],run_dir=self.root,executable=self.root/"fluent.exe",
                 executable_sha256=exe["sha256"],solver_build="fixture",journal=self.root/"run.jou",
                 journal_sha256=journal["sha256"],mode="3ddp",cores=4)
        with patch("subprocess.Popen",side_effect=AssertionError("launch attempted")):
            out=fluent_replay_binding(**req)
        self.assertFalse(out["native_execution_authorized"])
        self.assertEqual(len(out["dependency_bundle"]["files"]),2)
        (self.root/"tube.msh").write_bytes(b"changed")
        with self.assertRaisesRegex(ValueError,"SHA-256 mismatch"):
            fluent_replay_binding(**req)

    def test_mixed_and_ambiguous_manifest(self):
        journal=self.fixture("run.jou","journal")
        mph=self.fixture("input.mph","mph")
        data=self.fixture("x.dat.h5","data")
        for files in ([journal,mph],[journal,journal],[journal,data],
                      [dict(journal,path="../run.jou")]):
            with self.subTest(files=files),self.assertRaises(ValueError):
                verify_bundle(solver="fluent",run_dir=self.root,files=files)

    def test_comsol_reuses_existing_command_builder(self):
        mph=self.fixture("input.mph","mph")
        exe=self.fixture("comsolbatch.exe","dependency")
        req=dict(run_dir=self.root,files=[mph],study_tag="std1",cores=2,
                 executable_sha256=exe["sha256"],solver_build="fixture")
        with patch("server.isolated_batch.batch_executable",return_value=self.root/"comsolbatch.exe"):
            out=comsol_replay_binding(**req)
            self.assertIn("-study",out["argv"])
            self.assertEqual(out["provider"],"comsol_batch")
            self.assertFalse(out["execution_performed"])
            (self.root/"result.mph").write_bytes(b"existing")
            with self.assertRaisesRegex(ValueError,"fresh output"):
                comsol_replay_binding(**req)

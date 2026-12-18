import unittest
from unittest.mock import patch
import json,sqlite3,tempfile
from pathlib import Path
import test_version_comparison as fx
from server import version_comparison as vc,case_flow,local_cases as local,science_workflow as wf


class Ownership(unittest.TestCase):
    def test_first_directory_window(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp).resolve()
            (root/".paper2simu-local").mkdir()
            home=root/vc.HOME
            plan=dict(paper="a",case_id="b")
            with vc.revision_owner(root,plan,True):
                home.mkdir(exist_ok=True)
                with self.assertRaises(sqlite3.OperationalError):
                    with vc._mutex(home,plan):
                        pass

    def test_old_revision(self):
        t=fx.Compare()
        t.setUp()
        self.addCleanup(t.doCleanups)
        t.start()
        base=local.run(t.plan,True)[0]
        fx.fx.synthetic_stop(t.folder,base,wf.read(t.r.proof))
        old=t.folder/"old.java"
        old.write_bytes(b"test double only")
        stamp=local.fr._hash(old)
        self.assertEqual(stamp,t.original["input_sha256"])
        task=t.folder/"reuse.json"
        (t.folder/"reuse-plan.json").write_text(json.dumps(
            dict(wf.read(t.plan),recipe=old.name,case_sha256=stamp)))
        task.write_text(json.dumps(dict(wf.read(t.task),plan="reuse-plan.json",
            revision=dict(authorized=True,reason="negative synthetic only",parent_sha256=base["input_sha256"],
                          input_sha256=stamp,stop_receipt="proof.json"))))
        with patch.object(local,"command",return_value=t.r.cmd) as launch:
            with self.assertRaisesRegex(ValueError,"historical"):
                case_flow.run("revise",task,True)
            launch.assert_not_called()

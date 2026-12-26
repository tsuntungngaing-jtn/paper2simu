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

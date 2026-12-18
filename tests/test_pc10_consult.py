import tempfile, time, unittest
from pathlib import Path
from unittest.mock import patch
from server import research_agent as a

class Checks(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root=Path(tmp.name)
    def run_case(self,online=True):
        note=dict(fields={},domains=["flow"],failures=[],scores=[],paper_matches=[],knowledge={},asset="test",submission_ns=1,unresolved=[])
        a.respond(self.root,dict(improvement=dict(research_agent=online)),self.root,{},note,dict(history=[dict(point={})],best=None),None,"STOP",{},time.time_ns()+10**10,False)
        return note["agent"]
    def test_outage(self):
        with patch.object(a,"consult",side_effect=OSError("offline")),self.assertRaises(RuntimeError):
            self.run_case()
    def test_invalid(self):
        with patch.object(a,"consult",return_value={}),self.assertRaises(RuntimeError):
            self.run_case()
    def test_empty(self):
        with patch.object(a,"consult",return_value=dict(action="default",field="",value=0,query="specific",reason="test")),patch.object(a.science_inputs,"lookup",return_value={"hits":[]}) as lookup:
            self.assertEqual(self.run_case()["followup"]["hits"],[])
            lookup.assert_called_once()
    def test_offline_cache(self):
        with patch.object(a,"consult",side_effect=AssertionError):
            self.assertEqual(self.run_case(False)["mode"],"LOCAL_RULES")
            with self.assertRaises(ValueError):
                self.run_case()
if __name__=="__main__":
    unittest.main()

"""Optional interactive offline integration checks. See docs/trellis/snapshot-format.md."""
import copy
import importlib.util
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest


HERE = Path(__file__).resolve().parents[1] / "docs" / "trellis"
SPEC = importlib.util.spec_from_file_location("metro_projection", HERE / "metro_projection.py")
projection = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(projection)
EID = "EV-20000101-001"


def fixture():
    """Fabricated observations are confined to controlled UI tests."""
    old = dict(schema="p2s-metro-snapshot/2", id="archive", label="Archive fixture", period="historical",
               deployment="Archive fixture", case="TEST", profile="test", operation="archived",
               route="RT-002", observed_at=None, runtime="fixture-v1", stations={}, evidence={
                   EID:dict(title="Test assertion",locator="Synthetic data for UI verification",level="fixture",sha256=None)})
    current = dict(copy.deepcopy(old),id="now",label="Current fixture",period="current",deployment="Now",operation="current")
    old["stations"] = {"ST-013":{"state":"REPORTED_PASS","evidence":[EID],"note":"Historical fixture"}}
    current["stations"] = {
        "ST-004":{"state":"BLOCKED","evidence":[EID],"note":"Missing required fixture condition"},
        "ST-013":{"state":"NOT_REACHED","evidence":[EID],"note":"Dependent fixture stage","upstream":["ST-004"]},
        "ST-015":{"state":"NOT_RUN","evidence":[],"note":"Not tested"},
        "ST-010":{"state":"FAIL","evidence":[EID],"note":"Attempted fixture operation failed"},
        "ST-012":{"state":"BLOCKED","evidence":[EID],"note":"Source profile differs","recorded_scope":{"profile":"retired profile"}},
        "ST-006":{"state":"BLOCKED","evidence":[EID],"note":"Expired fixture evidence","valid_until":"2001-01-01T00:00:00Z"}}
    current["first"]={"unmet":"ST-004","failed":"ST-010","not_reached":"ST-013"}
    return {"snapshots":[old,current],"initial":dict(route="RT-002",deployment="Now")}


class RetainedExportChecks(unittest.TestCase):
    def setUp(self):
        self.tmp = TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.path = Path(self.tmp.name) / "projection.json"
        self.snapshot = fixture()["snapshots"][0]
        self.snapshot["stations"] = {}

    def bind(self, kind, data, **keys):
        import hashlib
        contents = json.dumps(data).encode()
        self.path.write_bytes(contents)
        digest = hashlib.sha256(contents).hexdigest()
        self.snapshot["evidence"][EID]["sha256"] = digest
        projection.bind_export(self.snapshot,dict(file=self.path,sha256=digest,evidence=EID,kind=kind,**keys))

    def test_progress_requires_exact_case_and_operation(self):
        data = dict(schema="pc10-production-progress/1", evidence_status="ORIGINAL_LEDGER_READBACK",case_id="TEST",
                    operations=[dict(operation_id="archived",native_terminal="OBSERVED",comparable_result="NOT_RUN")])
        self.bind("pc10-progress",data)
        self.assertEqual(self.snapshot["stations"]["ST-014"]["state"],"REPORTED_PASS")
        self.assertEqual(self.snapshot["stations"]["ST-016"]["state"],"NOT_RUN")
        data["case_id"] = "unrelated"
        with self.assertRaises(ValueError):
            self.bind("pc10-progress",data)

    def test_structural_roles_preserve_evidence_limits(self):
        keys = dict(task_id="test",plan_sha256="a"*64,journal_sha256="b"*64)
        data = dict(**keys,source_status="STRUCTURAL_RECORDS_ONLY",roles=[dict(role="A04",planned=2,
                    dispatch_recorded=1,outputs_recorded=0,adoptions_recorded=0)])
        self.bind("agent-progress",data,**keys)
        record = self.snapshot["agent_progress"]["roles"][0]
        self.assertEqual(record["dispatch_recorded"],1)
        self.assertEqual(record["E2_actual_execution"],"UNKNOWN")

    def test_trace_locator_and_digest(self):
        ids = dict(event_id="event1",trace_id="trace1",span_id="span1")
        self.bind("trace",dict(**ids,operation_id="archived",case_id="TEST"),**ids)
        self.assertIn("span1",self.snapshot["evidence"][EID]["locator"])
        with self.assertRaises(ValueError):
            projection.verified_json(self.path,"0"*64)
        self.assertFalse(self.snapshot["stations"])


@unittest.skipUnless(os.environ.get("METRO_BROWSER"), "set METRO_BROWSER to an installed Chromium executable")
class BrowserChecks(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from playwright.sync_api import sync_playwright
        cls.manager=sync_playwright().start()
        cls.browser=cls.manager.chromium.launch(executable_path=os.environ["METRO_BROWSER"],headless=True)

    @classmethod
    def tearDownClass(cls):
        cls.browser.close()
        cls.manager.stop()

    def setUp(self):
        self.tmp=TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        temp=Path(self.tmp.name)
        self.path=temp/"metro.html"
        self.path.write_text(projection.render(fixture(),json.loads((HERE/"registry.json").read_bytes()),
                                                (HERE/"metro.html").read_text(encoding="utf-8")),encoding="utf-8")
        self.page=self.browser.new_page()
        self.addCleanup(self.page.close)
        self.network=[]
        self.page.on("request",lambda req:self.network.append(req.url))
        self.page.goto(self.path.as_uri())

    def state(self,key):
        return self.page.locator('[data-station="'+key+'"]').get_attribute("data-state")

    def test_005_historical_and_current(self):
        self.assertEqual(self.state("ST-013"),"NOT_REACHED")
        self.page.locator("#deployment").select_option("Archive fixture")
        self.assertEqual(self.state("ST-013"),"REPORTED_PASS")
        self.page.get_by_role("button",name="Version regression",exact=True).click()
        self.assertIn("NOT_REACHED",self.page.locator("#view").inner_text())

    def test_006_block_and_descendant(self):
        self.assertIn("ST-004 · ",self.page.locator(".first article").nth(1).inner_text())
        self.page.locator('[data-station="ST-004"]').click()
        self.assertIn("ST-013",self.page.locator("#detail").inner_text())
        self.assertEqual(self.state("ST-013"),"NOT_REACHED")

    def test_007_unobserved_unrun_failure(self):
        self.assertEqual([self.state(x) for x in ["ST-003","ST-015","ST-010"]],["UNKNOWN","NOT_RUN","FAIL"])

    def test_008_independent_route(self):
        self.assertEqual(self.state("ST-010"),"FAIL")
        self.page.locator("#solver").select_option("Fluent")
        self.page.locator("#route").select_option("RT-006")
        self.assertEqual(self.state("ST-022"),"UNKNOWN")
        self.assertEqual(self.state("ST-004"),"UNKNOWN")

    def test_009_redacted_import(self):
        source=Path(self.tmp.name)/"snapshot.json"
        source.write_text(json.dumps(fixture()["snapshots"][0]),encoding="utf-8")
        self.page.locator("#file").set_input_files(source)
        self.page.wait_for_function("document.getElementById('scope').textContent.includes('External assertions')")
        self.assertEqual(self.state("ST-013"),"REPORTED_PASS")
        self.page.get_by_role("button",name="Evidence viewer",exact=True).click()
        self.assertIn(EID,self.page.locator("#view").inner_text())

    def test_011_stale(self):
        self.assertEqual(self.state("ST-006"),"STALE")
        self.assertEqual(self.state("ST-012"),"STALE")
        self.page.locator('[data-station="ST-006"]').click()
        self.assertIn("2001-01-01",self.page.locator("#detail").inner_text())

    def test_012_read_only(self):
        for name in ["Agent monitor","Incident explorer","Version regression","Development task board","Evidence viewer","Network overview"]:
            self.page.get_by_role("button",name=name,exact=True).click()
        self.assertEqual(self.page.locator("form,a[href],script[src],iframe,object").count(),0)
        policy=self.page.locator("meta[http-equiv='Content-Security-Policy']").get_attribute("content")
        self.assertIn("connect-src 'none'",policy)
        self.assertIn("form-action 'none'",policy)
        self.assertEqual(self.network,[self.path.as_uri()])
        import re
        html=(HERE/"metro.html").read_text(encoding="utf-8")
        self.assertIsNone(re.search(r"\b(fetch|XMLHttpRequest|WebSocket|sendBeacon|eval|window\.open)\s*\(",html))

if __name__ == "__main__":
    unittest.main()

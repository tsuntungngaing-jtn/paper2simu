"""Controlled registration and first/restore checks, not Windows authority."""
import copy
import json
from pathlib import Path
import socket
import sys
import time
import unittest
from tempfile import TemporaryDirectory
from unittest.mock import patch
from server import pc10_enrollment as enrollment
from server import pc10_native_policy as policy
from server.review_authority import content_digest


class Preparation(unittest.TestCase):
    def setUp(self):
        tmp=TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root=Path(tmp.name).resolve()
        self.out=self.root/"out";self.out.mkdir()
        self.audit=self.root/"audit";self.audit.mkdir()
        p=json.loads((Path(__file__).resolve().parents[1]/"examples/pc10-native-policy.example.json").read_bytes())
        p.update(host=None,administrator_sid=None,worker_python=None,worker_python_sha256=None,
                 source_sha256=None,resource_id=None,executor_id=None,endpoint_id=None,
                 coordination_db=None,production_clock=None,audit_dir=None,
                 enrollment="FIRST",clock_enrollment="FIRST",resource_receipt=None,
                 roots=[str(self.out)],output_root=str(self.out),
                 submission_window_expires_ns=time.time_ns()+10**12)
        p["clock_contract"].update(case_id="P044",contract_sha256="a"*64)
        p["production"]["case_id"]="P044"
        for i,o in enumerate([*p["fixtures"],p["production"]]):
            o["preparation"].update(mph_sha256=str(i+1)*64,output_root=str(self.out))
        self.p=p
        self.request=self.root/"request.json"
        self.request.write_text(json.dumps(p))
        self.evidence=self.root/"retained.json";self.evidence.write_text('{"fixture":true}')
        ev={"path":str(self.evidence),"sha256":policy.sha_file(self.evidence)}
        self.receipt=self.root/"receipt.json"
        self.record={"host":socket.gethostname(),"administrator_sid":"test-sid","resource_id":"original",
                     "roots":p["roots"],"disposition":"EXCLUSIVE_ADMITTED","observations":[ev],
                     "enrollment_binding":{"executor_id":"original-executor","endpoint_id":"original-endpoint",
                     "coordination_db":str(self.root/"coordinator.sqlite"),
                     "production_clock":str(self.root/"clock.sqlite"),"audit_dir":str(self.audit),
                     "enrollment":"FIRST","clock_enrollment":"FIRST","case_id":"P044",
                     "clock_contract_sha256":content_digest(p["clock_contract"]),"original_inventory":[ev]}}
        self.receipt.write_text(json.dumps(self.record))
        for mod,name,value in ((enrollment,"windows_admin",lambda:{"sid":"test-sid"}),
                               (enrollment,"protected",lambda path,sid:Path(path)),
                               (policy,"protected",lambda path,sid:Path(path)),
                               (enrollment,"canonical",lambda path,*args:Path(path)),
                               (enrollment,"source_digest",lambda:"b"*64)):
            x=patch.object(mod,name,side_effect=value);x.start();self.addCleanup(x.stop)

    def test_missing_resource_reports_all_without_mutating(self):
        r=enrollment.prepare_registration(self.request)
        self.assertEqual(r["status"],"REGISTRATION_DRAFT_BLOCKED")
        self.assertIn("resource_receipt",{b["field"] for b in r["blockers"]})
        self.assertIn("production_clock",{b["field"] for b in r["blockers"]})
        self.assertEqual(r["draft"]["administrator_sid"],"test-sid")
        self.assertFalse(r["native_execution_authorized"])
        self.assertEqual(json.loads(self.request.read_bytes()),self.p)

    def test_real_binding_completes_draft_without_opening_clock_or_domain(self):
        r=enrollment.prepare_registration(self.request,self.receipt)
        self.assertEqual(r["status"],"REGISTRATION_DRAFT_READY")
        self.assertEqual(r["draft"]["resource_id"],"original")
        self.assertIsNone(r["draft"]["phase_review"])
        self.assertFalse(Path(r["draft"]["coordination_db"]).exists())
        self.assertFalse(Path(r["draft"]["production_clock"]).exists())
        self.assertEqual(r["draft"]["clock_contract"],self.p["clock_contract"])

    def test_expired_window_not_renewed(self):
        self.p["submission_window_expires_ns"]=1
        self.request.write_text(json.dumps(self.p))
        r=enrollment.prepare_registration(self.request,self.receipt)
        self.assertIn("SUBMISSION_WINDOW_EXPIRED_OR_UNKNOWN",{b["code"] for b in r["blockers"]})
        self.assertEqual(r["draft"]["submission_window_expires_ns"],1)

    def test_no_restore_replacement_or_conflicting_binding(self):
        self.record["enrollment_binding"]["clock_contract_sha256"]="c"*64
        self.receipt.write_text(json.dumps(self.record))
        with self.assertRaises(PermissionError):
            enrollment.prepare_registration(self.request,self.receipt)
        self.record["enrollment_binding"]["clock_contract_sha256"]=content_digest(self.p["clock_contract"])
        self.record["enrollment_binding"]["enrollment"]="RESTORE"
        self.p["enrollment"]="RESTORE"
        self.request.write_text(json.dumps(self.p))
        self.receipt.write_text(json.dumps(self.record))
        with self.assertRaisesRegex(PermissionError,"RESTORE ledger unavailable"):
            enrollment.prepare_registration(self.request,self.receipt)

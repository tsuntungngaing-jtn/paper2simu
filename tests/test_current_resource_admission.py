"""Controlled original Coordinator/guard scenarios; not commercial readiness."""
import hashlib
import json
from datetime import datetime, timezone
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import patch

from server.coordination import Coordinator, CoordinationError, initialize
from server.current_resource_admission import current_records, observe_exclusive_scope
from server.shared_guard import check_history


class CurrentScope(TestCase):
    def setUp(self):
        temp=TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root=Path(temp.name).resolve()
        self.out=self.root/"out"
        self.out.mkdir()
        (self.out/"job-manifests").mkdir()
        self.path=self.out/"job-manifests"/"old.json"
        self.original={"job_id":"old","operation_id":"old-op","status":"failed",
                       "model_name":"m","study_name":"std1","submitted_at":100.0,"completed_at":101.0}
        self.path.write_text(json.dumps(self.original))
        self.source=self.root/"evidence.txt"
        self.source.write_text("controlled fixture, no actual resource authority")
        ev=self.ref(self.source)
        self.origin=self.root/"origin.json"
        self.origin.write_text(json.dumps({**{k:self.original[k] for k in
            ("job_id","operation_id","model_name","study_name","submitted_at")},
            "case_id":"oldcase","host_id":"test","resource_id":"r",
            "execution_site":"LOCAL_ONLY","source_artifacts":[ev]}))
        self.scope={"schema":"current-resource-admission/1","epoch_id":"epoch","resource_id":"r",
                    "host":"test","roots":[str(self.out)],"operation_ids":["new-op"],
                    "license_type":"CPU_LOCKED","license_evidence":[ev],"coverage_evidence":[ev],
                    "excluded_entries":[{"entry_id":"legacy","kind":"WINDOWS_SERVICE",
                        "name":"Legacy","command_fragments":["legacy.py"],"evidence":[ev]}],
                    "records":[{"manifest":self.ref(self.path),"origin":self.ref(self.origin)}]}
        self.policy=SimpleNamespace(sid="test",receipt={"current_admission":self.scope},data={
            "execution_profile":"BASELINE_SINGLE_WRITER","strict_required":False,"review_requirement":"ADVISORY",
            "human_hold":False,"independent_veto":False,"host":"test","resource_id":"r","roots":[str(self.out)],
            "fixtures":[],"production":{"operation_id":"new-op"},"clock_contract":{"case_id":"P044"},
            "counted_job_ids":["old"],"historical_submission_count":1})
        self.live={"boot":datetime.fromtimestamp(1000,timezone.utc).isoformat(),
                   "processes":[{"ProcessId":999999,"Name":"System"}],
                   "services":[{"Name":"Legacy","State":"Stopped","StartMode":"Disabled"}],"tasks":[]}
        for name in ("server.current_resource_admission.protected","server.pc10_native_policy.protected",
                     "server.current_resource_admission.canonical"):
            x=patch(name,side_effect=lambda p,*a:Path(p))
            x.start();self.addCleanup(x.stop)
        db=self.root/"coordinator.sqlite"
        initialize(db,"r",roots=[self.out])
        self.coordinator=Coordinator(db,"r")

    @staticmethod
    def ref(path):
        return {"path":str(path),"sha256":hashlib.sha256(path.read_bytes()).hexdigest()}

    def verify(self):
        return current_records(self.policy,[self.out],"new-op",observer=lambda:self.live)["records"]

    def test_project_bound_receipt_is_not_a_legacy_upgrade(self):
        original=dict(self.scope)
        project=dict(original,schema="current-resource-admission/2",
                     project_sha256="a"*64,records=[])
        del project["operation_ids"]
        def observe(scope,oid,grant=None):
            return observe_exclusive_scope(scope,resource_id="r",host="test",
                roots=[str(self.out)],operation_ids=["new-op","derived-op"],
                operation_id=oid,sid="test",idle=True,observer=lambda:self.live,
                project_sha256=grant)[2]
        with self.assertRaisesRegex(PermissionError,"administrator disposition"):
            observe(original,"derived-op","a"*64)
        with self.assertRaisesRegex(PermissionError,"project resource disposition"):
            observe(project,"derived-op")
        with self.assertRaisesRegex(PermissionError,"project resource disposition"):
            observe(project,"derived-op","b"*64)
        with self.assertRaisesRegex(PermissionError,"project resource disposition"):
            observe(project,"unknown","a"*64)
        self.assertEqual(observe(project,"derived-op","a"*64)["project_sha256"],"a"*64)
        self.assertEqual(observe(project,"new-op","a"*64)["operation_id"],"new-op")
        self.policy.receipt["current_admission"]=project
        with self.assertRaisesRegex(PermissionError,"project resource disposition"):
            self.verify()
        self.policy.receipt["current_admission"]=original
        self.assertEqual(self.verify()[self.path]["historical_outcome"],"failed")

    def test_actual_guard_in_transaction_preserves_failed(self):
        raw=self.path.read_bytes()
        with self.assertRaises(CoordinationError):
            check_history([self.out],[])
        def admit(roots,rows):
            check_history(roots,rows,"new-op",current_records=self.verify())
        row=self.coordinator.reserve("new-op",{},"writer","native_fixture",check_history=admit)
        self.assertFalse(row["existing"])
        self.assertEqual(self.path.read_bytes(),raw)
        self.assertEqual(self.verify()[self.path]["historical_outcome"],"failed")
        with self.assertRaisesRegex(CoordinationError,"already claimed"):
            self.coordinator.reserve("other",{},"writer","native_fixture",check_history=admit)

    def test_unknown_remote_and_same_root_control_only_not_enough(self):
        (self.out/"job-manifests"/"r14.json").write_text(json.dumps({"job_id":"r14","status":"running"}))
        with self.assertRaises(CoordinationError):
            check_history([self.out],[],current_records=self.verify())
        self.live["services"][0]["StartMode"]="Auto"
        with self.assertRaises(PermissionError):
            self.verify()

    def test_scope_and_original_hash_are_not_fungible(self):
        current=self.verify()
        with self.assertRaises(CoordinationError):
            check_history([self.out],[],"old-op",current_records=current)
        self.path.write_text(json.dumps({**self.original,"completed_at":102}))
        with self.assertRaises(CoordinationError):
            check_history([self.out],[],current_records=current)
        self.path.write_text(json.dumps(self.original))
        origin=json.loads(self.origin.read_bytes())
        self.origin.write_text(json.dumps({**origin,"execution_site":"REMOTE_UNKNOWN"}))
        self.scope["records"][0]["origin"]=self.ref(self.origin)
        with self.assertRaises(PermissionError):
            self.verify()

    def test_legacy_no_original_operation_is_not_invented(self):
        del self.original["operation_id"]
        self.path.write_text(json.dumps(self.original))
        origin=json.loads(self.origin.read_bytes())
        origin["operation_id"]=None
        self.origin.write_text(json.dumps(origin))
        self.scope["records"][0]={"manifest":self.ref(self.path),"origin":self.ref(self.origin)}
        raw=self.path.read_bytes()
        records=self.verify()
        self.assertIsNone(records[self.path]["operation_id"])
        check_history([self.out],[],"new-op",current_records=records)
        self.assertEqual(self.path.read_bytes(),raw)
        origin["operation_id"]="fabricated"
        self.origin.write_text(json.dumps(origin))
        self.scope["records"][0]["origin"]=self.ref(self.origin)
        with self.assertRaises(PermissionError):
            self.verify()
        origin["operation_id"]=None
        origin["execution_site"]="REMOTE_UNKNOWN"
        self.origin.write_text(json.dumps(origin))
        self.scope["records"][0]["origin"]=self.ref(self.origin)
        with self.assertRaises(PermissionError):
            self.verify()


    def _enable_standing(self):
        # Simulate an existing administrator-protected origin inventory.
        # Neither the ledger nor the original manifest is rewritten.
        directory = self.root / "original-provenance"
        directory.mkdir()
        self.original["status"] = "running"
        self.original.pop("completed_at")
        self.path.write_text(json.dumps(self.original))
        self.scope.update(schema="current-resource-admission/3",
                          origin_directory=str(directory), records=[])
        association = directory / "old.json"
        association.write_text(json.dumps({"manifest": self.ref(self.path),
                                           "origin": self.ref(self.origin)}))
        return association

    def test_standing_reboot_admission_reopens_original_ledger_without_signatures(self):
        self._enable_standing()
        raw = self.path.read_bytes()
        # An interrupted historical job is not safe simply because a new
        # process exists. Its latest execution must precede the actual boot.
        self.live["boot"] = datetime.fromtimestamp(99, timezone.utc).isoformat()
        with self.assertRaises(ValueError):
            self.verify()
        self.live["boot"] = datetime.fromtimestamp(1000, timezone.utc).isoformat()
        # Reopen the same Coordinator after the simulated reboot. Admission
        # consumes protected provenance and live observation, not a signature.
        c = Coordinator(self.coordinator.path, "r")
        records = self.verify()
        self.assertEqual(records[self.path]["native_result"], "LOST_UNVERIFIED")
        self.assertEqual(records[self.path]["historical_budget"], "UNCHANGED")
        self.assertEqual(records[self.path]["scientific_status"], "UNVERIFIED")
        row = c.reserve("new-op", {}, "writer", "native_fixture",
                        check_history=lambda roots, rows: check_history(
                            roots, rows, "new-op", current_records=self.verify()))
        self.assertFalse(row["existing"])
        self.assertEqual(self.path.read_bytes(), raw)
        with self.assertRaisesRegex(CoordinationError, "already claimed"):
            c.reserve("other", {}, "writer", "native_fixture")
        self.assertTrue(c.get(job_id=row["job_id"])["operation_id"] == "new-op")

    def test_standing_missing_origin_and_remote_stay_blocked(self):
        association = self._enable_standing()
        original = json.loads(association.read_bytes())
        association.unlink()
        with self.assertRaisesRegex(CoordinationError, "HISTORY_UNRESOLVED"):
            check_history([self.out], [], "new-op", current_records=self.verify())
        origin = json.loads(self.origin.read_bytes())
        for site in ("REMOTE_UNKNOWN", "MIXED"):
            origin["execution_site"] = site
            self.origin.write_text(json.dumps(origin))
            association.write_text(json.dumps({**original, "origin": self.ref(self.origin)}))
            with self.assertRaises(PermissionError):
                self.verify()

    def test_standing_conflicting_original_and_active_claim_stay_blocked(self):
        self._enable_standing()
        verified = self.verify()
        self.path.write_text(json.dumps({**self.original, "events": [{"time": 1001}]}))
        with self.assertRaises(PermissionError):
            self.verify()
        with self.assertRaises(CoordinationError):
            check_history([self.out], [], "new-op", current_records=verified)
        self.path.write_text(json.dumps(self.original))
        claim = self.coordinator.reserve("existing-op", {}, "writer", "native_solve")
        with self.assertRaisesRegex(CoordinationError, "already claimed"):
            self.coordinator.reserve("new-op", {}, "writer", "native_fixture",
                check_history=lambda roots, rows: check_history(
                    roots, rows, "new-op", current_records=self.verify()))
        self.assertFalse(self.coordinator.get(job_id=claim["job_id"])["released"])

    def test_standing_does_not_reinterpret_legacy_or_same_case(self):
        association = self._enable_standing()
        origin = json.loads(self.origin.read_bytes())
        origin["case_id"] = "P044"
        self.origin.write_text(json.dumps(origin))
        original = json.loads(association.read_bytes())
        association.write_text(json.dumps({**original, "origin": self.ref(self.origin)}))
        with self.assertRaises(PermissionError):
            self.verify()
        origin["case_id"] = "oldcase"
        self.origin.write_text(json.dumps(origin))
        self.scope["records"] = [{**original, "origin": self.ref(self.origin)}]
        self.scope["schema"] = "current-resource-admission/1"
        del self.scope["origin_directory"]
        with self.assertRaises(PermissionError):
            self.verify()


    def test_standing_cannot_erase_historical_submission_or_enter_strict_route(self):
        self._enable_standing()
        self.policy.data["counted_job_ids"] = []
        with self.assertRaisesRegex(PermissionError, "cumulative budget"):
            self.verify()
        self.policy.data["counted_job_ids"] = ["old"]
        with self.assertRaisesRegex(PermissionError, "protected baseline"):
            observe_exclusive_scope(self.scope, resource_id="r", host="test",
                roots=[str(self.out)], operation_ids=["new-op"], operation_id="new-op",
                sid="test", idle=True, observer=lambda:self.live)
        self.assertEqual(self.verify()[self.path]["historical_budget"], "UNCHANGED")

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
from server.current_resource_admission import current_records
from server.shared_guard import check_history
from server.review_authority import content_digest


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
            "fixtures":[],"production":{"operation_id":"new-op"},"clock_contract":{"case_id":"P044"}})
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

    def test_explicit_task_scope_covers_multiple_planned_operations(self):
        # Controlled receipt, not a new real allocator decision. Legacy
        # operation scope may not silently widen even when the plan grows.
        self.policy.data["fixtures"] = [{"operation_id": "new-fixture"}]
        self.policy.data["clock_contract"].update(
            budget_seconds=14400, contract_sha256="a" * 64, history=[])
        with self.assertRaisesRegex(PermissionError, "operation not covered"):
            current_records(self.policy, [self.out], "new-fixture", observer=lambda: self.live)
        self.scope["schema"] = "current-resource-admission/task/1"
        del self.scope["operation_ids"]
        self.policy.receipt["enrollment_binding"] = {
            "case_id": "P044",
            "clock_contract_sha256": content_digest(self.policy.data["clock_contract"])}
        before = self.path.read_bytes()
        for op in ("new-op", "new-fixture"):
            def admit(roots, rows):
                current = current_records(self.policy, roots, op, observer=lambda: self.live)
                check_history(roots, rows, op, current_records=current["records"])
            row = self.coordinator.reserve(op, {}, "writer", "native_fixture", check_history=admit)
            self.assertFalse(row["existing"])
            self.coordinator.release(row["job_id"], "writer", {"never_started": True})
        self.assertEqual(self.path.read_bytes(), before)
        self.assertEqual(len(self.coordinator.inspect()), 2)
        with self.assertRaisesRegex(PermissionError, "outside enrolled task plan"):
            current_records(self.policy, [self.out], "unlisted", observer=lambda: self.live)
        self.policy.data["clock_contract"]["case_id"] = "different-case"
        with self.assertRaisesRegex(PermissionError, "original enrollment contract"):
            self.verify()

    def test_task_lifetime_is_consumed_by_actual_admission(self):
        self.policy.data.update(submission_window_expires_ns=None,authorization_expires_ns=None)
        self.scope["schema"]="current-resource-admission/task/1"
        del self.scope["operation_ids"]
        self.scope["authorization_expires_ns"]=None
        self.policy.receipt["enrollment_binding"]={
            "case_id":"P044","clock_contract_sha256":content_digest(self.policy.data["clock_contract"])}
        self.assertEqual(self.verify()[self.path]["historical_outcome"],"failed")
        self.scope["authorization_expires_ns"]=1
        with self.assertRaisesRegex(PermissionError,"task lifetime disposition conflicts"):
            self.verify()

    def test_task_scope_cannot_be_inferred_or_mixed_with_legacy_fields(self):
        self.scope["schema"] = "current-resource-admission/task/1"
        with self.assertRaisesRegex(PermissionError, "current scope differs"):
            self.verify()
        del self.scope["operation_ids"]
        with self.assertRaisesRegex(PermissionError, "original enrollment contract"):
            self.verify()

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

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
                               (__import__("server.current_resource_admission",fromlist=["protected"]),"protected",lambda path,sid:Path(path)),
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

    def test_registration_accepts_two_normal_and_one_stop(self):
        extra = copy.deepcopy(self.p["fixtures"][0])
        extra.update(operation_id="repeat-normal", run_id="repeat-run", case_id="fixture:repeat")
        extra["preparation"].update(result_path="repeat-result", progress_path="repeat-progress")
        self.p["fixtures"].append(extra)
        self.request.write_text(json.dumps(self.p))
        result = enrollment.prepare_registration(self.request, self.receipt)
        self.assertEqual(result["status"], "REGISTRATION_DRAFT_READY")
        self.assertEqual(len(result["draft"]["fixtures"]), 3)
        self.assertFalse(result["native_execution_authorized"])

    def test_explicit_task_lifetime_registers_without_second_window(self):
        self.p.update(submission_window_expires_ns=None, authorization_expires_ns=time.time_ns()+10**12)
        self.record["current_admission"] = dict(
            schema="current-resource-admission/task/1", resource_id="original",
            host=self.record["host"], roots=self.record["roots"],
            authorization_expires_ns=self.p["authorization_expires_ns"])
        scope=self.record["current_admission"]
        ev=self.record["observations"]
        scope.update(epoch_id="controlled",license_type="CPU_LOCKED",
                     license_evidence=ev,coverage_evidence=ev,records=[],
                     excluded_entries=[dict(entry_id="legacy",kind="WINDOWS_SERVICE",name="Legacy",
                                            command_fragments=["legacy.py"],evidence=ev)])
        self.request.write_text(json.dumps(self.p))
        self.receipt.write_text(json.dumps(self.record))
        original = self.request.read_bytes()
        from server import pc10_adoption as adoption
        ready = adoption.plan(self.request, self.receipt)
        self.assertEqual(ready["status"], "REGISTRATION_DRAFT_READY")
        self.assertIsNone(ready["management_window_request"])
        self.assertIsNone(ready["draft"]["submission_window_expires_ns"])
        target = self.root / "registered.json"
        prepared = self.root / "prepared.json"
        prepared.write_text(json.dumps(ready["draft"]))
        with patch.object(policy,"windows_admin",return_value={"sid":"test-sid"}), \
             patch.object(policy,"source_digest",return_value="b"*64), \
             patch.dict("os.environ",{"PAPER2SIMU_REQUIRE_A04_GATE":"0"}):
            result = policy.register_policy(prepared,target)
            self.assertEqual(result["status"],"LOCAL_POLICY_REGISTERED")
            loaded = policy.LocalPolicy(target)
            self.assertEqual(loaded.check_submission([]),0)
            self.assertEqual(loaded.effective_submission_window_ns(),self.p["authorization_expires_ns"])
            with patch.object(policy.time,"time_ns",return_value=self.p["authorization_expires_ns"]+1):
                with self.assertRaisesRegex(PermissionError,"actual task authorization expired"):
                    loaded.check_submission([])
        self.assertEqual(self.request.read_bytes(),original)
        self.assertFalse(Path(ready["draft"]["production_clock"]).exists())
        self.assertFalse(Path(ready["draft"]["coordination_db"]).exists())

    def test_real_registered_scope_and_preapproved_method_reaches_production(self):
        """F04 after: real policy/guard/Coordinator/clock; only OS/vendor boundary controlled."""
        from datetime import datetime, timezone
        from functools import partial
        from server import current_resource_admission as admission
        from server import pc10_native_entry as entry, pc10_research
        from test_pc10_native_entry import ControlledWorker

        self.p.update(submission_window_expires_ns=None, authorization_expires_ns=time.time_ns()+10**12)
        for i, op in enumerate([*self.p["fixtures"],self.p["production"]]):
            model=self.out/("model-%d.mph" % i)
            model.write_bytes(("controlled input %d" % i).encode())
            op["preparation"].update(model_path=str(model),mph_sha256=policy.sha_file(model),
                result_path=str(self.out/("result-%d.mph" % i)),
                progress_path=str(self.out/("progress-%d.log" % i)))
            op["cap_seconds"]=8
        ev=self.record["observations"]
        self.record["current_admission"]=dict(schema="current-resource-admission/task/1",
            resource_id="original",host=self.record["host"],roots=self.record["roots"],
            authorization_expires_ns=self.p["authorization_expires_ns"],epoch_id="controlled",
            license_type="CPU_LOCKED",license_evidence=ev,coverage_evidence=ev,records=[],
            excluded_entries=[dict(entry_id="legacy",kind="WINDOWS_SERVICE",name="Legacy",
                                   command_fragments=["legacy.py"],evidence=ev)])
        self.request.write_text(json.dumps(self.p))
        self.receipt.write_text(json.dumps(self.record))
        draft=enrollment.prepare_registration(self.request,self.receipt)
        self.assertEqual(draft["status"],"REGISTRATION_DRAFT_READY",draft["blockers"])
        p=draft["draft"]
        # Simulate the independently issued method evidence at the existing
        # protected resource boundary. Never write test authority to a real host.
        method=self.root/"approved-method.json"
        method.write_text(json.dumps(dict(schema="pc10-approved-phase-method/1",method="COMSOL_RUNALL_CALL",
            decision="ORIGINAL_CONTRACT_METHOD_APPROVED_FOR_QUALIFICATION",
            contract_sha256=p["clock_contract"]["contract_sha256"],
            production_mph_sha256=p["production"]["preparation"]["mph_sha256"],
            source_sha256=p["source_sha256"],worker_python_sha256=p["worker_python_sha256"],
            fixture_plan_sha256=content_digest(p["fixtures"]),vendor_build="test-build",
            production_solver_tag="sol1",reviewer="controlled independent method evidence",
            phase_observations=ev)))
        self.record["phase_method_review"]=dict(path=str(method),sha256=policy.sha_file(method))
        self.receipt.write_text(json.dumps(self.record))
        ready=enrollment.prepare_registration(self.request,self.receipt)
        self.assertEqual(ready["status"],"REGISTRATION_DRAFT_READY",ready["blockers"])
        prepared=self.root/"prepared.json"
        prepared.write_text(json.dumps(ready["draft"]))
        target=self.root/"registered.json"
        live={"boot":datetime.fromtimestamp(1000,timezone.utc).isoformat(),
              "processes":[{"ProcessId":999999,"Name":"System"}],
              "services":[{"Name":"Legacy","State":"Stopped","StartMode":"Disabled"}],"tasks":[]}
        actual_current=admission.current_records
        actual_run=entry.run_one
        with patch.object(policy,"windows_admin",return_value={"sid":"test-sid","pid":100,"birth_ns":1}), \
             patch.object(policy,"source_digest",return_value="b"*64), \
             patch.object(entry,"protected",side_effect=lambda p,sid:Path(p)), \
             patch.object(pc10_research,"protected",side_effect=lambda p,sid:Path(p)), \
             patch.object(admission,"current_records",side_effect=partial(actual_current,observer=lambda:live)), \
             patch.object(entry,"run_one",side_effect=partial(actual_run,worker_factory=ControlledWorker)), \
             patch.dict("os.environ",{"PAPER2SIMU_REQUIRE_A04_GATE":"0"}):
            self.assertEqual(policy.register_policy(prepared,target)["status"],"LOCAL_POLICY_REGISTERED")
            loaded=policy.LocalPolicy(target)
            original=target.read_bytes()
            ControlledWorker.created=[]
            result=entry.run(loaded)
            self.assertEqual(result["production"]["status"],"OBSERVATION_COMPLETE",result)
            self.assertTrue(result["production"]["resource_released"])
            self.assertEqual(result["production"]["case_clock"]["budget_ns"],14400*10**9)
            self.assertGreater(result["production"]["case_clock"]["verified_elapsed_ns"],0)
            c,_=entry.open_domain(loaded)
            self.assertEqual(len(c.inspect()),3)
            self.assertTrue(all(x["released"] for x in c.inspect()))
            prod=c.get(operation_id=loaded.data["production"]["operation_id"])
            self.assertEqual(len(prod["request"]["phase_review_sha256"]),64)
            self.assertFalse((loaded.audit/"attached-phase-review.json").exists())
            self.assertEqual(entry.run(policy.LocalPolicy(target)),result)
            self.assertEqual(len(ControlledWorker.created),3)
            self.assertEqual(target.read_bytes(),original)

    def test_incomplete_current_scope_rejected_before_registration(self):
        self.p.update(submission_window_expires_ns=None,authorization_expires_ns=None)
        self.record["current_admission"]=dict(schema="current-resource-admission/task/1",
            resource_id="original",host=self.record["host"],roots=self.record["roots"],
            authorization_expires_ns=None)
        self.request.write_text(json.dumps(self.p))
        self.receipt.write_text(json.dumps(self.record))
        result=enrollment.prepare_registration(self.request,self.receipt)
        self.assertEqual(result["status"],"REGISTRATION_DRAFT_BLOCKED")
        self.assertIn("CURRENT_RESOURCE_SCOPE_INVALID",{b["code"] for b in result["blockers"]})
        with self.assertRaisesRegex(PermissionError,"current scope differs"):
            enrollment.verify_registration_binding(result["draft"],"test-sid")
        self.assertFalse(Path(result["draft"]["coordination_db"]).exists())

    def test_task_lifetime_cannot_be_inferred_from_null_or_old_window(self):
        self.p.update(submission_window_expires_ns=None, authorization_expires_ns=None)
        self.request.write_text(json.dumps(self.p))
        result = enrollment.prepare_registration(self.request,self.receipt)
        self.assertEqual(result["status"],"REGISTRATION_DRAFT_BLOCKED")
        self.assertIn("TASK_LIFETIME_SCOPE_INVALID",{b["code"] for b in result["blockers"]})
        self.record["current_admission"] = dict(
            schema="current-resource-admission/task/1", resource_id="original",
            host=self.record["host"], roots=self.record["roots"], authorization_expires_ns=None)
        self.p["submission_window_expires_ns"]=1
        self.request.write_text(json.dumps(self.p))
        self.receipt.write_text(json.dumps(self.record))
        result = enrollment.prepare_registration(self.request,self.receipt)
        self.assertEqual(result["status"],"REGISTRATION_DRAFT_BLOCKED")
        self.assertIn("TASK_LIFETIME_SCOPE_INVALID",{b["code"] for b in result["blockers"]})

    def test_expired_window_not_renewed(self):
        self.p["submission_window_expires_ns"]=1
        self.request.write_text(json.dumps(self.p))
        r=enrollment.prepare_registration(self.request,self.receipt)
        self.assertIn("SUBMISSION_WINDOW_EXPIRED_OR_UNKNOWN",{b["code"] for b in r["blockers"]})
        self.assertEqual(r["draft"]["submission_window_expires_ns"],1)

    def test_no_restore_replacement_or_conflicting_binding(self):
        self.record["enrollment_binding"]["clock_contract_sha256"]="c"*64
        self.receipt.write_text(json.dumps(self.record))
        result=enrollment.prepare_registration(self.request,self.receipt)
        self.assertIn("RESOURCE_OR_ENROLLMENT_EVIDENCE_INVALID",{b["code"] for b in result["blockers"]})
        self.record["enrollment_binding"]["clock_contract_sha256"]=content_digest(self.p["clock_contract"])
        self.record["enrollment_binding"]["enrollment"]="RESTORE"
        self.p["enrollment"]="RESTORE"
        self.request.write_text(json.dumps(self.p))
        self.receipt.write_text(json.dumps(self.record))
        result=enrollment.prepare_registration(self.request,self.receipt)
        self.assertIn("ORIGINAL_LEDGER_UNAVAILABLE_OR_CONFLICTING",{b["code"] for b in result["blockers"]})


    def test_stale_triple_nested_null_and_expiry_aggregate(self):
        self.p.update(worker_python="old PR52",worker_python_sha256="c"*64,source_sha256="d"*64,
                      submission_window_expires_ns=1)
        self.p["clock_contract"].update(case_id=None,history=None)
        self.p["production"]["case_id"]=None
        self.request.write_text(json.dumps(self.p))
        before=self.request.read_bytes()
        result=enrollment.prepare_registration(self.request)
        self.assertEqual(set(result["resolved"]) & set(enrollment.DEPLOYMENT),set(enrollment.DEPLOYMENT))
        fields={b["field"] for b in result["blockers"]}
        self.assertTrue({"resource_receipt","enrollment","clock_enrollment","clock_contract.case_id",
                         "clock_contract.history","production.case_id","submission_window_expires_ns"}<=fields)
        self.assertEqual(self.request.read_bytes(),before)
        self.assertIsNone(result["draft"]["clock_contract"]["history"])
        self.assertEqual(result["clock_balance"],"UNVERIFIED")

    def test_actual_original_contract_resolves_missing_nested_fields(self):
        self.record["enrollment_binding"]["clock_contract"]=copy.deepcopy(self.p["clock_contract"])
        self.p["clock_contract"].update(case_id=None,history=None)
        self.p["production"]["case_id"]=None
        self.request.write_text(json.dumps(self.p))
        self.receipt.write_text(json.dumps(self.record))
        result=enrollment.prepare_registration(self.request,self.receipt)
        self.assertEqual(result["status"],"REGISTRATION_DRAFT_READY")
        self.assertEqual(result["draft"]["clock_contract"]["history"],[])
        self.assertEqual(result["draft"]["production"]["case_id"],"P044")
        self.assertEqual(result["clock_balance"],"UNVERIFIED")

    def test_actual_scoped_window_only_and_no_count_reset(self):
        self.p["submission_window_expires_ns"]=1
        self.p["historical_submission_count"]=25
        self.request.write_text(json.dumps(self.p))
        before=enrollment.prepare_registration(self.request,self.receipt)
        window=self.root/"window.json"
        now=time.time_ns()
        record={"schema":"pc10-submission-window/1","scope_sha256":enrollment.window_scope(before["draft"]),
                "previous_expires_ns":1,"expires_ns":now+10**12,"authorized_at_ns":now,
                "observations":self.record["observations"]}
        window.write_text(json.dumps(record))
        result=enrollment.prepare_registration(self.request,self.receipt,window_path=window)
        self.assertEqual(result["status"],"REGISTRATION_DRAFT_READY")
        self.assertEqual(result["draft"]["historical_submission_count"],25)
        self.assertEqual(result["draft"]["submission_window_expires_ns"],record["expires_ns"])
        enrollment.read_window(result["draft"],result["draft"]["window_authorization"],"test-sid")
        self.p["historical_submission_count"]=26
        self.request.write_text(json.dumps(self.p))
        bad=enrollment.prepare_registration(self.request,self.receipt,window_path=window)
        self.assertIn("WINDOW_EVIDENCE_INVALID",{b["code"] for b in bad["blockers"]})
        self.assertEqual(bad["draft"]["submission_window_expires_ns"],1)

    def test_adoption_materialize_to_original_registration_and_window(self):
        # Controlled fixture evidence only. Windows ACL/admin and vendor
        # resource ownership are deliberately mocked, not field acceptance.
        from server import pc10_adoption as adoption
        frozen = copy.deepcopy(self.p["clock_contract"])
        self.p["clock_contract"].update(case_id=None, history=None)
        self.p["production"]["case_id"] = None
        self.p["submission_window_expires_ns"] = 1
        self.p["historical_submission_count"] = 25
        self.request.write_text(json.dumps(self.p))
        original = self.request.read_bytes()
        clock_file = self.root / "original-clock-contract.json"
        clock_file.write_text(json.dumps(frozen))
        decision_path = self.root / "admin-decision.json"
        decision = dict(schema="pc10-adoption-decision/1",
                        request_sha256=policy.sha_file(self.request),
                        host=self.record["host"], administrator_sid="test-sid",
                        resource_id=self.record["resource_id"], roots=self.record["roots"],
                        disposition="EXCLUSIVE_ADMITTED",
                        observations=self.record["observations"],
                        allocation={k: self.record["enrollment_binding"][k]
                                    for k in enrollment.BINDINGS},
                        original_inventory=self.record["enrollment_binding"]["original_inventory"],
                        clock_contract_ref={"path": str(clock_file),
                                            "sha256": policy.sha_file(clock_file)})
        decision_path.write_text(json.dumps(decision))
        target = self.root / "materialized.json"
        with patch.object(adoption, "windows_admin", return_value={"sid": "test-sid"}), \
             patch.object(adoption, "canonical", side_effect=lambda path, *args: Path(path)), \
             patch.object(adoption, "protected", side_effect=lambda path, sid: Path(path)), \
             patch.dict("os.environ", {"PAPER2SIMU_REQUIRE_A04_GATE": "0"}):
            r = adoption.materialize(self.request, decision_path, target)
            self.assertEqual(r["status"], "RESOURCE_RECEIPT_MATERIALIZED")
            self.assertFalse(r["native_execution_authorized"])
            retained = target.read_bytes()
            with self.assertRaises(FileExistsError):
                adoption.materialize(self.request, decision_path, target)
            self.assertEqual(target.read_bytes(), retained)
            partial = adoption.plan(self.request, target)
            self.assertEqual({b["field"] for b in partial["blockers"]},
                             {"submission_window_expires_ns"})
            request = partial["management_window_request"]
            self.assertEqual(request["status"], "REQUEST_ONLY_NOT_AUTHORIZATION")
            self.assertIsNone(request["expires_ns"])
            self.assertIsNone(request["authorized_at_ns"])
            self.assertEqual(partial["draft"]["clock_contract"], frozen)
            self.assertEqual(partial["draft"]["historical_submission_count"], 25)
            window = self.root / "actual-window.json"
            now = time.time_ns()
            window.write_text(json.dumps(dict(schema="pc10-submission-window/1",
                scope_sha256=request["scope_sha256"], previous_expires_ns=1,
                expires_ns=now+10**12, authorized_at_ns=now,
                observations=self.record["observations"])))
            ready = adoption.plan(self.request, target, window)
            self.assertEqual(ready["status"], "REGISTRATION_DRAFT_READY")
            self.assertEqual(ready["draft"]["historical_submission_count"], 25)
            self.assertEqual(ready["draft"]["clock_contract"], frozen)
            self.assertFalse(ready["native_execution_authorized"])
            self.assertFalse(Path(ready["draft"]["production_clock"]).exists())
            self.assertFalse(Path(ready["draft"]["coordination_db"]).exists())
            self.assertEqual(self.request.read_bytes(), original)

    def test_combined_migration_does_not_create_state(self):
        # Cross-product regression for prior first-error behavior; all four
        # independent conditions are retained instead of short-circuiting.
        from itertools import product
        original=copy.deepcopy(self.p)
        for stale,missing,expired,wrong_mode in product((False,True),repeat=4):
            p=copy.deepcopy(original)
            if stale:
                p.update(worker_python="old",worker_python_sha256="c"*64,source_sha256="d"*64)
            if missing:
                p["clock_contract"]["history"]=None
            if expired:
                p["submission_window_expires_ns"]=1
            if wrong_mode:
                p["enrollment"]="RESTORE"
            self.request.write_text(json.dumps(p))
            before=self.request.read_bytes()
            result=enrollment.prepare_registration(self.request)
            self.assertEqual(result["status"],"REGISTRATION_DRAFT_BLOCKED")
            fields={b["field"] for b in result["blockers"]}
            self.assertIn("resource_receipt",fields)
            self.assertIn("enrollment",fields)
            self.assertEqual("clock_contract.history" in fields,missing)
            self.assertEqual("submission_window_expires_ns" in fields,expired)
            self.assertEqual(self.request.read_bytes(),before)
            self.assertFalse((self.root/"clock.sqlite").exists())
            self.assertFalse((self.root/"coordinator.sqlite").exists())

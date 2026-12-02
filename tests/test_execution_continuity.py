import asyncio
import os
from unittest.mock import patch
import tempfile
import unittest
from pathlib import Path
from server.execution_continuity import plan_continuity
from server.native_first import plan_route
from scripts.worker_preflight import probe

H="a"*64

def baseline(solver="comsol", operation="build"):
    return dict(execution_profile="BASELINE_SINGLE_WRITER",execution_mode="UNATTENDED",
                profile_authorization="VERIFIED",strict_required=False,strict_runtime=False,
                writer="SINGLE_EXECUTOR",writer_isolation="VERIFIED_SINGLE_WRITER",
                human_hold=False,task_open=True,resource_admission="VERIFIED",
                original_job_state="VERIFIED_IDLE",independent_veto=False,
                review_requirement="ADVISORY",independent_review="NOT_RUN",
                reviewer_service_state="UNAVAILABLE",human_window="UNAVAILABLE",
                solver=solver,operation=operation,clock_phase="OPEN",remaining_seconds=100,
                budget_mode="WALL_CLOCK",require_hard_deadline=False,
                routes={solver+"_mcp":{"state":"VERIFIED","evidence_sha256":H,
                          "operations":["build","inspect","readback","solve","replay"]}})

class ContinuityTests(unittest.TestCase):
    def test_existing_routes_without_fixture_reviewers(self):
        for solver in ("comsol","fluent"):
            for operation in ("build","solve","readback"):
                with self.subTest(solver=solver,operation=operation):
                    r=plan_continuity(baseline(solver,operation))
                    self.assertEqual(r["status"],"CANDIDATE")
                    self.assertEqual(r["route"],solver+"_mcp")
                    self.assertEqual(r["review_status"],"ADVISORY_OR_NOT_RUN")
                    self.assertFalse(r["native_execution_authorized"])
                    self.assertFalse(r["execution_performed"])
    def test_preparation_is_not_solve(self):
        q=baseline()
        q.update(budget_mode="NATIVE_SOLVE_TIME",require_hard_deadline=True,
                 clock_phase="UNKNOWN",remaining_seconds=None)
        self.assertEqual(plan_continuity(q)["status"],"CANDIDATE")
        q["operation"]="solve"
        self.assertEqual(plan_continuity(q)["reason"],"CASE_CLOCK_NOT_OPEN")
        q.update(clock_phase="OPEN",remaining_seconds=14400)
        self.assertEqual(plan_continuity(q)["status"],"BLOCKED")
        self.assertIn("NATIVE_SOLVE_CLOCK_UNVERIFIED",[x["reason"] for x in plan_continuity(q)["rejections"]])
        q["routes"]["comsol_mcp"].update(native_solve_clock="VERIFIED_PERSISTENT_PHASE_STOP")
        self.assertIn("HARD_DEADLINE_UNVERIFIED",[x["reason"] for x in plan_continuity(q)["rejections"]])
    def test_no_downgrade_or_lost_job(self):
        for k,v in (("strict_required",True),("strict_required",None),("strict_runtime",True),
                    ("profile_authorization","UNKNOWN"),("resource_admission","BLOCKED"),
                    ("original_job_state","UNKNOWN"),("original_job_state","RUNNING"),
                    ("human_hold",True),("independent_veto",True),("independent_veto",None),
                    ("writer_isolation","UNKNOWN"),("task_open",False)):
            q=baseline();q[k]=v
            with self.subTest(k=k,v=v):
                self.assertEqual(plan_continuity(q)["status"],"BLOCKED")
                self.assertEqual(plan_route(q)["status"],"BLOCKED")
    def test_required_review_and_manual_mode(self):
        q=baseline();q["review_requirement"]="INDEPENDENT_REQUIRED"
        self.assertEqual(plan_continuity(q)["reason"],"INDEPENDENT_REVIEW_MISSING")
        self.assertEqual(plan_route(q)["status"],"BLOCKED")
        q["independent_review"]="VERIFIED";q["execution_mode"]="HUMAN_REQUIRED"
        self.assertEqual(plan_continuity(q)["reason"],"MANDATORY_HUMAN_REVIEW_MISSING")
        q["human_review"]="VERIFIED"
        self.assertEqual(plan_continuity(q)["status"],"CANDIDATE")
    def test_strict_remains_strict(self):
        q=baseline();q.update(execution_profile="STRICT_MULTI_AGENT",writer="A04",
                              strict_required=True,strict_runtime=True,strict_admission="UNKNOWN")
        self.assertEqual(plan_continuity(q)["reason"],"STRICT_ADMISSION_UNVERIFIED")
        q["strict_admission"]="VERIFIED"
        self.assertEqual(plan_continuity(q)["reason"],"INDEPENDENT_REVIEW_MISSING")
        q["independent_review"]="VERIFIED"
        self.assertEqual(plan_continuity(q)["status"],"CANDIDATE")
    def test_blocked_native_solve_becomes_candidate_only_after_all_evidence(self):
        q = baseline(operation="solve")
        q.update(resource_admission="UNKNOWN", original_job_state="UNKNOWN",
                 budget_mode="NATIVE_SOLVE_TIME", require_hard_deadline=True,
                 clock_phase="UNKNOWN", remaining_seconds=None)
        self.assertEqual(plan_continuity(q)["reason"], "ORIGINAL_JOB_UNRESOLVED")
        q["original_job_state"] = "VERIFIED_TERMINAL_RELEASED"
        self.assertEqual(plan_continuity(q)["reason"], "RESOURCE_ADMISSION_UNRESOLVED")
        q["resource_admission"] = "VERIFIED"
        self.assertEqual(plan_continuity(q)["reason"], "CASE_CLOCK_NOT_OPEN")
        q.update(clock_phase="OPEN", remaining_seconds=14400)
        route = q["routes"]["comsol_mcp"]
        route["native_solve_clock"] = "VERIFIED_PERSISTENT_PHASE_STOP"
        self.assertEqual(plan_continuity(q)["status"], "BLOCKED")
        route["hard_deadline"] = "VERIFIED_ISOLATED"
        result = plan_continuity(q)
        self.assertEqual(result["status"], "CANDIDATE")
        self.assertEqual(result["route"], "comsol_mcp")
        self.assertFalse(result["native_execution_authorized"])
        self.assertFalse(result["execution_performed"])
        self.assertEqual(q["remaining_seconds"], 14400)
        q["independent_veto"] = True
        self.assertEqual(plan_continuity(q)["status"], "BLOCKED")

    def test_no_cross_route_or_old_success(self):
        q=baseline();q["routes"]["comsol_mcp"]["state"]="UNKNOWN"
        self.assertEqual(plan_continuity(q)["status"],"BLOCKED")
        q=baseline();q["routes"]["comsol_mcp"]["operations"]=["inspect"]
        self.assertEqual(plan_continuity(q)["status"],"BLOCKED")
    def test_existing_runtime_call_remains_available_without_reviewer_service(self):
        # The actual existing Runtime.call path, with a controlled fake
        # native callback and a dedicated temporary resource. No vendor solve.
        from server.runtime import Runtime
        with tempfile.TemporaryDirectory() as d:
            root=Path(d).resolve()
            env={"COMSOL_TOOL_ROLE":"operator","PAPER2SIMU_REQUIRE_A04_GATE":"0",
                 "PAPER2SIMU_COORDINATION_DB":"","PAPER2SIMU_RESOURCE_ID":"",
                 "PAPER2SIMU_RECONCILIATION_TRUST":"","PAPER2SIMU_LEGACY_ISOLATED_MIGRATION":"0"}
            with patch.dict(os.environ,env):
                rt=Runtime(output_root=root)
                try:
                    q=baseline()
                    self.assertEqual(plan_continuity(q)["status"],"CANDIDATE")
                    observations=[]
                    def operation():
                        observations.append("called")
                        return {"success":True,"readback":"mocked native result"}
                    self.assertEqual(asyncio.run(rt.call(operation))["readback"],"mocked native result")
                    self.assertEqual(observations,["called"])
                    self.assertFalse(rt.queue_status()["strict_a04_gate_enabled"])
                    # Strict runtime remains enforced independently of the
                    # candidate planner's declarations.
                    rt.require_a04_gate=True
                    self.assertEqual(asyncio.run(rt.call(operation))["error"],"A04_SCOPED_ENDPOINT_REQUIRED")
                    self.assertEqual(observations,["called"])
                    self.assertTrue(rt.queue_status()["strict_a04_gate_enabled"])
                    self.assertEqual(rt.submit_study(None,None,require_hard_deadline=True)["error"],
                                     "A04_SCOPED_ENDPOINT_REQUIRED")
                    rt.require_a04_gate=False
                    self.assertEqual(rt.submit_study(None,None,require_hard_deadline=True)["error"],
                                     "HARD_DEADLINE_UNSUPPORTED")
                finally:
                    rt.executor.shutdown()
    def test_status_config_error_does_not_evaluate_ordinary_admission(self):
        from server.runtime import Runtime
        env={"COMSOL_TOOL_ROLE":"operator","PAPER2SIMU_REQUIRE_A04_GATE":"0",
             "PAPER2SIMU_COORDINATION_DB":"","PAPER2SIMU_RESOURCE_ID":"",
             "PAPER2SIMU_RECONCILIATION_TRUST":"","PAPER2SIMU_LEGACY_ISOLATED_MIGRATION":"0"}
        with tempfile.TemporaryDirectory() as d, patch.dict(os.environ,env):
            rt=Runtime(output_root=Path(d).resolve())
            try:
                info=rt.queue_status()["coordination_configuration"]
                self.assertEqual(info["ordinary_state"],"UNCONFIGURED_OPTIONAL")
                self.assertEqual(info["isolated_state"],"REQUIRED_MISSING")
                result=rt.isolated_status(operation_id="old-operation")
                self.assertEqual(result["error"],"COORDINATION_CONFIGURATION_REQUIRED")
                self.assertEqual(result["failure_scope"],"COORDINATED_STATUS_LOOKUP")
                self.assertEqual(result["write_admission"],"NOT_EVALUATED")
                self.assertEqual(result["resource_occupancy"],"UNKNOWN")
                self.assertFalse(result["native_execution_attempted"])
                self.assertEqual(asyncio.run(rt.call(lambda:{"success":True})),{"success":True})
            finally:rt.executor.shutdown()

    def test_partial_configuration_blocks_real_native_callback(self):
        from server.runtime import Runtime
        env={"COMSOL_TOOL_ROLE":"operator","PAPER2SIMU_REQUIRE_A04_GATE":"0",
             "PAPER2SIMU_COORDINATION_DB":"","PAPER2SIMU_RESOURCE_ID":"original-resource",
             "PAPER2SIMU_RECONCILIATION_TRUST":"","PAPER2SIMU_LEGACY_ISOLATED_MIGRATION":"0"}
        with tempfile.TemporaryDirectory() as d, patch.dict(os.environ,env):
            rt=Runtime(output_root=Path(d).resolve())
            calls=[]
            try:
                self.assertEqual(rt.queue_status()["coordination_configuration"]["ordinary_state"],"REQUIRED_MISSING")
                result=asyncio.run(rt.call(lambda:calls.append("native")))
                self.assertEqual(result["error"],"COORDINATION_CONFIGURATION_REQUIRED")
                self.assertEqual(result["failure_scope"],"ORDINARY_NATIVE_ADMISSION")
                self.assertEqual(result["write_admission"],"DENIED")
                self.assertEqual(result["resource_occupancy"],"UNKNOWN")
                self.assertFalse(result["native_execution_attempted"])
                self.assertEqual(calls,[])
                self.assertEqual(rt.resource_id,"original-resource")
            finally:rt.executor.shutdown()

    def test_preflight_missing_path_reports_actual_error_not_model_access(self):
        with tempfile.TemporaryDirectory() as t:
            p=Path(t).resolve()/"missing"
            out=probe([str(p)])
            self.assertEqual(out["status"],"DIAGNOSTIC_BLOCKED")
            self.assertTrue(any(not x["ok"] and x["check"]==str(p)+":lstat" for x in out["checks"]))
            self.assertEqual(out["model_access"],"NOT_RUN")
            self.assertFalse(out["native_execution_authorized"])

if __name__=="__main__":unittest.main()

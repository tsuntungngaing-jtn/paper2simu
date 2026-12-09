import copy
import unittest
from server.native_first import plan_route, matching_history

H = "a" * 64
def cap(*ops, hard=True):
    return {"state": "VERIFIED", "evidence_sha256": H, "operations": list(ops),
            "hard_deadline": "VERIFIED_ISOLATED" if hard else "UNKNOWN"}

def request(solver="fluent", operation="solve"):
    return {"solver": solver, "operation": operation, "writer": "A04",
            "original_job_state": "VERIFIED_IDLE", "independent_veto": False,
            "clock_phase": "OPEN", "remaining_seconds": 100,
            "require_hard_deadline": True, "routes": {}}

class NativeFirstTests(unittest.TestCase):
    def test_ua_contract_needs_strict_route_and_multiple_independent_ai_reviews(self):
        from server.execution_continuity import plan_continuity
        r = request()
        r.update(ua_contract="UA-20261208", interaction_mode="AI_ONLY",
                 execution_profile="STRICT_MULTI_AGENT", strict_required=True,
                 strict_runtime=True, strict_admission="VERIFIED",
                 profile_authorization="VERIFIED", task_open=True, human_hold=False,
                 resource_admission="VERIFIED", execution_mode="UNATTENDED",
                 review_requirement="INDEPENDENT_REQUIRED", independent_review="VERIFIED",
                 independent_ai_reviewers=["reviewer-a", "reviewer-b"])
        r["routes"] = {"fluent_journal_batch":cap("solve")}
        for planner in (plan_route, plan_continuity):
            self.assertEqual(planner(r)["status"], "CANDIDATE")
            self.assertFalse(planner(r)["native_execution_authorized"])
            for updates, reason in (
                ({"execution_profile":"BASELINE_SINGLE_WRITER"}, "UA_STRICT_MULTI_AGENT_REQUIRED"),
                ({"independent_ai_reviewers":["same", "same"]}, "UA_MULTIPLE_AI_REVIEWS_UNVERIFIED"),
                ({"independent_ai_reviewers":["single"]}, "UA_MULTIPLE_AI_REVIEWS_UNVERIFIED"),
                ({"strict_admission":"UNKNOWN"}, "UA_STRICT_SCOPE_UNVERIFIED"),
                ({"interaction_mode":None}, "UA_INTERACTION_MODE_UNRESOLVED"),
            ):
                self.assertEqual(planner(dict(r, **updates))["reason"], reason)
            self.assertEqual(planner(dict(r, interaction_mode="HUMAN_PARTICIPATES"))["status"], "CANDIDATE")

    def test_native_precedence(self):
        for solver, native in [("fluent","fluent_journal_batch"), ("comsol","comsol_batch")]:
            r = request(solver)
            r["routes"] = {native:cap("solve"), solver+"_mcp":cap("solve")}
            out = plan_route(r)
            self.assertEqual(out["route"], native)
            self.assertFalse(out["native_execution_authorized"])
            self.assertFalse(out["execution_performed"])
            self.assertEqual(out["scientific_status"], "NOT_RUN")

    def test_mcp_fallback_and_deadline(self):
        r = request()
        r["routes"] = {"fluent_journal_batch":cap("solve",hard=False), "fluent_mcp":cap("solve")}
        self.assertEqual(plan_route(r)["reason"], "MCP_FALLBACK")
        r["routes"]["fluent_mcp"]["hard_deadline"] = "UNKNOWN"
        self.assertEqual(plan_route(r)["status"], "BLOCKED")

    def test_fail_closed(self):
        r = request()
        r["routes"] = {"fluent_journal_batch":cap("solve")}
        for key, value in [("original_job_state","UNKNOWN"),("original_job_state","RUNNING"),
                           ("independent_veto",True),("independent_veto",None),
                           ("writer","A00"),("clock_phase","EXIT"),("remaining_seconds",0),
                           ("remaining_seconds",float("nan")),("require_hard_deadline",None)]:
            p = dict(r, **{key:value})
            self.assertEqual(plan_route(p)["status"], "BLOCKED", key)

    def test_switch(self):
        r = request()
        r["routes"] = {"fluent_journal_batch":cap("solve"),"fluent_mcp":cap("solve")}
        r["previous_route"] = "fluent_journal_batch"
        self.assertEqual(plan_route(r)["reason"], "ROUTE_SWITCH_REVIEW_REQUIRED")
        r["switch_review"] = "VERIFIED"
        self.assertEqual(plan_route(r)["route"], "fluent_mcp")

    def test_history_and_fresh_replay(self):
        h = {k:H for k in ("input_sha256","recipe_sha256","solution_sha256","extraction_sha256")}
        h["solver_build"] = "observed build"
        r = request(operation="readback")
        r.update(allow_reuse=True, expected_history=h, observed_history=copy.deepcopy(h))
        r["routes"] = {"fluent_saved_solution":cap("readback"),"fluent_pyfluent":cap("readback","replay")}
        self.assertEqual(plan_route(r)["route"], "fluent_saved_solution")
        r["observed_history"]["solution_sha256"] = "b"*64
        self.assertFalse(matching_history(h,r["observed_history"]))
        self.assertEqual(plan_route(r)["route"], "fluent_pyfluent")
        r["operation"] = "replay"
        self.assertEqual(plan_route(r)["route"], "fluent_pyfluent")

    def test_no_cross_solver_or_unverified_route(self):
        r = request()
        r["routes"] = {"comsol_batch":cap("solve")}
        with self.assertRaises(ValueError):
            plan_route(r)
        r["routes"] = {"fluent_journal_batch":{"state":"VERIFIED","operations":["solve"]}}
        self.assertEqual(plan_route(r)["status"], "BLOCKED")

import copy
import unittest
from server.native_first import plan_route, matching_history

H = "a" * 64
def cap(*ops, hard=True, route="fluent_journal_batch"):
    return {"route":route, "launch_sha256":H,
            "stop_receipt":dict(route=route,launch_sha256=H,workload="ACTIVE_SOLVE",evidence_sha256=H),
            "state": "VERIFIED", "evidence_sha256": H, "operations": list(ops),
            "hard_deadline": "VERIFIED_ISOLATED" if hard else "UNKNOWN"}

def request(solver="fluent", operation="solve"):
    return {"solver": solver, "operation": operation, "writer": "A04",
            "original_job_state": "VERIFIED_IDLE", "independent_veto": False,
            "clock_phase": "OPEN", "remaining_seconds": 100,
            "require_hard_deadline": True, "routes": {}}

class NativeFirstTests(unittest.TestCase):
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
        r["routes"] = {"fluent_journal_batch":cap("solve",hard=False), "fluent_mcp":cap("solve",route="fluent_mcp")}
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

    def test_stop_is_not_portable(self):
        route = "fluent_pyfluent"
        r = request()
        c = cap("solve","build",route=route)
        r["routes"] = {route:c}
        self.assertEqual(plan_route(r)["launch_sha256"],H)
        for change in (dict(route="fluent_journal_batch"),dict(launch_sha256="b"*64),
                       dict(workload="EMPTY_SESSION"),dict(evidence_sha256=None)):
            c["stop_receipt"].update(change)
            self.assertEqual(plan_route(r)["status"],"BLOCKED")
            self.assertEqual(plan_route(dict(r,operation="build"))["status"],"CANDIDATE")
            c["stop_receipt"] = cap(route=route)["stop_receipt"]

    def test_switch(self):
        r = request()
        r["routes"] = {"fluent_journal_batch":cap("solve"),"fluent_mcp":cap("solve",route="fluent_mcp")}
        r["previous_route"] = "fluent_journal_batch"
        self.assertEqual(plan_route(r)["reason"], "ROUTE_SWITCH_REVIEW_REQUIRED")
        r["switch_review"] = "VERIFIED"
        self.assertEqual(plan_route(r)["route"], "fluent_mcp")

    def test_history_and_fresh_replay(self):
        h = {k:H for k in ("input_sha256","recipe_sha256","solution_sha256","extraction_sha256")}
        h["solver_build"] = "observed build"
        r = request(operation="readback")
        r.update(allow_reuse=True, expected_history=h, observed_history=copy.deepcopy(h))
        r["routes"] = {"fluent_saved_solution":cap("readback"),"fluent_pyfluent":cap("readback","replay",route="fluent_pyfluent")}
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

class EditableJavaTests(unittest.TestCase):
    def test_official_api_before_mph_and_mcp(self):
        q = request("comsol", "build")
        q["require_editable_mph"] = True
        ok = dict(cap("build"), editable_tree_sha256=H)
        java = dict(ok, host_binding_sha256=H)
        q["routes"] = dict(comsol_java_api=java, comsol_java_mph=ok, comsol_mcp=ok)
        result = plan_route(q)
        self.assertEqual(result["route"], "comsol_java_api")
        self.assertFalse(result["native_execution_authorized"])
        self.assertFalse(result["execution_performed"])
        del java["host_binding_sha256"]
        self.assertEqual(plan_route(q)["route"], "comsol_java_mph")
        del q["routes"]["comsol_java_mph"]
        self.assertEqual(plan_route(q)["route"], "comsol_mcp")
        del ok["editable_tree_sha256"]
        self.assertEqual(plan_route(q)["status"], "BLOCKED")

    def test_no_implicit_solve_or_profile_switch(self):
        q = request("comsol")
        q["routes"]["comsol_java_api"] = dict(cap("solve"), host_binding_sha256=H)
        self.assertEqual(plan_route(q)["status"], "BLOCKED")
        q.update(operation="build", independent_veto=True)
        self.assertEqual(plan_route(q)["reason"], "VETO_OR_UNKNOWN")
        with self.assertRaises(ValueError):
            plan_route(dict(request(), require_editable_mph=True))

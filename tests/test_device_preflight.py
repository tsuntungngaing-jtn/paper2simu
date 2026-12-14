"""MOCK. No vendor imports or live endpoints."""
import unittest
from server.solver_router import route_plan
from server.native_first import plan_route
from server.device_preflight import project


def request():
    cap = dict(state="VERIFIED", evidence_sha256="a"*64, operations=["solve"])
    return dict(solver="comsol", operation="solve", writer="A04", task_open=True,
                execution_profile="STRICT_MULTI_AGENT", execution_mode="SUPERVISED",
                human_hold=False, profile_authorization="VERIFIED", strict_admission="VERIFIED",
                review_requirement="INDEPENDENT_REQUIRED", independent_review="VERIFIED",
                resource_admission="VERIFIED", original_job_state="VERIFIED_NOT_SUBMITTED",
                independent_veto=False, clock_phase="OPEN", remaining_seconds=10,
                require_hard_deadline=False, routes=dict(comsol_batch=None, comsol_mcp=cap))


def observation():
    return dict(device="MOCK", pending_ids=[str(i) for i in range(21)], evidence_ref="MOCK",
                solver_state="SOLVER_NOT_STARTED", submission_state="VERIFIED_NOT_SUBMITTED",
                request=request())


class Offline(unittest.TestCase):
    def test_select(self):
        servers = [dict(id=k, solver="comsol", available=True,
                        tools=["comsol_doctor","comsol_status","model_create"]) for k in ("a","b")]
        r = dict(task="build", servers=servers, preferred_solver="comsol")
        self.assertEqual(route_plan(r)["status"],"BLOCKED_AMBIGUOUS_MCP_ROUTE")
        chosen = route_plan(dict(r,server_id="b"))
        self.assertEqual(chosen["server_id"],"b")
        self.assertFalse(chosen["connection_verified"])
        self.assertIn("existing scoped",str(chosen["next_actions"]))
        servers[1]["available"] = False
        self.assertEqual(route_plan(dict(r,server_id="b"))["status"],"BLOCKED_NO_MCP_SERVER")

    def test_bad_optional_route(self):
        r = request()
        out = plan_route(r)
        self.assertEqual(out["reason"],"MCP_FALLBACK")
        self.assertIn({"route":"comsol_batch","reason":"INVALID_CAPABILITY_RECORD"},out["rejections"])
        for key,value in (("require_hard_deadline",True),("independent_veto",True),
                          ("previous_route","comsol_batch"),("remaining_seconds",0)):
            self.assertEqual(plan_route(dict(r,**{key:value}))["status"],"BLOCKED")

    def test_backlog(self):
        for kind,state in [("unknown","LICENSE_UNVERIFIED"),
                           ("suspect_configuration","LICENSE_CONFIGURATION_SUSPECT"),
                           ("native_denial","LICENSE_DENIED"),
                           ("commercial_entitlement","LICENSE_VERIFIED")]:
            r = dict(observation(),license_observation=kind,native_error_ref="MOCK")
            out = project(r)
            self.assertEqual(project(r),out)
            self.assertEqual(out["license_state"],state)
            self.assertEqual(len(out["pending"]),21)
            self.assertTrue(all(i["scientific_status"]=="NOT_RUN" for i in out["pending"]))
            self.assertEqual((out["submission_delta"],out["scientific_failure_delta"]),(0,0))
            self.assertFalse(out["native_execution_authorized"])
            self.assertEqual(out["next_action"]=="RECHECK_LIVE_ADMISSION",kind=="commercial_entitlement")

    def test_scope(self):
        r = dict(observation(),license_observation="commercial_entitlement")
        r["request"]["resource_admission"]="UNKNOWN"
        self.assertIn("RESOURCE_ADMISSION_UNRESOLVED",project(r)["device_blockers"])
        r.update(solver_state="SOLVER_START_FAILED",native_error_ref="MOCK")
        self.assertIn("SOLVER_START_FAILED",project(r)["device_blockers"])

    def test_no_synthetic_failures(self):
        for fields in (dict(submission_state="UNKNOWN"),dict(solver_state="SOLVER_START_FAILED"),
                       dict(license_observation="native_denial"),dict(pending_ids=["a","a"]),
                       dict(evidence_ref="")):
            with self.assertRaises(ValueError):
                project(dict(observation(),**fields))

    def test_provider_instructions(self):
        from pathlib import Path
        src = (Path(__file__).resolve().parents[1] / "server/main.py").read_text()
        self.assertIn("MCP-only COMSOL automation for this provider and its sessions",src)
        self.assertIn("Never switch providers to evade",src)
        self.assertIn("For this provider invoke MPh/Java API only through MCP tools",src)

    def test_no_false_license_claim(self):
        r = observation()
        r.update(doctor_success=True, code_execution_enabled=True)
        self.assertEqual(project(r)["license_state"],"LICENSE_UNVERIFIED")
        with self.assertRaises(ValueError):
            project(dict(r,license_observation="native_denial",native_error_ref=True))

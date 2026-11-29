"""Synthetic fault injection only; no native solver or actual Codex calls."""
import unittest
import json
import tempfile
from types import SimpleNamespace
from unittest.mock import Mock, patch
from server import round10_native as native
from server import round10_workflow as w
from server.optimization_contract import evaluate
from server.review_authority import ReviewAuthority, content_digest

def authority(plan=None, index=None):
    return ReviewAuthority(content_digest(plan or {}), content_digest(index or {}),
                           lambda kind, payload: True)

def fixture_host(invoke,lookup=lambda binding: None):
    from server.host_enrollment import EnrolledHost
    import time
    e=dict(host_id="fixture",provider_id="provider",provider_instance="instance",
           deployment_receipt_id="deployment",acl_receipt_id="acl",roles=["A01"],
           native_writes=False,provider_acl="READ_ONLY_ENFORCED",expires_at=time.time()+3600)
    def wrap(binding):
        value=invoke(binding)
        r=json.loads(value)
        r.update(actual_identity=dict(provider_id="provider",provider_instance="instance",
                 worker_id="real-worker",thread_id="real-thread",call_id=r["call_id"]),
                 enrollment_sha256=content_digest(e))
        return json.dumps(r).encode()
    return EnrolledHost(e,wrap,lookup)

class Round10(unittest.TestCase):
    def test_routes_never_claim_native_validation(self):
        rt=SimpleNamespace(runtime_id="test", isolated_enabled=False, executor_id=None)
        self.assertEqual(native.isolated_capabilities(rt)["state"],"BLOCKED_OPERATOR_OPT_IN")
        rt.isolated_enabled=True
        rt.executor_id="executor"
        with patch.object(native.isolated_batch,"platform_check"), patch.object(native.isolated_batch,"batch_executable",return_value="fake"):
            r=native.isolated_capabilities(rt)
        self.assertEqual(r["state"],"PLATFORM_PREFLIGHT_ONLY")
        self.assertFalse(r["native_execution_authorized"])
        self.assertEqual(r["deadline_enforcement"],"UNKNOWN")

    def test_intent_precedes_host_and_duplicate_never_calls(self):
        plan={"task_id":"task","work_nodes":[{"id":"read","owner_role":"A01","operation_scope":"read_only"}]}
        e=dict(event="dispatch_intent",task_id="task",node_id="read",revision_binding="r1",
               resource_domain="local",dispatch_id="d",worker_id="w",thread_id="t",
               plan_sha256=content_digest(plan),role="A01",operation_id="op")
        temp=tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        ctx={"authority":authority(plan,{}),"approved_index":{},"root":temp.name}
        order=[]
        tx=Mock()
        tx.append.side_effect=lambda *a,**k: (order.append("intent") or {"status":"RECORDED"})
        host=fixture_host(lambda b: (
            order.append("host") or json.dumps({"host_binding":b,"call_id":"call",
                                               "receipt_id":"reply"}).encode()))
        e.update(host_id=host.host_id,host_enrollment_sha256=content_digest(host.enrollment))
        self.assertEqual(w.dispatch_once(tx,plan,e,host=host,append_context=ctx)["status"],
                         "HOST_REPLY_REQUIRES_STAGING_AND_REVIEW")
        self.assertEqual(order,["intent","host"])
        from pathlib import Path
        self.assertEqual(len(list(Path(temp.name).glob("staged-*.json"))),1)
        tx.append.side_effect=None
        tx.append.return_value={"status":"ALREADY_RECORDED"}
        self.assertEqual(w.dispatch_once(tx,plan,e,host=host,append_context=ctx)["status"],
                         "RECONCILE_ORIGINAL_INTENT")
        self.assertEqual(order,["intent","host"])
        tx.append.return_value={"status":"RECORDED"}
        lost=Mock(side_effect=OSError("lost reply"))
        host=fixture_host(lost)
        e.update(host_id=host.host_id,host_enrollment_sha256=content_digest(host.enrollment))
        self.assertEqual(w.dispatch_once(tx,plan,e,host=host,append_context=ctx)["status"],"OUTCOME_UNKNOWN")
        self.assertEqual(lost.call_count,1)
        plan["work_nodes"][0]["owner_role"]="A04"
        ctx["authority"]=authority(plan,{})
        with self.assertRaises(ValueError):
            w.dispatch_once(tx,plan,e,host=host,append_context=ctx)

    def test_drain_progress_and_stall(self):
        state={"candidates":["a","b"],"journal_sha256":"0","status":"PROPOSED_ONLY"}
        def execute(node,before):
            state["candidates"]=state["candidates"][1:]
            state["journal_sha256"]=node
            return {"status":"RECORDED"}
        r=w.drain_ready(lambda:dict(state),execute)
        self.assertEqual(r["status"],"NO_READY_NODES")
        self.assertEqual([e["node_id"] for e in r["performed"]],["a","b"])
        state["candidates"]=["c"]
        self.assertEqual(w.drain_ready(lambda:dict(state),lambda *a:{"status":"RECORDED"})["status"],
                         "NO_VERIFIED_PROGRESS")

    def test_rereview_never_clears_veto(self):
        with patch.object(w,"evaluate_carry",return_value={"geometry":{"status":"INVALIDATED"},
                "material":{"status":"CANDIDATE_NEW_REVIEW_REQUIRED"}}):
            r=w.rereview_candidates({}, {}, {}, {"geometry":"A03-geometry","material":"A03-material"},
                                    root=None,index={},authority=authority())
        self.assertEqual(r["review_nodes"],["A03-geometry"])
        self.assertFalse(r["veto_cleared"])

    def test_cross_host_deadline_and_unknown_original(self):
        original=dict(task_id="t",case_id="c",resource_domain="solver",operation_id="op",job_id="job",
                      deadline_at_unix=14500,case_started_at_unix=100,input_sha256="a"*64)
        target=dict(original)
        self.assertEqual(w.cross_host_review(original,target,authority=authority())["status"],
                         "BLOCKED_ORIGINAL_UNRESOLVED")
        target["deadline_at_unix"]+=1
        with self.assertRaises(ValueError):
            w.cross_host_review(original,target,authority=authority())
        original.update(native_stop_verified=True,resource_released=True)
        self.assertFalse(w.cross_host_review(original,dict(original),authority=authority())["authorized"])

    def test_optimization_no_gain_and_objective_conflict(self):
        c=dict(objective_type="terminal_time",expression="2*Ts/3+Ti/3",selection="plate",
               unit="K",evaluation_time=30,algorithm="MMA",direction="min",
               reference_objective=308.97,reference_baseline=310.33,
               gain_absolute_tolerance=.5,constraints={"gamma":{"lower":0,"upper":1}})
        r=dict(c,contract_sha256=content_digest(c),objective=310.33,baseline=310.33,
               constraint_values={"gamma":.5},fresh_solution=True,native_terminal=True,
               converged=True,independent_validation=True)
        # Old boolean-only input is no longer eligible for numerical acceptance.
        x=evaluate(c,r,authority=authority())
        self.assertEqual(x["status"],"BLOCKED_OR_INCOMPLETE")
        self.assertFalse(x["reproduction_pass"])
        r["objective"]=308.97
        self.assertEqual(evaluate(c,r,authority=authority())["reason"],"VERIFIED_LINEAGE_REQUIRED")
        r["objective_type"]="time_average"
        with self.assertRaises(ValueError):
            evaluate(c,r,authority=authority())

    def test_trace_wrong_task_rejected(self):
        plan={"task_id":"t"}
        with self.assertRaises(ValueError):
            w.verified_trace([{"event":"artifact_observed","task_id":"wrong"}],
                             root=None,index={},authority=authority(plan,{}),plan=plan)

if __name__=="__main__":
    unittest.main()

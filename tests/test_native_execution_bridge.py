"""Controlled fixtures: no vendor process or actual OS authorization claimed."""
import os
import sqlite3
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch
from server.a04_resource_gate import require_write
from server.coordination import Coordinator, initialize
from server.native_execution_bridge import NativeExecutionBridge, execute_enrolled, execute_ua_enrolled, reconcile_terminal
from server.native_first import plan_route
from server.native_solve_accounting import NS
from server.persistent_native_clock import PersistentNativeClock
from server.review_authority import ReviewAuthority, content_digest
from server.runtime import Runtime
from server import shared_guard

H="a"*64
class FakeTimer:
    def __init__(self,seconds,callback):
        self.seconds=seconds; self.callback=callback; self.armed=False
    def start(self): self.armed=True
    def cancel(self): self.armed=False
    def join(self): pass
    def fire(self):
        if self.armed: self.callback()

class NativeBridgeTests(unittest.TestCase):
    def setUp(self):
        temp=tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root=Path(temp.name).resolve()
        self.out=self.root/"outputs";self.out.mkdir()
        self.c=Coordinator(self.root/"resource.sqlite3","resource")
        initialize(self.c.path,self.c.resource_id,[self.out])
        self.env=patch.dict(os.environ,{"PAPER2SIMU_COORDINATION_DB":str(self.c.path),
             "PAPER2SIMU_RESOURCE_ID":"resource","COMSOL_TOOL_ROLE":"operator","PAPER2SIMU_REQUIRE_A04_GATE":"1",
             "PAPER2SIMU_LEGACY_ISOLATED_MIGRATION":"0","COMSOL_MAX_SUBMISSIONS":"unlimited"},clear=False)
        self.env.start();self.addCleanup(self.env.stop)
        self.runtime=Runtime(output_root=self.out)
        self.addCleanup(self.runtime.executor.shutdown)
        self.now=100*NS
        self.authority=ReviewAuthority(H,H,lambda kind,payload:True)
        st=self.c.path.stat()
        self.identity=content_digest(dict(path=str(self.c.path),device=st.st_dev,inode=st.st_ino,resource_id="resource"))
        self.clock=PersistentNativeClock(self.root/"native-clock.sqlite3",self.authority,now_ns=lambda:self.now)
        self.contract=dict(resource_id="resource",case_id="physical-case",budget_seconds=240,
                           contract_sha256=H,coordinator_identity=self.identity,history=[])
        self.clock.initialize(self.contract)
        self.peer=dict(role="A04",actor_id="executor",session_id="session",endpoint_id="endpoint",
                       os_identity="fixture-os-user",process_id=10,process_created_ns=1)
        self.stopped=[]
        self.bridge=self.new_bridge()
    def new_bridge(self):
        return NativeExecutionBridge(runtime=self.runtime,clock=self.clock,authority=self.authority,
              observe_peer=lambda:dict(self.peer),observe_phase=self.event,
              owned_stop=lambda job,run:self.stopped.append((job,run)),
              verify_terminal=lambda scope,row,run:dict(job_id=row["job_id"],native_run_id=run,
                                                         active_processes=0,evidence_sha256=H),
              now_ns=lambda:self.now,timer_factory=FakeTimer)
    def scope(self,solver="fluent",op="op1"):
        route="fluent_journal_batch" if solver=="fluent" else "comsol_batch"
        return dict(resource_id="resource",case_id="physical-case",operation_id=op,solver=solver,
                    route=route,operation="solve",model_sha256=H,output_root=str(self.out),
                    actor_id="executor",session_id="session",plan_sha256=H,expires_ns=1000*NS,endpoint_id="endpoint")
    def capability(self,scope):
        return dict(route=scope["route"],phase_barrier="VERIFIED",owned_stop="VERIFIED",
                    independent_watchdog="VERIFIED",budget_mode="NATIVE_SOLVE_TIME",evidence_sha256=H)
    def event(self,phase,scope,run):
        return dict(operation_id=scope["operation_id"],native_run_id=run,at_ns=self.now,evidence_sha256=H)
    def test_actual_peer_and_old_endpoint_denied(self):
        scope=self.scope()
        self.peer["role"]="A06"
        with self.assertRaises(PermissionError):
            self.bridge.reserve(scope,native_run_id="run1",capability_receipt=self.capability(scope))
        self.assertEqual(self.c.inspect(),[])
        self.assertEqual(shared_guard.invoke(self.runtime,lambda:None)["error"],"A04_SCOPED_ENDPOINT_REQUIRED")
        self.assertEqual(self.runtime.cancel_job("any")["error"],"A04_SCOPED_ENDPOINT_REQUIRED")
        self.peer["role"]="A04"
        self.runtime.require_a04_gate=False
        with self.assertRaises(PermissionError):
            self.bridge.reserve(scope,native_run_id="run1",capability_receipt=self.capability(scope))
        self.runtime.require_a04_gate=True
        self.peer["role"]="A04"
        scope["expires_ns"]=self.now
        with self.assertRaises(PermissionError):
            require_write(scope=scope,authority=self.authority,observe_peer=lambda:self.peer,now_ns=lambda:self.now)
    def baseline_observation(self, scope):
        return dict(execution_mode="UNATTENDED", execution_profile="BASELINE_SINGLE_WRITER",
                    solver=scope["solver"],operation="solve",writer="SINGLE_EXECUTOR",
                    profile_authorization="VERIFIED",strict_runtime=False,strict_required=False,
                    original_job_state="VERIFIED_IDLE",task_open=True,human_hold=False,
                    independent_veto=False,review_requirement="ADVISORY",resource_admission="VERIFIED",
                    writer_isolation="VERIFIED_SINGLE_WRITER",clock_phase="OPEN",remaining_seconds=240,
                    budget_mode="NATIVE_SOLVE_TIME",require_hard_deadline=True,
                    routes={scope["route"]:dict(state="VERIFIED",operations=["solve"],evidence_sha256=H,
                        native_solve_clock="VERIFIED_PERSISTENT_PHASE_STOP",hard_deadline="VERIFIED_ISOLATED")})

    def test_baseline_grant_is_separate_and_rechecked(self):
        scope=self.scope("comsol")
        obs=self.baseline_observation(scope)
        self.bridge.observe_baseline=lambda scope,peer: dict(obs)
        self.peer["role"]="SINGLE_EXECUTOR"
        def reserve():
            return self.bridge.reserve(scope,native_run_id="run",capability_receipt=self.capability(scope))
        with self.assertRaises(PermissionError):
            reserve()
        self.runtime.require_a04_gate=False
        self.bridge.authority=ReviewAuthority(H,H,lambda kind,payload:kind!="native_baseline_solve_grant")
        with self.assertRaisesRegex(ValueError,"verification rejected"):
            reserve()
        self.assertEqual(self.c.inspect(),[])
        self.bridge.authority=self.authority
        reserve()
        self.bridge.begin_preparation()
        obs["human_hold"]=True
        with self.assertRaisesRegex(PermissionError,"OPERATOR_HOLD"):
            self.bridge.before_native_solve()
        self.assertIsNone(self.bridge._timer)
        self.assertFalse(self.c.get(operation_id="op1")["released"])

    def test_baseline_success_with_controlled_callbacks(self):
        scope=self.scope("comsol")
        scope["route"]="comsol_java_mph"
        self.runtime.require_a04_gate=False
        self.peer["role"]="SINGLE_EXECUTOR"
        self.bridge.observe_baseline=lambda scope,peer: self.baseline_observation(scope)
        def prepare(): self.now+=20*NS
        def solve(): self.now+=40*NS
        def save(): self.now+=30*NS
        adapter=SimpleNamespace(route=scope["route"],prepare_held=prepare,solve_once=solve,save_and_close=save)
        result=execute_enrolled(self.bridge,scope,native_run_id="baseline-run",
                                capability_receipt=self.capability(scope),adapter=adapter)
        self.assertFalse(result["resource_retained"])
        self.assertEqual(result["verified_elapsed_ns"],40*NS)
        self.assertEqual(result["remaining_settled_ns"],200*NS)
        self.assertTrue(self.c.get(operation_id="op1")["released"])

    def test_both_solvers_same_case_budget(self):
        for solver,op,duration in [("fluent","op1",40),("comsol","op2",50)]:
            scope=self.scope(solver,op)
            bridge=self.new_bridge()
            calls=[]
            def prepare():
                calls.append("prepare");self.now+=20*NS
            def solve():
                calls.append("solve");self.now+=duration*NS
            def save():
                calls.append("save");self.now+=30*NS
            adapter=SimpleNamespace(route=scope["route"],prepare_held=prepare,solve_once=solve,save_and_close=save)
            result=execute_enrolled(bridge,scope,native_run_id=op+"-run",capability_receipt=self.capability(scope),adapter=adapter)
            self.assertFalse(result["resource_retained"])
            self.assertEqual(calls,["prepare","solve","save"])
        self.assertEqual(self.clock.status()["verified_elapsed_ns"],90*NS)
        self.assertEqual(self.clock.status()["remaining_settled_ns"],150*NS)
        self.assertTrue(all(row["released"] for row in self.c.inspect()))
    def test_watchdog_and_restart_reconciliation(self):
        scope=self.scope()
        info=self.bridge.reserve(scope,native_run_id="run1",capability_receipt=self.capability(scope))
        self.bridge.begin_preparation()
        self.bridge.before_native_solve()
        self.assertEqual(self.bridge._timer.seconds,240)
        self.bridge._timer.fire()
        self.bridge._timer.fire()
        self.assertEqual(self.stopped,[(info["job_id"],"run1")])
        self.assertFalse(self.c.get(operation_id="op1")["released"])
        self.now+=240*NS
        self.assertFalse(self.clock.status()["can_reserve"])
        with self.assertRaises(ValueError):
            self.new_bridge().reserve(self.scope("comsol","op2"),native_run_id="run2",capability_receipt=self.capability(self.scope("comsol","op2")))
        restarted=PersistentNativeClock(self.clock.path,self.authority,now_ns=lambda:self.now)
        proof=dict(job_id=info["job_id"],native_run_id="run1",active_processes=0,evidence_sha256=H)
        result=reconcile_terminal(runtime=self.runtime,clock=restarted,authority=self.authority,operation_id="op1",
            end_event=self.event("end",scope,"run1"),terminal_event=self.event("terminal",scope,"run1"),proof=proof)
        self.assertEqual(result["remaining_settled_ns"],0)
        self.assertFalse(result["resource_retained"])
    def test_unverified_mode_and_unknown_reservation(self):
        scope=self.scope()
        cap=self.capability(scope);cap["phase_barrier"]="UNKNOWN"
        with self.assertRaises(PermissionError): self.bridge.reserve(scope,native_run_id="run1",capability_receipt=cap)
        self.bridge.reserve(scope,native_run_id="run1",capability_receipt=self.capability(scope))
        self.assertFalse(self.clock.status()["can_reserve"])
        with self.assertRaises(FileExistsError): self.clock.initialize(self.contract)
        with self.assertRaises(ValueError):
            self.c.bind_case("physical-case",self.root/"legacy",dict(started_at_unix=0,deadline_at_unix=100,
                new_work_cutoff_unix=90,solve_limit_seconds=20,stall_seconds=30))
    def test_ua_signed_review_to_controlled_native_execution(self):
        # Actual independent keys and existing signer code, synthetic OS/AI
        # enrollment and vendor adapter; not commercial field acceptance.
        import base64
        from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
        from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat
        from server.autonomous_a04_review import KINDS, review_and_sign, NATIVE_SCHEMA
        from server.review_authority import content_digest
        roles = ("A05", "A07")
        keys = {r:Ed25519PrivateKey.generate() for r in roles}
        self.peer["os_identity"]="S-1-5-21-1004"
        scope=self.scope("comsol")
        cap=dict(self.capability(scope),ua_contract="UA-20261208")
        signed_scope=dict(scope,native_run_id="ua-run",capability_sha256=content_digest(cap),
                          native_peer=dict(self.peer))
        peer=dict(role="A04",worker_id=self.peer["actor_id"],session_id=self.peer["session_id"],
                  endpoint_id=scope["endpoint_id"],sid=self.peer["os_identity"],
                  pid=self.peer["process_id"],birth_ns=self.peer["process_created_ns"])
        policy=dict(schema=NATIVE_SCHEMA,execution_mode="UNATTENDED",human_hold=False,
                    resource_id=scope["resource_id"],endpoint_id=scope["endpoint_id"],
                    case_id=scope["case_id"],plan_sha256=scope["plan_sha256"],output_root=scope["output_root"],
                    a04_peer=peer,reviewer_sids={"A05":"S-1-5-21-1005","A07":"S-1-5-21-1007"},
                    service_sids={"A05":"S-1-5-21-2005","A07":"S-1-5-21-2007"},
                    principals={"A05":"review5","A07":"review7"},expires_ns=scope["expires_ns"],
                    max_grant_ns=200*NS,scopes=[content_digest(signed_scope)])
        trust=dict(resource_id=scope["resource_id"],endpoint_id=scope["endpoint_id"],
                   reviewers={policy["principals"][r]:dict(kind=KINDS[r],public_key=base64.b64encode(
                       keys[r].public_key().public_bytes(Encoding.Raw,PublicFormat.Raw)).decode()) for r in roles})
        calls=[]
        def load(s):
            self.assertEqual(s,signed_scope)
            approvals=[]
            for role in roles:
                reviewer=dict(role=role,worker_id=role,session_id=role,endpoint_id=scope["endpoint_id"],
                              sid=policy["reviewer_sids"][role],pid=50 if role=="A05" else 70,birth_ns=1)
                verdict=dict(decision="ALLOW",scope_sha256=content_digest(s),reason="controlled review",evidence_sha256=[H])
                result=review_and_sign(policy=policy,scope=s,review=verdict,role=role,
                    observe_reviewer=lambda:reviewer,private_key=keys[role],now_ns=lambda:self.now)
                approvals.append(result["approval"])
            calls.append("review")
            return dict(policy=policy,trust=trust,approvals=approvals,receipts={
                "A05":{"receipt_path":"synthetic-a05","receipt_sha256":"5"*64},
                "A07":{"receipt_path":"synthetic-a07","receipt_sha256":"7"*64}})
        # An actual small deterministic calculation and file readback, not
        # merely a timer callback or an installed commercial solver.
        import json
        import hashlib
        model_path=self.out/"synthetic-model.json"
        solution_path=self.out/"synthetic-solution.json"
        model={"k":2.0,"left":100.0,"right":0.0,"cells":4,"length":1.0}
        computed={}
        def prepare():
            calls.append("prepare")
            model_path.write_text(json.dumps(model),encoding="utf-8")
            self.now+=20*NS
        def solve():
            calls.append("solve")
            m=json.loads(model_path.read_text(encoding="utf-8"))
            temperatures=[m["left"]+(m["right"]-m["left"])*i/m["cells"] for i in range(m["cells"]+1)]
            flux=-m["k"]*(temperatures[1]-temperatures[0])/(m["length"]/m["cells"])
            computed.update(temperatures=temperatures,flux=flux)
            self.now+=40*NS
        def save():
            calls.append("save")
            solution_path.write_text(json.dumps(computed),encoding="utf-8")
            self.assertEqual(json.loads(solution_path.read_text(encoding="utf-8")),computed)
        adapter=SimpleNamespace(route=scope["route"],prepare_held=prepare,solve_once=solve,save_and_close=save)
        with self.assertRaises(PermissionError):
            execute_ua_enrolled(self.bridge,scope,native_run_id="ua-run",capability_receipt=cap,adapter=adapter)
        self.assertEqual(self.c.inspect(),[])
        self.bridge.ua_review_bundle=load
        policy["human_hold"]=True
        with self.assertRaises(PermissionError):
            execute_ua_enrolled(self.bridge,scope,native_run_id="ua-run",capability_receipt=cap,adapter=adapter)
        policy["human_hold"]=False
        def duplicate(s):
            bundle=load(s)
            bundle["approvals"]=[bundle["approvals"][0]]*2
            return bundle
        self.bridge.ua_review_bundle=duplicate
        with self.assertRaises(PermissionError):
            execute_ua_enrolled(self.bridge,scope,native_run_id="ua-run",capability_receipt=cap,adapter=adapter)
        self.assertEqual(self.c.inspect(),[])
        self.bridge.ua_review_bundle=load
        self.bridge.authority=ReviewAuthority(H,H,lambda kind,payload:kind!="ua_native_independent_review_record")
        with self.assertRaisesRegex(ValueError,"verification rejected"):
            execute_ua_enrolled(self.bridge,scope,native_run_id="ua-run",capability_receipt=cap,adapter=adapter)
        self.assertEqual(self.c.inspect(),[])
        self.bridge.authority=self.authority
        # Exercise the actual protected-record consumer with controlled ACL
        # observations and real audit files created by the signer path.
        from server.ua_native_review import ProtectedNativeReviewHost
        from server.a04_pipe_host import audit_event
        policy_path=self.root/"ua-policy.json"
        trust_path=self.root/"ua-trust.json"
        policy_path.write_text(json.dumps(policy),encoding="utf-8")
        trust_path.write_text(json.dumps(trust),encoding="utf-8")
        roots={r:self.root/("review-"+r) for r in roles}
        for root in roots.values():
            root.mkdir()
        def dispatch(s):
            self.assertEqual(s,signed_scope)
            responses={}
            for role in roles:
                # Nonzero review latency: actual decisions are signed AFTER
                # the consumer starts waiting for the independent dispatch.
                self.now+=2*NS
                reviewer=dict(role=role,worker_id=role,session_id=role,endpoint_id=scope["endpoint_id"],
                              sid=policy["reviewer_sids"][role],pid=50 if role=="A05" else 70,birth_ns=1)
                verdict=dict(decision="ALLOW",scope_sha256=content_digest(s),reason="controlled review",evidence_sha256=[H])
                response=review_and_sign(policy=policy,scope=s,review=verdict,role=role,
                    observe_reviewer=lambda:reviewer,private_key=keys[role],now_ns=lambda:self.now)
                receipt=audit_event(roots[role],dict(at_ns=self.now,
                    service_identity=dict(sid=policy["service_sids"][role],pid=80 if role=="A05" else 90,birth_ns=1),
                    request=dict(scope=s,review=verdict),response=response))
                responses[role]=dict(response,**receipt)
            calls.append("review")
            return responses
        def trusted_verify(kind,payload):
            if kind=="ua_native_independent_review_record":
                return payload["audit"]["response"]["approval"]==payload["approval"]
            return True
        host=ProtectedNativeReviewHost(base_authority=ReviewAuthority(H,H,trusted_verify),
            administrator_sid="synthetic-admin",policy_path=policy_path,trust_path=trust_path,
            audit_roots=roots,dispatch_reviews=dispatch,now_ns=lambda:self.now,
            protect=lambda path,sid:Path(path))
        self.bridge.authority=host.authority
        self.bridge.ua_review_bundle=host.load_bundle
        self.bridge.verify_terminal=lambda scope,row,run:dict(job_id=row["job_id"],native_run_id=run,
            active_processes=0,evidence_sha256=hashlib.sha256(solution_path.read_bytes()).hexdigest())
        self.bridge.observe_phase=lambda phase,s,run:dict(self.event(phase,s,run),
            evidence_sha256=hashlib.sha256(solution_path.read_bytes()).hexdigest() if phase=="terminal" else H)
        calls.clear()
        result=execute_ua_enrolled(self.bridge,scope,native_run_id="ua-run",capability_receipt=cap,adapter=adapter)
        self.assertEqual(calls,["review","review","prepare","review","solve","save"])
        self.assertEqual(result["verified_elapsed_ns"],40*NS)
        self.assertEqual(result["remaining_settled_ns"],200*NS)
        self.assertTrue(self.c.get(operation_id="op1")["released"])
        self.assertEqual(computed["flux"],200.0)
        self.assertEqual(computed["temperatures"],[100.0,75.0,50.0,25.0,0.0])
        self.assertEqual(sum(len(list(root.glob("*.json"))) for root in roots.values()),6)
        original=self.c.get(operation_id="op1")["request"]
        self.assertEqual(original["ua_contract"],"UA-20261208")
        self.assertEqual(original["initial_native_review"]["scope_sha256"],content_digest(signed_scope))
        self.assertEqual(set(original["initial_native_review"]["receipts"]),set(roles))
        # Corrupt a retained signed record; actual protected readback rejects.
        from server.ua_native_review import verify_native_reviews
        bundle=host.load_bundle(signed_scope)
        Path(bundle["receipts"]["A05"]["receipt_path"]).write_text("{}",encoding="utf-8")
        with self.assertRaisesRegex(PermissionError,"receipt changed"):
            verify_native_reviews(host.authority,signed_scope,lambda s:bundle,lambda:self.now)
        bundle=host.load_bundle(signed_scope)
        def expired_after_dispatch(s):
            self.now+=201*NS
            return bundle
        with self.assertRaisesRegex(PermissionError,"expired"):
            verify_native_reviews(host.authority,signed_scope,expired_after_dispatch,lambda:self.now)

    def test_preparation_failure_retains_claim_and_stops_owned_run(self):
        scope=self.scope()
        def deny(kind,payload):
            return not (kind=="native_a04_write_grant" and bool(self.c.inspect()))
        self.bridge.authority=ReviewAuthority(H,H,deny)
        adapter=SimpleNamespace(route=scope["route"],
            prepare_held=lambda:self.fail("preparation must not start"),
            solve_once=lambda:self.fail("solve must not start"),
            save_and_close=lambda:self.fail("save must not start"))
        with self.assertRaisesRegex(ValueError,"verification rejected"):
            execute_enrolled(self.bridge,scope,native_run_id="run1",
                             capability_receipt=self.capability(scope),adapter=adapter)
        row=self.c.get(operation_id="op1")
        self.assertFalse(row["released"])
        self.assertEqual(self.stopped,[(row["job_id"],"run1")])
        self.assertFalse(self.clock.status()["can_reserve"])

    def test_ua_two_cases_original_clock_resume_and_handoff(self):
        self._exercise_case_cycle(append=False)

    def test_ua_appendable_grant_keeps_original_trial_identity(self):
        self._exercise_case_cycle(append=True)

    def test_selected_case_isolates_unrelated_missing_clock_and_bad_snapshot(self):
        self._exercise_case_cycle(append=False, isolate=True)

    def test_signed_first_case_initializes_once_and_recovers_lost_ack(self):
        self._exercise_case_cycle(append=True,first=True)

    def _exercise_case_cycle(self,*,append,isolate=False,first=False):
        """Real SQLite claims, case snapshots, file readback; synthetic provider."""
        import base64
        import json
        from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
        from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat
        from server.autonomous_a04_review import KINDS, NATIVE_SCHEMA, review_and_sign
        from server.ua_case_cycle import execute_case_cycle, inspect_original_case_cycle, SCHEMA, APPEND_SCHEMA, project_sha256
        from server.autonomous_exploration import validate_candidate
        from server.pc10_host_primitives import sha_file
        from server.orchestrator import ClosedLoopController
        self.peer["os_identity"]="S-1-5-21-1004"
        self.now=20000*NS
        expiry=self.now+1000*NS
        roles=("A05","A07")
        keys={r:Ed25519PrivateKey.generate() for r in roles}
        controller_root=self.root/"ua-cases"
        controller_root.mkdir()
        summaries=self.root/"ua-summaries"
        summaries.mkdir()
        cases=[]
        for i,case_id in enumerate(("paper-a","paper-exhausted","paper-b")):
            path=self.root/(case_id+".sqlite3")
            clock=PersistentNativeClock(path,self.authority,now_ns=lambda:self.now)
            contract=dict(self.contract,case_id=case_id,budget_seconds=14400,
                          contract_sha256=str(i+1)*64)
            if case_id=="paper-exhausted":
                contract["history"]=[dict(case_id=case_id,operation_id="historical-operation",
                    native_run_id="historical-run",interval_id="1",start_ns=0,end_ns=14400*NS,
                    start_evidence_sha256=H,end_evidence_sha256=H)]
            if not (first and case_id=="paper-b"):
                clock.initialize(contract)
            spec=dict(ua_contract="UA-20261208",interaction_mode="AI_ONLY",
                execution_profile="STRICT_MULTI_AGENT",review_requirement="INDEPENDENT_REQUIRED",
                current_task="solve",exploration_policy=dict(mode="UNATTENDED_CONDITIONAL",
                    authorization_ref="controlled-approved-scope",max_candidates=2),
                missing_information=[dict(quantity_id="T",description="unknown boundary temperature",
                    kind="paper_boundary",unit="K",affects=["solve","claim_validation"])],
                acceptance_spec=dict(criteria=[dict(id="temperature",metric="relative_error",
                    reference=100,tolerance=.15,unit="K")]))
            trials=[]
            for j,value in enumerate((80,100) if i==0 else (100,)):
                oid=case_id+"-"+str(j)
                scope=dict(self.scope("comsol",oid),case_id=case_id,expires_ns=expiry)
                cap=dict(self.capability(scope),ua_contract="UA-20261208")
                assignment=dict(quantity_id="T",value=value,unit="K",origin="assumption",
                    range=[80,100],basis="controlled temperature range",constraints=["positive"],
                    evidence_refs=["controlled fixture"],falsifier="temperature disagreement",
                    calibration_refs=[],validation_refs=[])
                trials.append(dict(scope=scope,capability=cap,native_run_id=oid+"-run",
                    assignments=[assignment],summary_path=str(summaries/(oid+".json"))))
            cases.append(dict(case_id=case_id,spec=spec,clock_path=str(path),
                clock_contract_sha256=contract["contract_sha256"],trials=trials))
        project=dict(schema=APPEND_SCHEMA if append else SCHEMA,project_id="controlled-batch",plan_sha256=H,
            resource_id="resource",controller_root=str(controller_root),expires_ns=expiry,cases=cases)
        if append:
            for case in cases:
                t=case["trials"][0]
                case["candidate_scope"]=dict(native_scope={k:v for k,v in t["scope"].items()
                    if k not in {"operation_id","expires_ns"}},capability_sha256=content_digest(t["capability"]),
                    parameters={"T":{"unit":"K","range":[80,100]}})
                case["sealed"]=True
            second=cases[0]["trials"].pop()
            cases[0]["sealed"]=False
            if first:
                cases[2]["clock_origin"]="FIRST"
            stable=project_sha256(project)
        actual_calls=[]
        fail_once=[True]
        handoffs=[]
        live_checks=[]
        def verify(kind,payload):
            if kind=="ua_case_cycle_handoff":
                handoffs.append(payload["case_id"])
            if kind=="ua_case_trial":
                live_checks.append(payload["trial"]["scope"]["operation_id"])
            return True
        authority=ReviewAuthority(H,H,verify)
        def factory(case,trial,clock):
            scope=trial["scope"]
            oid=scope["operation_id"]
            if oid=="paper-a-1" and fail_once[0]:
                fail_once[0]=False
                raise RuntimeError("controlled pre-reservation interruption")
            actual_calls.append(oid)
            bridge=self.new_bridge()
            bridge.clock=clock
            bridge.authority=authority
            signed_scope=dict(scope,native_run_id=trial["native_run_id"],
                capability_sha256=content_digest(trial["capability"]),native_peer=dict(self.peer))
            peer=dict(role="A04",worker_id=self.peer["actor_id"],session_id=self.peer["session_id"],
                endpoint_id=scope["endpoint_id"],sid=self.peer["os_identity"],
                pid=self.peer["process_id"],birth_ns=self.peer["process_created_ns"])
            policy=dict(schema=NATIVE_SCHEMA,execution_mode="UNATTENDED",human_hold=False,
                resource_id=scope["resource_id"],endpoint_id=scope["endpoint_id"],
                case_id=scope["case_id"],plan_sha256=scope["plan_sha256"],output_root=scope["output_root"],
                a04_peer=peer,reviewer_sids={"A05":"S-1-5-21-1005","A07":"S-1-5-21-1007"},
                service_sids={"A05":"S-1-5-21-2005","A07":"S-1-5-21-2007"},
                principals={"A05":"review5","A07":"review7"},expires_ns=scope["expires_ns"],
                max_grant_ns=200*NS,scopes=[content_digest(signed_scope)])
            trust=dict(resource_id=scope["resource_id"],endpoint_id=scope["endpoint_id"],
                reviewers={policy["principals"][r]:dict(kind=KINDS[r],public_key=base64.b64encode(
                    keys[r].public_key().public_bytes(Encoding.Raw,PublicFormat.Raw)).decode()) for r in roles})
            def load(s):
                self.assertEqual(s,signed_scope)
                approvals=[]
                for role in roles:
                    reviewer=dict(role=role,worker_id=role,session_id=role,endpoint_id=scope["endpoint_id"],
                        sid=policy["reviewer_sids"][role],pid=50 if role=="A05" else 70,birth_ns=1)
                    decision=dict(decision="ALLOW",scope_sha256=content_digest(s),reason="controlled review",
                                  evidence_sha256=[H])
                    approvals.append(review_and_sign(policy=policy,scope=s,review=decision,role=role,
                        observe_reviewer=lambda:reviewer,private_key=keys[role],
                        now_ns=lambda:self.now)["approval"])
                # Controlled receipt verifier, not deployed provider evidence.
                return dict(policy=policy,trust=trust,approvals=approvals,receipts={
                    "A05":{"receipt_path":"controlled-a05","receipt_sha256":"5"*64},
                    "A07":{"receipt_path":"controlled-a07","receipt_sha256":"7"*64}})
            bridge.ua_review_bundle=load
            summary=Path(trial["summary_path"])
            output=self.out/(oid+".json")
            computed={}
            def prepare():
                self.now+=20*NS
            def solve():
                computed["temperature"]=sum([trial["assignments"][0]["value"]]*4)/4
                self.now+=40*NS
            def save():
                output.write_text(json.dumps(computed),encoding="utf-8")
                reopened=json.loads(output.read_text(encoding="utf-8"))
                sha=sha_file(output)
                summary.write_text(json.dumps(dict(case_id=scope["case_id"],operation_id=oid,
                    native_run_id=trial["native_run_id"],model_sha256=scope["model_sha256"],
                    candidate_id=validate_candidate(case["spec"],trial["assignments"])["candidate_id"],
                    artifacts=[dict(path=str(output),sha256=sha)],saved=dict(reopened_nonempty=bool(reopened),
                        result_path=str(output),result_sha256=sha),
                    observations={"temperature":{"value":reopened["temperature"],"unit":"K"}})),
                    encoding="utf-8")
                self.now+=30*NS
            bridge.verify_terminal=lambda s,row,run:dict(job_id=row["job_id"],native_run_id=run,
                active_processes=0,evidence_sha256=sha_file(summary))
            bridge.observe_phase=lambda phase,s,run:dict(self.event(phase,s,run),
                evidence_sha256=sha_file(summary) if phase=="terminal" else H)
            return bridge,SimpleNamespace(route=scope["route"],prepare_held=prepare,
                solve_once=solve,save_and_close=save)
        def execute(auth=authority,case_id=None):
            return execute_case_cycle(project,runtime=self.runtime,authority=auth,
                administrator_sid="controlled-admin",bridge_factory=factory,
                now_ns=lambda:self.now,protect=lambda p,sid:Path(p),case_id=case_id)
        deny=ReviewAuthority(H,H,lambda kind,payload:kind!=("ua_project_grant" if append else "ua_project_cycle"))
        with self.assertRaisesRegex(ValueError,"verification rejected"):
            execute(deny)
        self.assertEqual(self.c.inspect(),[])
        if first:
            path=Path(cases[2]["clock_path"])
            snapshot=controller_root/"paper-b.json"
            self.assertFalse(path.exists())
            self.assertFalse(snapshot.exists())
            del cases[2]["clock_origin"]
            with self.assertRaisesRegex(PermissionError,"distinct existing private native clock"):
                execute(case_id="paper-b")
            cases[2]["clock_origin"]="FIRST"
            denied=ReviewAuthority(H,H,lambda kind,payload:kind!="native_clock_initialize")
            with self.assertRaisesRegex(ValueError,"verification rejected"):
                execute(denied,case_id="paper-b")
            self.assertFalse(path.exists())
            self.assertFalse(snapshot.exists())
            self.assertEqual(self.c.inspect(),[])
            original_initialize=PersistentNativeClock.initialize
            def lose_response(clock,contract):
                original_initialize(clock,contract)
                raise OSError("controlled lost initialization response")
            with patch.object(PersistentNativeClock,"initialize",lose_response):
                with self.assertRaisesRegex(OSError,"lost initialization response"):
                    execute(case_id="paper-b")
            self.assertTrue(path.is_file())
            pending=ClosedLoopController(controller_root).state("paper-b")
            self.assertEqual(pending["ua_first_clock"]["state"],"PENDING")
            self.assertEqual(self.c.inspect(),[])
            self.assertEqual(actual_calls,[])
            # Resume the original pristine clock, never initialize it twice.
            with patch.object(PersistentNativeClock,"initialize",side_effect=AssertionError("duplicate initialization")):
                result=execute(case_id="paper-b")
                self.assertEqual(result["completed"],["paper-b"])
                self.assertEqual(execute(case_id="paper-b"),result)
            self.assertEqual(actual_calls,["paper-b-0"])
            self.assertEqual(len(self.c.inspect()),1)
            clock=PersistentNativeClock(path,authority,now_ns=lambda:self.now)
            self.assertEqual(clock.status()["remaining_settled_ns"],14360*NS)
            self.assertEqual(ClosedLoopController(controller_root).state("paper-b")["ua_first_clock"]["state"],"ACTIVE")
            retained=snapshot.read_bytes()
            path.unlink()
            with self.assertRaisesRegex(PermissionError,"original active FIRST clock unavailable"):
                execute(case_id="paper-b")
            self.assertFalse(path.exists())
            self.assertEqual(snapshot.read_bytes(),retained)
            self.assertEqual(actual_calls,["paper-b-0"])
            return
        if isolate:
            missing=Path(cases[0]["clock_path"])
            missing.unlink()
            broken=controller_root/"paper-a.json"
            broken.write_bytes(b"unreadable original snapshot")
            with self.assertRaisesRegex(PermissionError,"distinct existing private native clock"):
                execute()
            with self.assertRaisesRegex(PermissionError,"exact approved case selection"):
                execute(case_id="unapproved")
            # The original signed project still includes every case, so even
            # an unselected clock alias must prevent the selected dispatch.
            original=cases[0]["clock_path"]
            cases[0]["clock_path"]=cases[2]["clock_path"]
            with self.assertRaisesRegex(PermissionError,"distinct existing private native clock"):
                execute(case_id="paper-b")
            cases[0]["clock_path"]=original
            result=execute(case_id="paper-b")
            self.assertEqual(result["completed"],["paper-b"])
            self.assertEqual(actual_calls,["paper-b-0"])
            self.assertEqual(handoffs,["paper-b"])
            self.assertEqual(len(self.c.inspect()),1)
            self.assertTrue(self.c.get(operation_id="paper-b-0")["released"])
            self.assertEqual(PersistentNativeClock(cases[2]["clock_path"],authority,
                now_ns=lambda:self.now).status()["remaining_settled_ns"],14360*NS)
            self.assertEqual(execute(case_id="paper-b"),result)
            self.assertEqual(actual_calls,["paper-b-0"])
            self.assertFalse(missing.exists())
            self.assertEqual(broken.read_bytes(),b"unreadable original snapshot")
            self.assertFalse((controller_root/"paper-exhausted.json").exists())
            return
        if append:
            self.assertEqual(execute()["status"],"AWAITING_APPROVED_CANDIDATES")
            prior=ClosedLoopController(controller_root).state("paper-a")
            original=prior["native_candidate_bindings"]["paper-a-0"]
            self.assertNotIn("ua_cycle_final",prior)
            self.assertEqual(handoffs,[])
            import copy
            invalid=copy.deepcopy(second)
            invalid["assignments"][0].update(value=110,range=[80,110])
            cases[0]["trials"].append(invalid)
            with self.assertRaisesRegex(PermissionError,"physical range"):
                execute()
            cases[0]["trials"][-1]=second
            self.assertEqual(project_sha256(project),stable)
            cases[0]["trials"].reverse()
            with self.assertRaisesRegex(PermissionError,"inventory changed"):
                execute()
            cases[0]["trials"].reverse()
            deny_append=ReviewAuthority(H,H,lambda kind,payload:kind!="ua_trial_inventory_append")
            with self.assertRaisesRegex(ValueError,"verification rejected"):
                execute(deny_append)
            self.assertEqual(actual_calls,["paper-a-0"])
            cases[0]["sealed"]=True
        with self.assertRaisesRegex(RuntimeError,"pre-reservation interruption"):
            execute()
        self.assertEqual(actual_calls,["paper-a-0"])
        self.assertEqual(handoffs,[])
        self.assertEqual(ClosedLoopController(controller_root).state("paper-a")["budgets"]["solve_count"],1)
        result=execute()
        self.assertEqual(result["completed"],["paper-a","paper-exhausted","paper-b"])
        self.assertEqual(result["scientific_acceptance"],"NOT_ESTABLISHED")
        self.assertEqual(actual_calls,["paper-a-0","paper-a-1","paper-b-0"])
        self.assertEqual(handoffs,["paper-a","paper-exhausted","paper-b"])
        self.assertEqual(len(self.c.inspect()),3)
        self.assertTrue(all(row["released"] for row in self.c.inspect()))
        self.assertTrue(all(live_checks.count(oid)>3 for oid in actual_calls))
        controller=ClosedLoopController(controller_root)
        for case,count in zip(cases,(2,0,1)):
            state=controller.state(case["case_id"])
            self.assertEqual(state["budgets"]["solve_count"],count)
            self.assertEqual(state["budgets"]["user_question_count"],0)
            timing=PersistentNativeClock(case["clock_path"],authority,now_ns=lambda:self.now).status()
            if count==0:
                self.assertEqual(state["ua_cycle_final"]["status"],"BUDGET_EXHAUSTED")
                self.assertEqual(state["ua_cycle_final"]["scientific_status"],"NOT_PASS")
                self.assertEqual(state["ua_cycle_final"]["unrun_operations"],["paper-exhausted-0"])
                self.assertEqual(timing["verified_elapsed_ns"],14400*NS)
                self.assertEqual(timing["remaining_settled_ns"],0)
            else:
                self.assertEqual(state["ua_cycle_final"]["scientific_status"],"CONDITIONAL")
                self.assertEqual(timing["verified_elapsed_ns"],count*40*NS)
                self.assertEqual(timing["remaining_settled_ns"],(14400-count*40)*NS)
        archive=controller.state("paper-a")["native_candidate_archive"]
        if append:
            self.assertEqual(controller.state("paper-a")["native_candidate_bindings"]["paper-a-0"],original)
            self.assertEqual(project_sha256(project),stable)
            cases[0]["sealed"]=False
            with self.assertRaisesRegex(PermissionError,"inventory changed"):
                execute()
            cases[0]["sealed"]=True
        self.assertEqual(archive["paper-a-0"]["comparison"]["numeric_comparison_status"],"FAIL")
        self.assertEqual(archive["paper-a-1"]["comparison"]["numeric_comparison_status"],"PASS")
        self.assertEqual(archive["paper-a-1"]["comparison"]["status"],"CONDITIONAL")
        self.assertEqual(execute()["completed"],result["completed"])
        self.assertEqual(len(actual_calls),3)
        # Original result bytes remain unchanged; altering only persisted
        # comparison must not be accepted on restart or handoff.
        snapshot=controller_root/"paper-a.json"
        raw=snapshot.read_bytes()
        forged=json.loads(raw)
        forged["native_candidate_archive"]["paper-a-0"]["comparison"]["numeric_comparison_status"]="PASS"
        snapshot.write_text(json.dumps(forged),encoding="utf-8")
        with self.assertRaisesRegex(PermissionError,"numerical comparison changed"):
            execute()
        self.assertEqual(len(actual_calls),3)
        snapshot.write_bytes(raw)
        self.now=expiry+NS
        prior_state={p:p.read_bytes() for p in controller_root.glob("*.json")}
        prior_ledgers={p:p.read_bytes() for p in [self.c.path,*[Path(x["clock_path"]) for x in cases]]}
        history_auth=ReviewAuthority(H,H,lambda kind,payload:kind not in {
            "ua_project_cycle","ua_project_grant","ua_case_trial","ua_trial_inventory_append","ua_case_cycle_handoff"})
        with self.assertRaisesRegex(PermissionError,"current approved UA project"):
            execute(history_auth)
        def inspect(auth=history_auth):
            return inspect_original_case_cycle(project,runtime=self.runtime,authority=auth,
                administrator_sid="controlled",now_ns=lambda:self.now,protect=lambda p,sid:Path(p))
        with self.assertRaisesRegex(ValueError,"verification rejected"):
            inspect(ReviewAuthority(H,H,lambda kind,payload:kind!="ua_project_history_readback"))
        historical=inspect()
        self.assertEqual(historical["status"],"ORIGINAL_HISTORY_READBACK")
        self.assertFalse(historical["new_submission_authorized"])
        self.assertEqual(historical["cases"][0]["operations"][0]["numeric_comparison_status"],"FAIL")
        self.assertEqual(historical["cases"][0]["operations"][1]["numeric_comparison_status"],"PASS")
        self.assertEqual(historical["cases"][1]["operations"][0]["status"],"NO_RECORDED_CLAIM")
        self.assertEqual(historical["cases"][0]["clock"]["remaining_settled_ns"],14320*NS)
        self.assertEqual({p:p.read_bytes() for p in prior_state},prior_state)
        self.assertEqual({p:p.read_bytes() for p in prior_ledgers},prior_ledgers)
        self.assertEqual(len(actual_calls),3)
        self.now=expiry-NS
        (self.out/"paper-a-0.json").write_text("{}",encoding="utf-8")
        with self.assertRaisesRegex(PermissionError,"artifact changed"):
            execute()
        self.assertEqual(len(actual_calls),3)

    def test_ua_project_live_gate_revocation_keeps_terminal_readback(self):
        from server.ua_case_cycle import _live_project_authority
        scope=self.scope()
        project={"expires_ns":scope["expires_ns"]}
        trial={"scope":scope}
        allowed=[True]
        project_authority=ReviewAuthority(H,H,lambda kind,payload:allowed[0])
        base=self.authority
        gate=_live_project_authority(base,project_authority,project,{},trial,lambda:self.now)
        self.assertTrue(gate.verify("native_a04_write_grant",{"scope":scope}))
        self.assertFalse(gate.verify("native_a04_write_grant",{"scope":dict(scope,case_id="other")}))
        allowed[0]=False
        self.assertFalse(gate.verify("native_a04_write_grant",{"scope":scope}))
        self.assertFalse(gate.verify("ua_native_review_context",{"scope":scope}))
        self.assertTrue(gate.verify("native_solve_terminal",{"scope":scope}))
        allowed[0]=True
        self.now=scope["expires_ns"]
        self.assertFalse(gate.verify("native_a04_write_grant",{"scope":scope}))
        self.assertTrue(gate.verify("native_solve_terminal",{"scope":scope}))

    def test_reserved_crash_reconciliation_after_expiry(self):
        from server.native_execution_bridge import reconcile_reserved
        scope=self.scope()
        # Simulate failure between canonical reserve and clock append.
        def fail(phase,event,observation):
            raise OSError("controlled crash before clock append")
        self.bridge.record_clock_event=fail
        with self.assertRaisesRegex(OSError,"before clock append"):
            self.bridge.reserve(scope,native_run_id="run1",capability_receipt=self.capability(scope))
        row=self.c.get(operation_id=scope["operation_id"])
        self.assertFalse(row["released"])
        self.assertFalse(self.clock.attempt(scope["operation_id"])[1])
        self.now=scope["expires_ns"]+NS
        reserve=dict(operation_id=scope["operation_id"],native_run_id="run1",at_ns=100*NS,
                     evidence_sha256=row["request"]["grant_sha256"],provider=scope["route"],
                     claim_id=row["job_id"],owner=row["owner"],resource_id="resource",
                     case_id=scope["case_id"],grant_sha256=row["request"]["grant_sha256"])
        event=dict(operation_id=scope["operation_id"],native_run_id="run1",at_ns=self.now,evidence_sha256=H)
        proof=dict(job_id=row["job_id"],native_run_id="run1",never_started=True,
                   original_launcher_fenced=True,active_processes=0,evidence_sha256=H)
        def run(auth=self.authority, p=proof):
            return reconcile_reserved(runtime=self.runtime,clock=self.clock,authority=auth,
                        operation_id=scope["operation_id"],reserve_event=reserve,
                        never_started_event=event,proof=p)
        with self.assertRaisesRegex(ValueError,"never-started proof"):
            run(p=dict(proof,original_launcher_fenced=False))
        with self.assertRaisesRegex(ValueError,"verification rejected"):
            run(ReviewAuthority(H,H,lambda k,v:False))
        self.assertFalse(self.c.get(operation_id=scope["operation_id"])["released"])
        self.assertEqual(run()["remaining_settled_ns"],240*NS)
        self.assertTrue(run()["existing"])
        self.assertEqual(self.clock.status()["verified_elapsed_ns"],0)
        self.assertEqual(self.clock.status()["pending_operations"],[])
        self.assertEqual(self.stopped,[])

    def test_launching_crash_recovery_preserves_clock_and_fence(self):
        from server.native_execution_bridge import reconcile_reserved
        scope=self.scope()
        self.bridge.reserve(scope,native_run_id="run1",capability_receipt=self.capability(scope))
        self.bridge.begin_preparation()
        row=self.c.get(operation_id=scope["operation_id"])
        self.assertEqual(row["state"],"launching")
        reserve=self.clock.attempt(scope["operation_id"])[1]["reserve"]
        self.now=scope["expires_ns"]+NS
        event=dict(operation_id=scope["operation_id"],native_run_id="run1",at_ns=self.now,evidence_sha256=H)
        proof=dict(job_id=row["job_id"],native_run_id="run1",never_started=True,
                   claim_phase="launching",original_launcher_fenced=True,
                   active_processes=0,evidence_sha256=H)
        def run(p=proof,auth=self.authority):
            return reconcile_reserved(runtime=self.runtime,clock=self.clock,authority=auth,
                operation_id=scope["operation_id"],reserve_event=reserve,
                never_started_event=event,proof=p)
        for invalid in (dict(proof,claim_phase="reserved"),
                        dict(proof,original_launcher_fenced=False),
                        dict(proof,active_processes=1)):
            with self.assertRaises(ValueError):
                run(invalid)
        with self.assertRaisesRegex(ValueError,"verification rejected"):
            run(auth=ReviewAuthority(H,H,lambda k,v:False))
        self.assertFalse(self.c.get(operation_id=scope["operation_id"])["released"])
        self.assertEqual(run()["remaining_settled_ns"],240*NS)
        self.assertTrue(run()["existing"])
        self.assertEqual(self.clock.status()["verified_elapsed_ns"],0)
        self.assertEqual(self.clock.status()["pending_operations"],[])
        self.assertTrue(self.c.get(operation_id=scope["operation_id"])["released"])
        self.assertEqual(self.c.get(operation_id=scope["operation_id"])["state"],"launching")
        self.assertEqual(self.stopped,[])

    def test_recovery_entry_uses_real_independent_signatures_not_new_grants(self):
        import base64
        import json
        import socket
        import time
        import hashlib
        from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
        from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat
        from server.historical_evidence import canonical
        from server.pc10_native_entry import recover_native_operation
        scope=self.scope()
        # Use an independent original strict four-hour clock for this fixture.
        self.clock=PersistentNativeClock(self.root/"strict-clock.sqlite",self.authority,now_ns=lambda:self.now)
        self.contract=dict(self.contract,budget_seconds=14400)
        self.clock.initialize(self.contract)
        self.bridge=self.new_bridge()
        # Controlled strict claim with original immutable request, independent
        # approvals already retained. No commercial operation executed.
        roles=("independent_reviewer","resource_admin")
        keys={r:Ed25519PrivateKey.generate() for r in roles}
        trust=dict(host_id=socket.gethostname().casefold(),resource_id="resource",
            principals={r:dict(role=r,public_key=base64.b64encode(keys[r].public_key().public_bytes(
                         Encoding.Raw,PublicFormat.Raw)).decode()) for r in roles})
        trust_path=self.root/"trust.json"
        trust_path.write_bytes(canonical(trust))
        pin=hashlib.sha256(trust_path.read_bytes()).hexdigest()
        request=dict(scope=scope,output_root=str(self.out),case_id=scope["case_id"],
            native_run_id="run1",clock_path=str(self.clock.path),grant_sha256=H,
            ua_contract="UA-20261208",initial_native_review={"controlled":True},
            recovery_trust=dict(path=str(trust_path),sha256=pin))
        row=self.c.reserve(scope["operation_id"],request,scope["actor_id"],"native_solve")
        evidence=self.root/"fenced-proof.json"
        evidence.write_bytes(canonical({"controlled":"original launcher fenced and no native start"}))
        sha=hashlib.sha256(evidence.read_bytes()).hexdigest()
        reserve=dict(operation_id=scope["operation_id"],native_run_id="run1",at_ns=self.now,
            evidence_sha256=H,provider=scope["route"],claim_id=row["job_id"],owner=row["owner"],
            resource_id="resource",case_id=scope["case_id"],grant_sha256=H)
        event=dict(operation_id=scope["operation_id"],native_run_id="run1",at_ns=200*NS,evidence_sha256=sha)
        proof=dict(job_id=row["job_id"],native_run_id="run1",never_started=True,
            original_launcher_fenced=True,active_processes=0,evidence_sha256=sha)
        statement=dict(purpose="UA_NATIVE_RECOVERY",host_id=socket.gethostname().casefold(),
            administrator_sid="admin",resource_id="resource",coordination_db=str(self.c.path),
            clock_path=str(self.clock.path),state_sid="writer",plan_sha256=H,index_sha256=H,
            contract=self.contract,operation_id=scope["operation_id"],observed_at=time.time()-1,
            events=[dict(contract_sha256=H,phase=p,event=e) for p,e in (("reserve",reserve),("never_started",event))],
            recovery=dict(kind="native_solve_reserved_reconciliation",
                payload=dict(original_request=request,job_id=row["job_id"],proof=proof,
                    reserve=reserve,never_started=event)),
            evidence=[dict(path=str(evidence),sha256=sha)])
        def sign(role,review=None):
            at=time.time()-.1
            body=dict(protocol="paper2simu-reconciliation-v1",role=role,statement=statement,
                      principal=role,signed_at=at)
            if review is not None: body["review"]=review
            return dict(principal=role,signed_at=at,signature=base64.b64encode(keys[role].sign(canonical(body))).decode())
        review=sign(roles[0]);approval=sign(roles[1],review)
        packet=dict(statement=statement,review=review,approval=approval)
        packet_path=self.root/"recovery.json"
        packet_path.write_bytes(canonical(packet))
        with patch("server.pc10_native_entry.windows_admin",return_value={"sid":"admin"}), \
             patch("server.pc10_native_entry.protected",side_effect=lambda p,sid:Path(p)):
            # A copied or substitute trust file is not the original claim pin.
            other=self.root/"substitute-trust.json";other.write_bytes(trust_path.read_bytes())
            with self.assertRaisesRegex(PermissionError,"enrolled recovery trust"):
                recover_native_operation(packet_path,other,pin)
            # Tampered signature or changed proof bytes cannot release.
            packet_path.write_bytes(canonical(dict(packet,approval=dict(approval,signature=review["signature"]))))
            with self.assertRaisesRegex(PermissionError,"signatures rejected"):
                recover_native_operation(packet_path,trust_path,pin)
            packet_path.write_bytes(canonical(packet))
            evidence.write_bytes(b"changed")
            with self.assertRaisesRegex(PermissionError,"evidence changed"):
                recover_native_operation(packet_path,trust_path,pin)
            self.assertFalse(self.c.get(operation_id=scope["operation_id"])["released"])
            evidence.write_bytes(canonical({"controlled":"original launcher fenced and no native start"}))
            result=recover_native_operation(packet_path,trust_path,pin)
            self.assertFalse(result["new_submission_authorized"])
            self.assertEqual(result["clock"]["remaining_settled_ns"],14400*NS)
            self.assertTrue(recover_native_operation(packet_path,trust_path,pin)["clock"]["existing"])
        self.assertEqual(len(self.c.inspect()),1)

    def test_case_cycle_consumes_original_never_started_recovery_without_solve(self):
        from server.ua_case_cycle import execute_case_cycle, SCHEMA
        from server.native_execution_bridge import reconcile_reserved
        from server.orchestrator import ClosedLoopController
        from server.autonomous_exploration import validate_candidate
        scope=self.scope("comsol")
        scope["expires_ns"]=1000*NS
        root=self.root/"controller";root.mkdir()
        self.clock=PersistentNativeClock(self.root/"ua-clock.sqlite",self.authority,now_ns=lambda:self.now)
        self.contract=dict(self.contract,budget_seconds=14400)
        self.clock.initialize(self.contract)
        spec=dict(ua_contract="UA-20261208",interaction_mode="AI_ONLY",
            execution_profile="STRICT_MULTI_AGENT",review_requirement="INDEPENDENT_REQUIRED",
            current_task="solve",exploration_policy=dict(mode="UNATTENDED_CONDITIONAL",
            authorization_ref="controlled",max_candidates=1),missing_information=[
                dict(quantity_id="T",description="unknown temperature",kind="paper_boundary",
                     unit="K",affects=["solve","claim_validation"])],
            acceptance_spec=dict(criteria=[dict(id="T",metric="relative_error",reference=100,
                                                tolerance=.15,unit="K")]))
        assignment=dict(quantity_id="T",value=100,unit="K",origin="assumption",range=[80,100],
            basis="controlled",constraints=["positive"],evidence_refs=["controlled"],
            falsifier="controlled",calibration_refs=[],validation_refs=[])
        trial=dict(scope=scope,capability=dict(self.capability(scope),ua_contract="UA-20261208"),
                   native_run_id="run1",assignments=[assignment],summary_path=str(self.root/"never.json"))
        case=dict(case_id=scope["case_id"],spec=spec,clock_path=str(self.clock.path),
                  clock_contract_sha256=H,trials=[trial])
        project=dict(schema=SCHEMA,project_id="controlled",plan_sha256=H,resource_id="resource",
                     controller_root=str(root),expires_ns=scope["expires_ns"],cases=[case])
        calls=[]
        def interrupted(case,trial,clock):
            calls.append("pre-reservation")
            raise RuntimeError("controlled interruption after binding")
        def run(factory=interrupted,auth=self.authority):
            return execute_case_cycle(project,runtime=self.runtime,authority=auth,
                administrator_sid="controlled",bridge_factory=factory,now_ns=lambda:self.now,
                protect=lambda p,sid:Path(p))
        with self.assertRaisesRegex(RuntimeError,"after binding"):
            run()
        request=dict(scope=scope,output_root=str(self.out),case_id=scope["case_id"],
                     native_run_id="run1",clock_path=str(self.clock.path),grant_sha256=H,
                     ua_contract="UA-20261208",initial_native_review={"controlled":True})
        row=self.c.reserve(scope["operation_id"],request,scope["actor_id"],"native_solve")
        self.assertEqual(run()["status"],"HOLD_ORIGINAL_NATIVE_OPERATION")
        reserve=dict(operation_id=scope["operation_id"],native_run_id="run1",at_ns=self.now,
            evidence_sha256=H,provider=scope["route"],claim_id=row["job_id"],owner=row["owner"],
            resource_id="resource",case_id=scope["case_id"],grant_sha256=H)
        self.now+=NS
        event=dict(operation_id=scope["operation_id"],native_run_id="run1",at_ns=self.now,evidence_sha256=H)
        proof=dict(job_id=row["job_id"],native_run_id="run1",never_started=True,
                   original_launcher_fenced=True,active_processes=0,evidence_sha256=H)
        reconcile_reserved(runtime=self.runtime,clock=self.clock,authority=self.authority,
            operation_id=scope["operation_id"],reserve_event=reserve,never_started_event=event,proof=proof)
        deny=ReviewAuthority(H,H,lambda kind,payload:kind!="native_solve_reserved_reconciliation")
        with self.assertRaisesRegex(ValueError,"verification rejected"):
            run(auth=deny)
        result=run()
        self.assertEqual(result["status"],"APPROVED_CASES_COMPLETED")
        state=ClosedLoopController(root).state(scope["case_id"])
        self.assertEqual(state["budgets"]["solve_count"],0)
        self.assertEqual(state["runs"]["run1"]["status"],"NOT_RUN")
        self.assertEqual(state["native_candidate_archive"][scope["operation_id"]]["comparison"]["status"],"NOT_RUN")
        self.assertEqual(state["ua_cycle_final"]["status"],"CANDIDATES_SETTLED_WITH_RECOVERY")
        self.assertEqual(state["ua_cycle_final"]["scientific_status"],"NOT_PASS")
        self.assertEqual(self.clock.status()["remaining_settled_ns"],14400*NS)
        self.assertEqual(run(),result)
        self.assertEqual(calls,["pre-reservation"])
        self.assertEqual(len(self.c.inspect()),1)
        self.assertFalse(Path(trial["summary_path"]).exists())


    def test_case_cycle_consumes_original_launching_recovery_without_solve(self):
        from server.ua_case_cycle import execute_case_cycle, SCHEMA
        from server.native_execution_bridge import reconcile_reserved
        from server.orchestrator import ClosedLoopController
        from server.autonomous_exploration import validate_candidate
        scope=self.scope("comsol")
        scope["expires_ns"]=1000*NS
        root=self.root/"controller";root.mkdir()
        self.clock=PersistentNativeClock(self.root/"ua-clock.sqlite",self.authority,now_ns=lambda:self.now)
        self.contract=dict(self.contract,budget_seconds=14400)
        self.clock.initialize(self.contract)
        spec=dict(ua_contract="UA-20261208",interaction_mode="AI_ONLY",
            execution_profile="STRICT_MULTI_AGENT",review_requirement="INDEPENDENT_REQUIRED",
            current_task="solve",exploration_policy=dict(mode="UNATTENDED_CONDITIONAL",
            authorization_ref="controlled",max_candidates=1),missing_information=[
                dict(quantity_id="T",description="unknown temperature",kind="paper_boundary",
                     unit="K",affects=["solve","claim_validation"])],
            acceptance_spec=dict(criteria=[dict(id="T",metric="relative_error",reference=100,
                                                tolerance=.15,unit="K")]))
        assignment=dict(quantity_id="T",value=100,unit="K",origin="assumption",range=[80,100],
            basis="controlled",constraints=["positive"],evidence_refs=["controlled"],
            falsifier="controlled",calibration_refs=[],validation_refs=[])
        trial=dict(scope=scope,capability=dict(self.capability(scope),ua_contract="UA-20261208"),
                   native_run_id="run1",assignments=[assignment],summary_path=str(self.root/"never.json"))
        case=dict(case_id=scope["case_id"],spec=spec,clock_path=str(self.clock.path),
                  clock_contract_sha256=H,trials=[trial])
        project=dict(schema=SCHEMA,project_id="controlled",plan_sha256=H,resource_id="resource",
                     controller_root=str(root),expires_ns=scope["expires_ns"],cases=[case])
        calls=[]
        def interrupted(case,trial,clock):
            calls.append("pre-reservation")
            raise RuntimeError("controlled interruption after binding")
        def run(factory=interrupted,auth=self.authority):
            return execute_case_cycle(project,runtime=self.runtime,authority=auth,
                administrator_sid="controlled",bridge_factory=factory,now_ns=lambda:self.now,
                protect=lambda p,sid:Path(p))
        with self.assertRaisesRegex(RuntimeError,"after binding"):
            run()
        request=dict(scope=scope,output_root=str(self.out),case_id=scope["case_id"],
                     native_run_id="run1",clock_path=str(self.clock.path),grant_sha256=H,
                     ua_contract="UA-20261208",initial_native_review={"controlled":True})
        row=self.c.reserve(scope["operation_id"],request,scope["actor_id"],"native_solve")
        self.assertEqual(run()["status"],"HOLD_ORIGINAL_NATIVE_OPERATION")
        reserve=dict(operation_id=scope["operation_id"],native_run_id="run1",at_ns=self.now,
            evidence_sha256=H,provider=scope["route"],claim_id=row["job_id"],owner=row["owner"],
            resource_id="resource",case_id=scope["case_id"],grant_sha256=H)
        self.clock.append("reserve", reserve)
        self.c.transition(row["job_id"],row["owner"],"launching")
        self.assertEqual(run()["status"],"HOLD_ORIGINAL_NATIVE_OPERATION")
        self.now+=NS
        event=dict(operation_id=scope["operation_id"],native_run_id="run1",at_ns=self.now,evidence_sha256=H)
        proof=dict(job_id=row["job_id"],native_run_id="run1",never_started=True,
                   original_launcher_fenced=True,claim_phase="launching",active_processes=0,evidence_sha256=H)
        reconcile_reserved(runtime=self.runtime,clock=self.clock,authority=self.authority,
            operation_id=scope["operation_id"],reserve_event=reserve,never_started_event=event,proof=proof)
        deny=ReviewAuthority(H,H,lambda kind,payload:kind!="native_solve_reserved_reconciliation")
        with self.assertRaisesRegex(ValueError,"verification rejected"):
            run(auth=deny)
        result=run()
        self.assertEqual(result["status"],"APPROVED_CASES_COMPLETED")
        state=ClosedLoopController(root).state(scope["case_id"])
        self.assertEqual(state["budgets"]["solve_count"],0)
        self.assertEqual(state["runs"]["run1"]["status"],"NOT_RUN")
        self.assertEqual(state["native_candidate_archive"][scope["operation_id"]]["comparison"]["status"],"NOT_RUN")
        self.assertEqual(state["ua_cycle_final"]["status"],"CANDIDATES_SETTLED_WITH_RECOVERY")
        self.assertEqual(state["ua_cycle_final"]["scientific_status"],"NOT_PASS")
        self.assertEqual(self.clock.status()["remaining_settled_ns"],14400*NS)
        self.assertEqual(run(),result)
        self.assertEqual(calls,["pre-reservation"])
        self.assertEqual(len(self.c.inspect()),1)
        self.assertFalse(Path(trial["summary_path"]).exists())

    def test_native_clock_route_is_separate(self):
        scope=self.scope()
        request=dict(solver="fluent",operation="solve",original_job_state="VERIFIED_IDLE",
              independent_veto=False,writer="A04",clock_phase="OPEN",remaining_seconds=10,
              require_hard_deadline=True,budget_mode="NATIVE_SOLVE_TIME",routes={scope["route"]:dict(
              state="VERIFIED",operations=["solve"],evidence_sha256=H,hard_deadline="VERIFIED_ISOLATED")})
        self.assertEqual(plan_route(request)["status"],"BLOCKED")
        request["routes"][scope["route"]]["native_solve_clock"]="VERIFIED_PERSISTENT_PHASE_STOP"
        self.assertEqual(plan_route(request)["status"],"CANDIDATE")

    def check_lost_release(self, committed):
        scope = self.scope()
        self.bridge.reserve(scope, native_run_id="run1", capability_receipt=self.capability(scope))
        self.bridge.begin_preparation()
        self.bridge.before_native_solve()
        self.now += NS
        self.bridge.native_solve_ended()
        release = self.bridge.c.release
        def lose_release(*args):
            if committed:
                release(*args)
            raise shared_guard.CoordinationError("coordination ledger is unavailable or invalid") from sqlite3.OperationalError("lost release response")
        with patch.object(self.bridge.c, "release", side_effect=lose_release):
            result = self.bridge.finalize()
        self.assertFalse(result["resource_retained"])
        self.assertEqual(result["existing"], committed)
        self.assertEqual(result["verified_elapsed_ns"], NS)
        self.assertTrue(self.c.get(operation_id=scope["operation_id"])["released"])

    def test_release_rolls_back_after_durable_terminal(self):
        self.check_lost_release(False)

    def test_release_committed_before_lost_response(self):
        self.check_lost_release(True)

    def test_running_child_prevents_terminal_release(self):
        scope = self.scope()
        self.bridge.reserve(scope, native_run_id="run1", capability_receipt=self.capability(scope))
        self.bridge.begin_preparation()
        self.bridge.before_native_solve()
        self.now += NS
        self.bridge.native_solve_ended()
        original = self.bridge.verify_terminal
        self.bridge.verify_terminal = lambda *args: dict(original(*args), active_processes=1)
        with self.assertRaisesRegex(ValueError, "owned termination"):
            self.bridge.finalize()
        self.assertFalse(self.c.get(operation_id=scope["operation_id"])["released"])

    def test_finalized_proof_must_match_retried_recovery(self):
        scope = self.scope()
        self.bridge.reserve(scope,native_run_id="r",capability_receipt=self.capability(scope))
        self.bridge.begin_preparation()
        self.bridge.before_native_solve()
        self.now += NS
        self.bridge.native_solve_ended()
        self.bridge.finalize()
        row = self.c.get(operation_id=scope["operation_id"])
        _, attempt = self.clock.attempt(scope["operation_id"])
        proof = dict(row["proof"]["evidence"], different_observation=True)
        with self.assertRaisesRegex(ValueError, "released operation evidence conflict"):
            reconcile_terminal(runtime=self.runtime, clock=self.clock, authority=self.authority,
                operation_id=scope["operation_id"], end_event=attempt["end"],
                terminal_event=attempt["terminal"], proof=proof)
        self.assertEqual(self.clock.status()["remaining_settled_ns"], 239 * NS)

    def test_clock_reopened_on_every_append_across_solver_replacement(self):
        class ReopenedClock(PersistentNativeClock):
            def append(clock, phase, observation):
                store = PersistentNativeClock(clock.path, self.authority, now_ns=lambda: self.now)
                return store.append(phase, observation)

        self.clock = ReopenedClock(self.clock.path, self.authority, now_ns=lambda: self.now)
        # Same enrolled bridge implementation and contract; each route has
        # a different controlled transport and observable saved result.
        for solver, ticks in (("comsol", 17), ("fluent", 23)):
            scope = self.scope(solver, solver)
            target = self.out / (solver + ".txt")
            if solver == "comsol":
                def solve():
                    self.now += ticks * NS
                def save():
                    target.write_text(str(ticks), encoding="utf8")
            else:
                import subprocess
                import sys
                def solve():
                    nonlocal output
                    output = subprocess.check_output([sys.executable, "-c",
                        "import sys; print(sys.argv[1], end='')", str(ticks)], timeout=10)
                    self.now += ticks * NS
                def save():
                    target.write_bytes(output)
            output = b""
            adapter = SimpleNamespace(route=scope["route"], prepare_held=lambda: None,
                solve_once=solve, save_and_close=save)
            execute_enrolled(self.new_bridge(),scope,native_run_id=solver,
                capability_receipt=self.capability(scope),adapter=adapter)
            self.assertEqual(target.read_text(encoding="utf8"), str(ticks))
            self.assertTrue(self.c.get(operation_id=solver)["released"])
        self.assertEqual(self.clock.status()["remaining_settled_ns"],200*NS)

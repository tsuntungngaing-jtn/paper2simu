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
from server.native_execution_bridge import NativeExecutionBridge, execute_enrolled, reconcile_terminal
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
        return dict(route=scope["route"],launch_sha256=H,
                    stop_receipt=dict(route=scope["route"],model_sha256=scope["model_sha256"],launch_sha256=H,workload="ACTIVE_SOLVE",evidence_sha256=H),
                    phase_barrier="VERIFIED",owned_stop="VERIFIED",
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

    def test_reserved_crash_reconciliation_after_expiry(self):
        from server.native_execution_bridge import reconcile_reserved
        scope=self.scope()
        # Simulate failure between canonical reserve and clock append.
        def fail(phase,event):
            raise OSError("controlled crash before clock append")
        original_append = self.clock.append
        self.clock.append=fail
        with self.assertRaisesRegex(OSError,"before clock append"):
            self.bridge.reserve(scope,native_run_id="run1",capability_receipt=self.capability(scope))
        self.clock.append=original_append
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
    def test_reject_cross_route_before_reserving(self):
        scope = dict(self.scope(),route="fluent_pyfluent")
        cap = self.capability(scope)
        cap["stop_receipt"]["route"]="fluent_journal_batch"
        with self.assertRaisesRegex(PermissionError,"launch path"):
            self.bridge.reserve(scope,native_run_id="run",capability_receipt=cap)
        self.assertEqual(self.c.inspect(),[])
        self.assertTrue(self.clock.status()["can_reserve"])

    def test_fixture_model_cannot_release_paper_job(self):
        scope = dict(self.scope(),route="fluent_pyfluent")
        cap = self.capability(scope)
        cap["stop_receipt"]["model_sha256"]="b"*64
        with self.assertRaisesRegex(PermissionError,"launch path"):
            self.bridge.reserve(scope,native_run_id="run",capability_receipt=cap)
        self.assertEqual(self.c.inspect(),[])
        self.assertTrue(self.clock.status()["can_reserve"])

    def test_native_clock_route_is_separate(self):
        scope=self.scope()
        request=dict(solver="fluent",operation="solve",original_job_state="VERIFIED_IDLE",
              independent_veto=False,writer="A04",clock_phase="OPEN",remaining_seconds=10,
              require_hard_deadline=True,budget_mode="NATIVE_SOLVE_TIME",routes={scope["route"]:dict(self.capability(scope),
              state="VERIFIED",operations=["solve"],evidence_sha256=H,hard_deadline="VERIFIED_ISOLATED")})
        self.assertEqual(plan_route(request)["status"],"BLOCKED")
        request["routes"][scope["route"]]["native_solve_clock"]="VERIFIED_PERSISTENT_PHASE_STOP"
        self.assertEqual(plan_route(request)["status"],"CANDIDATE")

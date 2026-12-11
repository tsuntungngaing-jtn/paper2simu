"""Actual gateway receipt storage with controlled provider; not live AI or OS proof."""
import hashlib
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest import TestCase
import time

from server.host_gateway import HostGateway
from server.historical_evidence import canonical
from server.review_authority import ReviewAuthority, content_digest
from server.ua_native_review import gateway_native_review_authority, _gateway_decisions
from threading import Barrier


class NativeGatewayReview(TestCase):
    def test_actual_distinct_receipts_and_exact_signed_verdict(self):
        for duplicate in (False,True):
            with self.subTest(duplicate=duplicate), TemporaryDirectory() as d:
                root=Path(d)
                work=root/"work"
                work.mkdir()
                scope={"operation_id":"native-op","case_id":"synthetic","plan_sha256":"a"*64}
                roles=("A05","A07")
                enrollment=dict(host_id="h",provider_id="codex-app-server",
                    provider_instance="p",roles=list(roles),native_writes=False,
                    provider_acl="READ_ONLY_ENFORCED",expires_at=time.time()+1000)
                bindings,roster,decisions={}, {}, {}
                prompts={}
                for role in roles:
                    b=dict(task_id="test-task",plan_sha256=scope["plan_sha256"],
                        dispatch_id="dispatch-"+role,operation_id=scope["operation_id"],
                        host_id="h",host_enrollment_sha256=content_digest(enrollment),
                        role=role,scope="independent_review")
                    key=content_digest({k:b[k] for k in (
                        "task_id","plan_sha256","dispatch_id","operation_id","host_id")})
                    b["idempotency_key"]=key
                    prompt=role+" independently review "+canonical(scope).decode()
                    roster[key]=dict(binding=b,prompt=prompt)
                    bindings[role]=b
                    decisions[role]=dict(decision="ALLOW",scope_sha256=content_digest(scope),
                        reason="synthetic review "+role,evidence_sha256=["c"*64])
                    prompts[prompt]=role
                calls=[]
                turn_inputs={}
                def start_thread(cwd):
                    calls.append("thread")
                    return "shared-thread" if duplicate else "thread-"+str(len(calls))
                def start_turn(thread,prompt):
                    turn="turn-"+str(len(turn_inputs))
                    turn_inputs[turn]=prompt
                    return turn
                def read_turn(thread,turn):
                    prompt=turn_inputs[turn]
                    role=prompts[prompt]
                    return dict(thread_id=thread,turn_id=turn,status="completed",
                        outputs=[{"text":json.dumps(decisions[role])}],
                        input_sha256=hashlib.sha256(prompt.encode()).hexdigest())
                verified=[]
                def independent_verify(kind,payload):
                    if kind=="ua_native_independent_review_record":
                        verified.append(payload)
                        return payload["provider_receipt"]["host_binding"]["role"]==payload["role"]
                    return True
                auth=ReviewAuthority("a"*64,"b"*64,independent_verify)
                gateway=HostGateway(root/"gateway.db",enrollment=enrollment,roster=roster,
                    authority=auth,client=SimpleNamespace(start_thread=start_thread,
                        start_turn=start_turn,read_turn=read_turn),cwd=work,receipt_key=b"x"*32)
                for role in roles:
                    gateway.invoke_readonly(bindings[role])
                consumer=gateway_native_review_authority(auth,gateway,lambda s:bindings)
                payload=dict(scope=scope,role="A05",audit=dict(
                    request=dict(scope=scope,review=decisions["A05"]),
                    response=dict(review_record=dict(review=decisions["A05"]))))
                if duplicate:
                    with self.assertRaisesRegex(PermissionError,"independent AI worker identities"):
                        consumer.verify("ua_native_independent_review_record",payload)
                else:
                    self.assertTrue(consumer.verify("ua_native_independent_review_record",payload))
                    self.assertEqual(len(verified[0]["independent_provider_identities"]),2)
                    payload["audit"]["request"]["review"]=dict(decisions["A05"],reason="changed")
                    with self.assertRaisesRegex(PermissionError,"differs from actual AI output"):
                        consumer.verify("ua_native_independent_review_record",payload)
                self.assertEqual(len(calls),2)  # reads never dispatch a second turn


    def test_strict_roster_append_after_reopen_preserves_original_receipt(self):
        with TemporaryDirectory() as d:
            root=Path(d); work=root/"work";work.mkdir()
            enrollment=dict(host_id="h",provider_id="codex-app-server",provider_instance="p",
                roles=["A05"],native_writes=False,provider_acl="READ_ONLY_ENFORCED",
                expires_at=time.time()+1000)
            H="a"*64;P="c"*64
            def task(i):
                b=dict(task_id="task",plan_sha256=H,dispatch_id="dispatch-"+str(i),
                       operation_id="op-"+str(i),host_id="h",
                       host_enrollment_sha256=content_digest(enrollment),role="A05",
                       scope="independent_review")
                b["idempotency_key"]=content_digest({k:b[k] for k in (
                    "task_id","plan_sha256","dispatch_id","operation_id","host_id")})
                return b["idempotency_key"],dict(binding=b,prompt="review "+str(i))
            k1,t1=task(1);k2,t2=task(2)
            original={k1:t1};merged=dict(original,**{k2:t2})
            calls=[];inputs={};approvals=[]
            def thread(cwd):
                calls.append("thread")
                return "thread-"+str(len(calls))
            def turn(t,prompt):
                inputs[t]=prompt
                return "turn-"+t
            def read(t,v):
                return dict(thread_id=t,turn_id=v,status="completed",outputs=[],
                    input_sha256=hashlib.sha256(inputs[t].encode()).hexdigest())
            client=SimpleNamespace(start_thread=thread,start_turn=turn,read_turn=read)
            expected=dict(project_sha256=P,enrollment_sha256=content_digest(enrollment),
                previous_roster_sha256=content_digest(original),addition_sha256=content_digest({k2:t2}),
                current_roster_sha256=content_digest(merged),plan_sha256=H,index_sha256=H,
                previous=original,addition={k2:t2})
            allow=[False]
            def verify(kind,payload):
                if kind=="ua_gateway_roster_resume_append":
                    approvals.append(payload)
                    return allow[0] and payload==expected
                return True
            auth=ReviewAuthority(H,H,verify)
            def open_gateway(roster,project=None):
                return HostGateway(root/"gateway.db",enrollment=enrollment,roster=roster,
                    authority=auth,client=client,cwd=work,receipt_key=b"x"*32,
                    append_project_sha256=project)
            g=open_gateway(original)
            receipt=json.loads(g.invoke_readonly(t1["binding"]))
            self.assertTrue(g.verify_receipt(receipt))
            with self.assertRaisesRegex(ValueError,"durable roster changed"):
                open_gateway(merged)
            with self.assertRaisesRegex(ValueError,"resume_append"):
                open_gateway(merged,P)
            self.assertTrue(open_gateway(original).verify_receipt(receipt))
            allow[0]=True
            with self.assertRaisesRegex(ValueError,"changed or removed"):
                open_gateway({k1:dict(t1,prompt="altered"),k2:t2},P)
            with self.assertRaisesRegex(ValueError,"changed or removed"):
                open_gateway({k2:t2},P)
            with self.assertRaisesRegex(ValueError,"resume_append"):
                open_gateway(merged,"d"*64)
            g2=open_gateway(merged,P)
            self.assertEqual(json.loads(g2.lookup_original(t1["binding"])),receipt)
            self.assertTrue(g2.verify_receipt(receipt))
            self.assertEqual(calls,["thread"])
            second=json.loads(g2.invoke_readonly(t2["binding"]))
            self.assertTrue(g2.verify_receipt(second))
            self.assertEqual(calls,["thread","thread"])
            g3=open_gateway(merged,P)
            self.assertTrue(g3.verify_receipt(receipt))
            self.assertTrue(g3.verify_receipt(second))
            self.assertEqual(calls,["thread","thread"])
            self.assertEqual(approvals[-1],expected)



class ConcurrentNativeReview(TestCase):
    """Two separate durable Gateways, controlled providers; no field claim."""
    def _fixture(self, root, *, deny=None, lost=None):
        work=root/"work"; work.mkdir()
        scope=dict(operation_id="native-op",case_id="case",plan_sha256="a"*64)
        auth=ReviewAuthority("a"*64,"b"*64,lambda kind,payload:True)
        gate=Barrier(2,timeout=5)
        gateways,bindings,starts={},{},{}
        def create(role):
            enrollment=dict(host_id="h",provider_id="codex-app-server",
                provider_instance="provider-"+role,roles=[role],native_writes=False,
                provider_acl="READ_ONLY_ENFORCED",expires_at=time.time()+1000)
            b=dict(task_id="task",plan_sha256=scope["plan_sha256"],dispatch_id="dispatch-"+role,
                operation_id=scope["operation_id"],host_id="h",
                host_enrollment_sha256=content_digest(enrollment),role=role,scope="independent_review")
            b["idempotency_key"]=content_digest({k:b[k] for k in
                ("task_id","plan_sha256","dispatch_id","operation_id","host_id")})
            prompt="a04_submit_independent_review "+canonical(scope).decode()
            starts[role]=0
            def start_thread(cwd):
                starts[role]+=1
                return "thread-"+role
            def start_turn(thread,text):
                # Both independent providers must start before either can
                # finish. A sequential dispatcher fails this controlled oracle.
                gate.wait()
                if lost==role:
                    raise TimeoutError("controlled original turn response lost")
                return "turn-"+role
            def read_turn(thread,turn):
                decision=dict(decision="DENY" if deny==role else "ALLOW",
                    scope_sha256=content_digest(scope),reason="controlled "+role,
                    evidence_sha256=["c"*64])
                return dict(thread_id=thread,turn_id=turn,status="completed",
                    input_sha256=hashlib.sha256(prompt.encode()).hexdigest(),
                    outputs=[{"text":json.dumps(decision)}])
            g=HostGateway(root/(role+".db"),enrollment=enrollment,
                roster={b["idempotency_key"]:dict(binding=b,prompt=prompt)},authority=auth,
                client=SimpleNamespace(start_thread=start_thread,start_turn=start_turn,read_turn=read_turn),
                cwd=work,receipt_key=b"x"*32)
            return g,b
        for role in ("A05","A07"):
            gateways[role],bindings[role]=create(role)
        return auth,gateways,bindings,scope,starts

    def test_concurrent_original_reviews_and_replay(self):
        with TemporaryDirectory() as d:
            auth,gs,bs,scope,starts=self._fixture(Path(d))
            first=_gateway_decisions(auth,gs,bs,scope,dispatch=True)
            self.assertEqual(set(first[0]),{"A05","A07"})
            self.assertEqual(first,_gateway_decisions(auth,gs,bs,scope,dispatch=True))
            self.assertEqual(starts,{"A05":1,"A07":1})

    def test_second_invalid_binding_never_starts_first(self):
        with TemporaryDirectory() as d:
            auth,gs,bs,scope,starts=self._fixture(Path(d))
            bs["A07"]=dict(bs["A07"],operation_id="different")
            with self.assertRaisesRegex(PermissionError,"does not bind original"):
                _gateway_decisions(auth,gs,bs,scope,dispatch=True)
            self.assertEqual(starts,{"A05":0,"A07":0})

    def test_independent_denial_cannot_become_allow(self):
        with TemporaryDirectory() as d:
            auth,gs,bs,scope,starts=self._fixture(Path(d),deny="A07")
            for _ in range(2):
                with self.assertRaisesRegex(PermissionError,"did not allow"):
                    _gateway_decisions(auth,gs,bs,scope,dispatch=True)
            self.assertEqual(starts,{"A05":1,"A07":1})

    def test_lost_original_response_retains_other_role_without_replay(self):
        with TemporaryDirectory() as d:
            auth,gs,bs,scope,starts=self._fixture(Path(d),lost="A05")
            with self.assertRaisesRegex(TimeoutError,"original turn response lost"):
                _gateway_decisions(auth,gs,bs,scope,dispatch=True)
            self.assertEqual(gs["A05"]._row(bs["A05"]["idempotency_key"])[1],"RESERVED")
            self.assertEqual(gs["A07"]._row(bs["A07"]["idempotency_key"])[1],"TERMINAL")
            with self.assertRaises(ValueError):
                _gateway_decisions(auth,gs,bs,scope,dispatch=True)
            self.assertEqual(starts,{"A05":1,"A07":1})

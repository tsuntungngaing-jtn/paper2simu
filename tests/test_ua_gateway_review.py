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
from server.ua_native_review import gateway_native_review_authority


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

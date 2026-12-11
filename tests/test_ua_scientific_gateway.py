"""Actual Gateway SQLite/receipt and signed protocol; controlled provider/OS."""
import base64
import hashlib
import json
import socket
import time
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch
from types import SimpleNamespace

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from cryptography.hazmat.primitives.serialization import Encoding,PublicFormat
from server.host_gateway import HostGateway
from server.historical_evidence import canonical
from server.review_authority import ReviewAuthority,content_digest
from server.ua_live_authority import SignedLiveDecisionProducer,PROTOCOL
from server.ua_scientific_gateway import (scientific_prompt,bind_gateway_scientific_evaluator,
    scientific_rubric,parse_scientific_prompt,prepare_live_scientific_evaluator,
    LiveScientificPreparation,bind_current_project_review)
from server.pc10_host_primitives import sha_file

H="a"*64
I="b"*64
ADMIN="S-1-5-21-100-200-300-1001"
WRITER="S-1-5-21-100-200-300-1002"
SERVICE="S-1-5-21-100-200-300-1003"
PROVIDER="S-1-5-21-100-200-300-1004"

class ScientificGatewayTests(TestCase):
    prompt_version=1
    def setUp(self):
        d=TemporaryDirectory();self.addCleanup(d.cleanup);self.root=Path(d.name).resolve()
        self.out=self.root/"out";self.out.mkdir()
        self.workspace=self.root/"evidence";self.workspace.mkdir()
        self.data=self.workspace/"source.json";self.data.write_bytes(b'{"physical":true}')
        self.evidence=[dict(path=str(self.data),sha256=sha_file(self.data))]
        self.enrollment=dict(host_id="h",provider_id="codex-app-server",provider_instance="scientist",
            roles=["A05"],native_writes=False,provider_acl="READ_ONLY_ENFORCED",expires_at=time.time()+300)
        self.obs=dict(pid=77,process_birth_id="123",os_identity=PROVIDER,provider_instance="scientist")
        self.actual=dict(self.obs);self.calls=[];self.base_calls=[];self.mode="ALLOW"
        self.kind="ua_case_trial";self.payload=dict(case="case",candidate="original")
        self.request_sha=content_digest(dict(kind=self.kind,payload=self.payload))
        self.prompt=scientific_prompt(self.kind,self.payload,self.evidence,version=self.prompt_version)
        b=dict(task_id="t",plan_sha256=H,dispatch_id="science",operation_id="op",
               host_id="h",host_enrollment_sha256=content_digest(self.enrollment),
               role="A05",scope="independent_review")
        b["idempotency_key"]=content_digest({k:b[k] for k in ("task_id","plan_sha256","dispatch_id","operation_id","host_id")})
        self.binding=b
        self.provider_authority=ReviewAuthority(H,I,lambda k,p:True)
        self.base=ReviewAuthority(H,I,lambda k,p:self.base_calls.append(k) or False)
        self.client=SimpleNamespace(start_thread=self.start,start_turn=self.turn,read_turn=self.read)
        self.gateway=HostGateway(self.root/"gateway.sqlite",enrollment=self.enrollment,
            roster={b["idempotency_key"]:dict(binding=b,prompt=self.prompt)},
            authority=self.provider_authority,client=self.client,cwd=self.workspace,
            receipt_key=b"x"*32,isolation_admission=dict(observation=self.obs))
    def start(self,cwd):
        self.calls.append("start");return "thread"
    def turn(self,thread,prompt):
        self.calls.append("turn")
        if self.mode=="LOST":raise OSError("original response unknown")
        return "turn"
    def read(self,thread,turn):
        self.calls.append("read")
        decision=dict(decision=self.mode if self.mode!="FORGED" else "ALLOW",
            scope_sha256=self.request_sha if self.mode!="FORGED" else "f"*64,
            reason="controlled independent judgement",evidence_sha256=[self.evidence[0]["sha256"]])
        if self.prompt_version==2:
            states={"DENY":"CONTRADICTED","HOLD":"INSUFFICIENT","CONFLICT":"INSUFFICIENT"}
            decision["decision"]="ALLOW" if self.mode in {"CONFLICT","MISSING","UNCITED","FOREIGN","DUPLICATE"} else decision["decision"]
            decision["findings"]=[dict(criterion=row["criterion"],
                status=states.get(self.mode,"SUPPORTED"),evidence_sha256=[self.evidence[0]["sha256"]],
                locator="field physical",reason="controlled finding") for row in scientific_rubric(self.kind)]
            if self.mode=="MISSING":decision["findings"].pop()
            if self.mode=="UNCITED":decision["findings"][0]["locator"]=""
            if self.mode=="FOREIGN":decision["findings"][0]["evidence_sha256"]=["f"*64]
        output=json.dumps(decision)
        if self.mode=="DUPLICATE":output=output[:-1]+',"decision":"ALLOW"}'
        return dict(thread_id=thread,turn_id=turn,status="completed",
            outputs=[dict(text=output)],input_sha256=hashlib.sha256(self.prompt.encode()).hexdigest())
    def bind(self,**kwargs):
        return bind_gateway_scientific_evaluator(self.base,self.gateway,service_sid=SERVICE,
            writer_sids={WRITER},administrator_sid=ADMIN,native_roots=[self.out],
            observe_process=lambda client:dict(self.actual),protect=lambda p,sid:Path(p),**kwargs)
    def prepare_live(self):
        return prepare_live_scientific_evaluator(self.base,self.gateway,recheck=lambda:True,
            service_sid=SERVICE,writer_sids={WRITER},administrator_sid=ADMIN,native_roots=[self.out],
            observe_process=lambda client:dict(self.actual),protect=lambda p,sid:Path(p))

    def test_prepared_live_rechecks_current_facts_without_provider_readback(self):
        checks=[]; flags=dict(provider=True,isolation=True)
        def verify(kind,payload):
            if kind=="round12_worker_receipt":
                checks.append(kind)
                if not flags["provider"]:
                    raise AssertionError("blocking provider readback inside live challenge")
            if kind=="round13_active_isolation":
                return flags["isolation"]
            return True
        self.gateway.authority=ReviewAuthority(H,I,verify)
        live=self.prepare_live()
        self.assertEqual(checks,["round12_worker_receipt"])
        flags["provider"]=False
        with patch.object(self.gateway,"dispatch_or_lookup",side_effect=AssertionError("live dispatch forbidden")):
            self.assertIs(live.verify(self.kind,self.payload),True)
        self.assertEqual(checks,["round12_worker_receipt"])
        self.assertEqual(self.calls,["start","turn","read"])
        flags["isolation"]=False
        self.assertIsNone(live.verify(self.kind,self.payload))
        flags["isolation"]=True
        self.actual["process_birth_id"]="changed"
        self.assertIsNone(live.verify(self.kind,self.payload))

    def test_prepared_live_rejects_terminal_receipt_without_authenticated_proof(self):
        allowed=[False]
        self.gateway.authority=ReviewAuthority(H,I,
            lambda kind,payload:allowed[0] if kind=="round12_worker_receipt" else True)
        live=self.prepare_live()
        self.assertEqual(self.gateway._row(self.binding["idempotency_key"])[1],"TERMINAL")
        allowed[0]=True
        # Terminal bytes alone are insufficient; no late provider lookup
        # or permission inheritance inside the 30-second challenge.
        self.assertIsNone(live.verify(self.kind,self.payload))
        self.assertEqual(self.calls,["start","turn","read"])

    def test_pending_original_turn_recovers_outside_live_challenge(self):
        self.mode="LOST"
        def verify(kind,payload):
            if kind=="round13_thread_only_binding":
                return self.gateway.verify_original_thread_binding(payload)
            return True
        self.gateway.authority=ReviewAuthority(H,I,verify)
        preparation=LiveScientificPreparation(self.base,self.gateway,recheck=lambda:True,
            service_sid=SERVICE,writer_sids={WRITER},administrator_sid=ADMIN,native_roots=[self.out],
            observe_process=lambda client:dict(self.actual),protect=lambda p,sid:Path(p))
        preparation.refresh()
        self.assertTrue(preparation.pending)
        self.assertIsNone(preparation.authority.verify(self.kind,self.payload))
        self.assertEqual(self.calls,["start","turn"])
        self.mode="ALLOW"
        self.client.discover_original_turn=lambda thread:self.read(thread,"turn")
        with patch.object(self.gateway,"invoke_readonly",side_effect=AssertionError("original turn must not replay")):
            preparation.refresh()
            self.assertFalse(preparation.pending)
            self.assertIs(preparation.authority.verify(self.kind,self.payload),True)
        self.assertEqual(self.calls.count("start"),1)
        self.assertEqual(self.calls.count("turn"),1)
        self.assertEqual(self.gateway._row(self.binding["idempotency_key"])[1],"TERMINAL")
        with patch.object(self.gateway,"dispatch_or_lookup",side_effect=AssertionError("terminal must not refresh")):
            preparation.refresh()
        self.assertFalse(preparation.pending)

    def test_project_live_scope_and_independent_denial(self):
        from server.ua_case_cycle import APPEND_SCHEMA,project_sha256
        project=dict(schema="ua-case-cycle/1",project_id="p",plan_sha256=H)
        config=dict(project=project,project_grant_receipt={"path":"original","sha256":H},
                    project_grant_trust={"path":"trust","sha256":I})
        payload=dict(project_sha256=project_sha256(project),receipt=config["project_grant_receipt"],
                     trust=config["project_grant_trust"])
        valid=[True];decision=[True]
        evaluator=bind_current_project_review(ReviewAuthority(H,I,lambda k,p:decision[0]),
            config,recheck=lambda:valid[0])
        self.assertIs(evaluator.verify("ua_project_grant_live",payload),True)
        self.assertIsNone(evaluator.verify("ua_project_grant_live",dict(payload,receipt={})))
        decision[0]=False
        self.assertIs(evaluator.verify("ua_project_grant_live",payload),False)
        valid[0]=False
        self.assertIsNone(evaluator.verify("ua_project_grant_live",payload))

    def test_thread_only_binding_rejects_forged_start_intent(self):
        self.mode="LOST"
        with self.assertRaises(OSError):self.gateway.dispatch_or_lookup(self.binding)
        self.mode="ALLOW"
        self.client.discover_original_turn=lambda thread:self.read(thread,"turn")
        key=self.binding["idempotency_key"]
        with self.gateway._db() as conn:
            intent=json.loads(conn.execute("SELECT intent FROM start_intents WHERE k=?",(key,)).fetchone()[0])
        proof=dict(original_start_intent=intent,provider_readback=self.read("thread","turn"),
            enrollment_sha256=content_digest(self.enrollment))
        self.assertTrue(self.gateway.verify_original_thread_binding(proof))
        self.assertFalse(self.gateway.verify_original_thread_binding(dict(proof,
            original_start_intent=dict(intent,attempted_at=intent["attempted_at"]-1))))
        self.assertFalse(self.gateway.verify_original_thread_binding(dict(proof,
            provider_readback=dict(proof["provider_readback"],turn_id="foreign"))))
        self.assertIsNone(self.gateway._row(key)[3])

    def test_live_lookup_only_never_dispatches_and_uses_original_terminal(self):
        live=self.bind(receipt_only=True)
        self.assertIsNone(live.verify(self.kind,self.payload))
        self.assertEqual(self.calls,[])
        self.assertIs(self.bind().verify(self.kind,self.payload),True)
        with patch.object(self.gateway,"dispatch_or_lookup",side_effect=AssertionError("live dispatch forbidden")):
            self.assertIs(live.verify(self.kind,self.payload),True)
        self.assertEqual(self.calls,["start","turn","read"])
        self.data.write_bytes(b"drift")
        self.assertIsNone(live.verify(self.kind,self.payload))
    def test_live_lookup_only_does_not_resubmit_unresolved_original(self):
        self.mode="LOST"
        self.assertIsNone(self.bind().verify(self.kind,self.payload))
        self.assertIsNone(self.bind(receipt_only=True).verify(self.kind,self.payload))
        self.assertEqual(self.calls,["start","turn"])
    def test_actual_gateway_allow_and_original_readback_no_replay(self):
        a=self.bind()
        self.assertIs(a.verify(self.kind,self.payload),True)
        self.assertIs(a.verify(self.kind,self.payload),True)
        self.assertEqual(self.calls,["start","turn","read"])
        self.assertIsNone(a.verify(self.kind,dict(self.payload,candidate="different")))
        self.assertEqual(self.calls,["start","turn","read"])
        self.assertFalse(a.verify("ua_project_grant_live",{}))
        self.assertEqual(self.base_calls,["ua_project_grant_live"])
        self.data.write_bytes(b"changed")
        self.assertIsNone(a.verify(self.kind,self.payload))
        self.assertEqual(self.calls,["start","turn","read"])
    def test_deny_is_signed_and_not_converted_to_allow(self):
        self.mode="DENY"
        evaluator=self.bind()
        key=Ed25519PrivateKey.generate()
        trust=dict(host_id=socket.gethostname().casefold(),resource_id="r",principals={
            "independent":dict(role="independent_reviewer",public_key=base64.b64encode(
                key.public_key().public_bytes(Encoding.Raw,PublicFormat.Raw)).decode())})
        enrollment=dict(pipe=r"\\.\pipe\Paper2Simu-A04-science",
            server_identity=dict(sid=SERVICE,pid=99,birth_ns=1),principal="independent",
            allowed_kinds=[self.kind],timeout_seconds=3)
        producer=SignedLiveDecisionProducer(enrollment=enrollment,trust=trust,administrator_sid=ADMIN,
            project_sha256="c"*64,plan_sha256=H,index_sha256=I,resource_id="r",
            source_sha256="d"*64,private_key=key,evaluator=evaluator,recheck=lambda:True)
        request=dict(protocol=PROTOCOL,scope=producer.scope,kind=self.kind,payload=self.payload,
                     nonce="a"*64,requested_ns=time.time_ns())
        response=producer.respond(request,observe_peer=lambda:dict(role="A04",sid=WRITER))
        self.assertEqual(response["statement"]["decision"],"DENY")
        key.public_key().verify(base64.b64decode(response["signature"]),canonical(response["statement"]))
        self.assertIs(evaluator.verify(self.kind,self.payload),False)
        self.assertEqual(self.calls,["start","turn","read"])
    def test_forged_scope_holds(self):
        self.mode="FORGED"
        self.assertIsNone(self.bind().verify(self.kind,self.payload))
    def test_lost_original_turn_holds_without_replay(self):
        self.mode="LOST";a=self.bind()
        self.assertIsNone(a.verify(self.kind,self.payload))
        self.assertIsNone(a.verify(self.kind,self.payload))
        self.assertEqual(self.calls,["start","turn"])
    def test_writer_provider_denied_and_identity_drift_holds(self):
        self.actual["os_identity"]=WRITER
        self.gateway.isolation_admission["observation"]["os_identity"]=WRITER
        with self.assertRaises(PermissionError):self.bind()
        self.actual=dict(self.obs)
        self.gateway.isolation_admission["observation"]=dict(self.obs)
        a=self.bind();self.actual["process_birth_id"]="changed"
        self.assertIsNone(a.verify(self.kind,self.payload))
        self.assertEqual(self.calls,[])
    def test_provenance_veto_holds(self):
        self.gateway.authority=ReviewAuthority(H,I,lambda k,p:k!="round12_worker_receipt")
        self.assertIsNone(self.bind().verify(self.kind,self.payload))


class ScientificRubricTests(ScientificGatewayTests):
    prompt_version=2
    def test_exact_versioned_rubric(self):
        doc=parse_scientific_prompt(self.prompt)
        self.assertEqual(doc["version"],2)
        self.assertEqual(doc["criteria"],scientific_rubric(self.kind))
        with self.assertRaises(PermissionError):
            parse_scientific_prompt(self.prompt.replace("Candidate preserves","Candidate ignores"))
        old=scientific_prompt(self.kind,self.payload,self.evidence,version=1)
        self.assertNotIn("version",parse_scientific_prompt(old))
    def test_insufficient_evidence_is_hold(self):
        self.mode="HOLD"
        self.assertIsNone(self.bind().verify(self.kind,self.payload))
        self.assertEqual(self.calls,["start","turn","read"])
    def test_conflicting_allow_holds(self):
        self.mode="CONFLICT"
        self.assertIsNone(self.bind().verify(self.kind,self.payload))
    def test_missing_criterion_holds(self):
        self.mode="MISSING"
        self.assertIsNone(self.bind().verify(self.kind,self.payload))
    def test_unlocated_finding_holds(self):
        self.mode="UNCITED"
        self.assertIsNone(self.bind().verify(self.kind,self.payload))
    def test_foreign_evidence_holds(self):
        self.mode="FOREIGN"
        self.assertIsNone(self.bind().verify(self.kind,self.payload))
    def test_duplicate_json_field_holds(self):
        self.mode="DUPLICATE"
        self.assertIsNone(self.bind().verify(self.kind,self.payload))

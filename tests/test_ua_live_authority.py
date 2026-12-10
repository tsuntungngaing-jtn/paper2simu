"""Actual Ed25519 decisions; controlled local transport, no real site issuer."""
import base64
import hashlib
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import socket
import time
from unittest import TestCase
from unittest.mock import patch
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from cryptography.hazmat.primitives.serialization import Encoding,PublicFormat
from server.historical_evidence import canonical
from server.review_authority import content_digest, ReviewAuthority
from server.ua_live_authority import SignedLiveVerifier,SignedLiveDecisionProducer,PROTOCOL,bind_protected_host_configuration,open_live_authority


class LiveAuthority(TestCase):
    def test_exact_signed_challenge_deny_replay_and_revocation(self):
        key=Ed25519PrivateKey.generate()
        trust=dict(host_id=socket.gethostname().casefold(),resource_id="r",principals={
            "independent":dict(role="independent_reviewer",public_key=base64.b64encode(
                key.public_key().public_bytes(Encoding.Raw,PublicFormat.Raw)).decode())})
        enrollment=dict(pipe=r"\\.\pipe\Paper2Simu-A04-live-review",
            server_identity=dict(sid="S-1-5-21-100-200-300-1001",pid=99,birth_ns=1),
            principal="independent",allowed_kinds=["native_clock_event"],timeout_seconds=.2)
        calls=[]; prior=[]; mode=["allow"]; enrolled=[True]
        def exchange(pipe,identity,request):
            self.assertEqual(pipe,enrollment["pipe"])
            self.assertEqual(identity,enrollment["server_identity"])
            calls.append(request)
            if mode[0]=="replay":
                return prior[0]
            at=time.time_ns()
            statement=dict(protocol=PROTOCOL,request_sha256=content_digest(request),
                principal="independent",decision="DENY" if mode[0]=="deny" else "ALLOW",
                issued_ns=at,expires_ns=at+1_000_000_000)
            if mode[0]=="expired":
                statement["expires_ns"]=at
            signature=base64.b64encode(key.sign(canonical(statement))).decode()
            if mode[0]=="changed":
                statement["request_sha256"]="0"*64
            response=dict(statement=statement,signature=signature)
            prior.append(response)
            return response
        verifier=SignedLiveVerifier(enrollment=enrollment,trust=trust,administrator_sid="S-1-5-21-100-200-300-1002",
            project_sha256="a"*64,plan_sha256="b"*64,index_sha256="c"*64,resource_id="r",
            source_sha256="d"*64,recheck=lambda:enrolled[0],exchange=exchange)
        verify=verifier.authority.verify
        self.assertTrue(verify("native_clock_event",{"operation":"original"}))
        for state in ("deny","replay","expired","changed"):
            mode[0]=state
            self.assertFalse(verify("native_clock_event",{"operation":"original"}))
        self.assertEqual(len({c["nonce"] for c in calls}),len(calls))
        count=len(calls)
        self.assertFalse(verify("native_a04_write_grant",{}))
        enrolled[0]=False
        self.assertFalse(verify("native_clock_event",{}))
        self.assertEqual(len(calls),count)
        enrolled[0]=True
        def failure(*args):
            raise OSError("lost response")
        verifier.exchange=failure
        self.assertFalse(verify("native_clock_event",{}))
        self.assertTrue(verifier.fenced)
        verifier.exchange=exchange
        self.assertFalse(verify("native_clock_event",{}))
        self.assertEqual(len(calls),count)


    def test_actual_producer_consumer_protocol_and_independent_decisions(self):
        key=Ed25519PrivateKey.generate()
        trust=dict(host_id=socket.gethostname().casefold(),resource_id="r",principals={
            "independent":dict(role="independent_reviewer",public_key=base64.b64encode(
                key.public_key().public_bytes(Encoding.Raw,PublicFormat.Raw)).decode())})
        enrollment=dict(pipe=r"\\.\pipe\Paper2Simu-A04-live-review",
            server_identity=dict(sid="S-1-5-21-100-200-300-1001",pid=99,birth_ns=1),
            principal="independent",allowed_kinds=["native_clock_event"],timeout_seconds=3)
        args=dict(enrollment=enrollment,trust=trust,administrator_sid="S-1-5-21-100-200-300-1002",
            project_sha256="a"*64,plan_sha256="b"*64,index_sha256="c"*64,resource_id="r",
            source_sha256="d"*64)
        peer=dict(role="A04",sid="S-1-5-21-100-200-300-1003",pid=11,birth_ns=1)
        decisions=[]; replies=[]; mode=["allow"]; current=[True]; changed=[False]
        def evaluate(kind,payload):
            decisions.append((kind,dict(payload)))
            if mode[0]=="error":
                raise RuntimeError("independent backend unavailable")
            if mode[0]=="mutate":
                payload["operation"]="changed"
                return True
            if mode[0]=="revoke":
                current[0]=False
                return True
            if mode[0]=="peer":
                changed[0]=True
                return True
            return {"allow":True,"deny":False,"hold":None,"truthy":1}[mode[0]]
        evaluator=ReviewAuthority("b"*64,"c"*64,evaluate)
        producer=SignedLiveDecisionProducer(**args,private_key=key,evaluator=evaluator,
            recheck=lambda:current[0])
        def observe():
            return dict(peer,pid=12) if changed[0] else dict(peer)
        def exchange(pipe,identity,request):
            self.assertEqual(identity,enrollment["server_identity"])
            response=producer.respond(request,observe_peer=observe)
            replies.append(response)
            return response
        consumer=SignedLiveVerifier(**args,recheck=lambda:True,exchange=exchange)
        self.assertTrue(consumer.authority.verify("native_clock_event",{"operation":"original"}))
        self.assertEqual(replies[-1]["statement"]["decision"],"ALLOW")
        for name,decision in (("deny","DENY"),("hold","HOLD"),("truthy","HOLD"),("error","HOLD")):
            mode[0]=name
            self.assertFalse(consumer.authority.verify("native_clock_event",{"operation":"original"}))
            self.assertEqual(replies[-1]["statement"]["decision"],decision)
        mode[0]="mutate"
        self.assertTrue(consumer.authority.verify("native_clock_event",{"operation":"original"}))
        self.assertEqual(decisions[-1][1],{"operation":"original"})
        count=len(decisions)
        self.assertFalse(consumer.authority.verify("outside_scope",{}))
        self.assertEqual(len(decisions),count)
        for name in ("revoke","peer"):
            mode[0]=name
            request=dict(protocol=PROTOCOL,scope=producer.scope,kind="native_clock_event",
                payload={"operation":"original"},nonce="e"*64,requested_ns=time.time_ns())
            with self.assertRaisesRegex(PermissionError,"changed during review"):
                producer.respond(request,observe_peer=observe)
            current[0]=True;changed[0]=False
        with self.assertRaisesRegex(PermissionError,"signing key"):
            SignedLiveDecisionProducer(**args,private_key=Ed25519PrivateKey.generate(),
                evaluator=evaluator,recheck=lambda:True)
        with self.assertRaisesRegex(PermissionError,"evaluator"):
            SignedLiveDecisionProducer(**args,private_key=key,evaluator=None,recheck=lambda:True)
        mode[0]="allow"
        now=time.time_ns()
        request=dict(protocol=PROTOCOL,scope=producer.scope,kind="native_clock_event",
            payload={},nonce="e"*64,requested_ns=now)
        count=len(decisions)
        for invalid in (dict(request,scope=dict(producer.scope,resource_id="other")),
                        dict(request,kind="outside_scope"),
                        dict(request,requested_ns=now-10_000_000_000),
                        dict(request,nonce="bad"),
                        dict(request,decision="ALLOW")):
            with self.assertRaises(PermissionError):
                producer.respond(invalid,observe_peer=observe)
        with self.assertRaises(PermissionError):
            producer.respond(request,observe_peer=lambda:dict(peer,sid=enrollment["server_identity"]["sid"]))
        self.assertEqual(len(decisions),count)

    def test_protected_host_configuration_fact_does_not_require_external_decision(self):
        with TemporaryDirectory() as tmp:
            path=Path(tmp)/"host.json"
            raw=b'{"flag":true,"name":"original"}'
            path.write_bytes(raw)
            config=json.loads(raw)
            calls=[]
            denied=[False]
            def protect(p,sid):
                if denied[0]:
                    raise PermissionError("controlled ACL denial")
                return Path(p)
            def evaluate(kind,payload):
                calls.append((kind,payload))
                return False
            external=ReviewAuthority("a"*64,"b"*64,evaluate)
            routed=bind_protected_host_configuration(external,path,hashlib.sha256(raw).hexdigest(),
                "controlled-admin",protect=protect)
            kind="ua_production_host_configuration"
            self.assertTrue(routed.verify(kind,config))
            self.assertFalse(routed.verify(kind,dict(config,flag=1)))
            self.assertFalse(routed.verify(kind,dict(config,name="different")))
            path.write_bytes(raw+b"\n")
            self.assertFalse(routed.verify(kind,config))
            path.write_bytes(raw)
            denied[0]=True
            self.assertFalse(routed.verify(kind,config))
            denied[0]=False
            path.unlink()
            self.assertFalse(routed.verify(kind,config))
            self.assertEqual(calls,[])
            for other in ("ua_project_grant_live","ua_native_independent_review_record","outside_scope"):
                self.assertFalse(routed.verify(other,{}))
            self.assertEqual([k for k,_ in calls],
                ["ua_project_grant_live","ua_native_independent_review_record","outside_scope"])
            # An otherwise permissive independent backend cannot override a bad configuration.
            path.write_bytes(raw)
            permissive=bind_protected_host_configuration(
                ReviewAuthority("a"*64,"b"*64,lambda k,p:True),
                path,hashlib.sha256(raw).hexdigest(),"controlled-admin",protect=protect)
            self.assertFalse(permissive.verify(kind,dict(config,name="different")))
            self.assertFalse(permissive.verify(kind,{"path":str(path)}))


    def test_consumer_rechecks_original_commissioning_receipts_and_expiry(self):
        # Controlled protected-reader and transport, real protocol signature.
        # No production enrollment or private key is generated by the host.
        key=Ed25519PrivateKey.generate()
        host=socket.gethostname().casefold()
        admin="S-1-5-21-100-200-300-1002"
        trust=dict(host_id=host,resource_id="r",principals={
            "independent":dict(role="independent_reviewer",public_key=base64.b64encode(
                key.public_key().public_bytes(Encoding.Raw,PublicFormat.Raw)).decode())})
        enrollment=dict(pipe=r"\\.\pipe\Paper2Simu-A04-live-review",
            server_identity=dict(sid="S-1-5-21-100-200-300-1001",pid=99,birth_ns=1),
            principal="independent",allowed_kinds=["ua_project_grant_live"],timeout_seconds=3)
        expiry=2_000_000_000
        packet=dict(statement=dict(live_authority=enrollment,project_sha256="a"*64,
            plan_sha256="b"*64,resource_id="r",source_sha256="d"*64,expires_ns=expiry))
        refs={k:k for k in ("project_grant_trust","project_grant_receipt","resource_receipt","recovery_trust")}
        retained=dict(project_grant_trust=trust,project_grant_receipt={"grant":"original"},
                      resource_receipt={"resource":"original"},recovery_trust={"recovery":"original"})
        records=dict(retained,commissioning=packet)
        now=[1_000_000_000]; calls=[]; change=[None]
        def read(ref):
            return records[ref]
        def exchange(pipe,identity,request):
            calls.append(request)
            at=now[0]
            statement=dict(protocol=PROTOCOL,request_sha256=content_digest(request),
                principal="independent",decision="ALLOW",issued_ns=at,expires_ns=at+2_000_000_000)
            if change[0]=="expire":
                now[0]=expiry
            elif change[0] is not None:
                records[change[0]]={"changed":True}
            return dict(statement=statement,signature=base64.b64encode(
                key.sign(canonical(statement))).decode())
        def verifier(**kwargs):
            return SignedLiveVerifier(**kwargs,exchange=exchange)
        with patch("server.ua_commissioning_authority.read_commissioning",
                   return_value=(packet,trust,refs,retained,read)), \
             patch("server.ua_live_authority.local_process_identity",
                   return_value={"sid":"S-1-5-21-100-200-300-1003"}), \
             patch("server.ua_live_authority.SignedLiveVerifier",side_effect=verifier):
            authority=open_live_authority(refs,{},admin,"commissioning",
                index_sha256="c"*64,now_ns=lambda:now[0])
        kind="ua_project_grant_live"
        self.assertTrue(authority.verify(kind,{}))
        for ref in (*refs,"commissioning"):
            with self.subTest(ref=ref):
                original=records[ref]
                count=len(calls)
                records[ref]={"changed":True}
                self.assertFalse(authority.verify(kind,{}))
                self.assertEqual(len(calls),count)
                records[ref]=original
                change[0]=ref
                self.assertFalse(authority.verify(kind,{}))
                self.assertEqual(len(calls),count+1)
                change[0]=None
                records[ref]=original
                self.assertTrue(authority.verify(kind,{}))
        count=len(calls)
        now[0]=expiry
        self.assertFalse(authority.verify(kind,{}))
        self.assertEqual(len(calls),count)
        now[0]=expiry-1
        change[0]="expire"
        self.assertFalse(authority.verify(kind,{}))
        self.assertEqual(len(calls),count+1)


    def test_independent_service_checks_clock_facts_without_scientific_evaluator(self):
        from server.ua_live_authority import bind_protected_clock_observations
        from server.ua_production_host import APPEND_HOST_SCHEMA
        from server.ua_case_cycle import APPEND_SCHEMA
        from server.pc10_host_primitives import sha_file
        from server.review_authority import content_digest
        from unittest.mock import patch
        with TemporaryDirectory() as d:
            root=Path(d).resolve(); out=root/"output";out.mkdir()
            evidence=root/"clock";evidence.mkdir()
            sid="S-1-5-21-100-200-300-1004";admin="S-1-5-21-100-200-300-1002"
            peer=dict(role="A04",worker_id="actor",session_id="session",endpoint_id="endpoint",
                      sid=sid,pid=123,birth_ns=1)
            scope=dict(operation_id="op",case_id="case",resource_id="resource",plan_sha256="a"*64,
                       actor_id="actor",session_id="session",endpoint_id="endpoint",output_root=str(out))
            trial=dict(scope=scope,native_run_id="run")
            policy=dict(a04_peer=peer,resource_id="resource",case_id="case",plan_sha256="a"*64)
            policy_path=root/"policy.json";policy_path.write_bytes(canonical(policy))
            config=dict(schema=APPEND_HOST_SCHEMA,project=dict(schema=APPEND_SCHEMA,plan_sha256="a"*64,
                cases=[dict(case_id="case",clock_contract_sha256="b"*64,trials=[trial])]),
                worker_python="",worker_python_sha256="",source_sha256="",a04_registry="",
                operations={"op":dict(review_policy=str(policy_path),clock_evidence_root=str(evidence))},
                resource_receipt={},recovery_trust={},project_grant_receipt={},project_grant_trust={})
            path=root/"config.json";path.write_bytes(canonical(config))
            calls=[]
            def independent(kind,payload):
                calls.append(kind)
                return kind in {"native_clock_event","ua_native_independent_review_record"}
            base=ReviewAuthority("a"*64,"c"*64,independent)
            verify=bind_protected_clock_observations(base,path,sha_file(path),admin,
                protect=lambda p,sid:Path(p),now_ns=lambda:100).verify
            obs=dict(phase="call_return",call_start_ns=10,call_end_ns=20,at_ns=21,
                     call_start_mono_ns=100,call_end_mono_ns=110,nonce="held")
            event=dict(operation_id="op",native_run_id="run",at_ns=20,call_start_ns=10,
                       elapsed_mono_ns=10,evidence_sha256=content_digest(obs))
            payload=dict(contract_sha256="b"*64,phase="end",event=event)
            receipt=evidence/("clock-"+content_digest(payload)+".json")
            row=dict(kind="native_clock_event",payload=payload,observation=obs,
                     host={k:peer[k] for k in ("sid","pid","birth_ns")},recorded_ns=22)
            receipt.write_bytes(canonical(row))
            self.assertTrue(verify("native_clock_event",payload))
            self.assertEqual(calls,[])
            # A present corrupt receipt cannot fall through to the permissive
            # reconciliation evaluator. An altered duration changes the digest
            # and must not be accepted on the ordinary receipt path.
            receipt.write_bytes(canonical(dict(row,host=dict(row["host"],pid=456))))
            self.assertFalse(verify("native_clock_event",payload))
            self.assertEqual(calls,[])
            receipt.write_bytes(canonical(dict(row,observation=dict(obs,call_end_mono_ns=111))))
            self.assertFalse(verify("native_clock_event",payload))
            self.assertFalse(verify("native_clock_event",dict(payload,contract_sha256="d"*64)))
            self.assertEqual(calls,[])
            receipt.write_bytes(canonical(row))
            self.assertTrue(verify("native_clock_event",payload))
            # Terminal decisions and absent ordinary receipts remain the
            # independent evaluator's responsibility, never automatic ALLOW.
            self.assertTrue(verify("native_clock_event",dict(payload,phase="terminal")))
            receipt.unlink()
            self.assertTrue(verify("native_clock_event",payload))
            self.assertTrue(verify("ua_native_independent_review_record",{}))
            self.assertEqual(calls,["native_clock_event","native_clock_event","ua_native_independent_review_record"])
            path.write_bytes(b"changed config")
            self.assertFalse(verify("native_clock_event",payload))

    def test_first_clock_contract_deterministic_and_no_history_reset(self):
        from server.ua_live_authority import bind_protected_first_clock_contract
        from server.ua_production_host import APPEND_HOST_SCHEMA
        from server.ua_case_cycle import APPEND_SCHEMA,_first_clock_contract
        from server.pc10_host_primitives import sha_file
        from types import SimpleNamespace
        with TemporaryDirectory() as d:
            root=Path(d).resolve();out=root/"out";out.mkdir()
            ledger=root/"coordinator.sqlite";ledger.write_bytes(b"controlled original identity")
            peer=dict(role="A04",worker_id="writer",session_id="session",endpoint_id="endpoint",sid="writer")
            scope=dict(operation_id="op",actor_id="writer",session_id="session",endpoint_id="endpoint",
                       output_root=str(out))
            policy=root/"policy.json";policy.write_bytes(canonical(dict(a04_peer=peer,resource_id="r",
                case_id="case",plan_sha256="a"*64)))
            case=dict(case_id="case",clock_origin="FIRST",clock_contract_sha256="b"*64,
                      trials=[dict(scope=scope)])
            config=dict(schema=APPEND_HOST_SCHEMA,project=dict(schema=APPEND_SCHEMA,plan_sha256="a"*64,
                resource_id="r",cases=[case]),worker_python="",worker_python_sha256="",source_sha256="",
                a04_registry="",operations={"op":dict(review_policy=str(policy))},
                resource_receipt={},recovery_trust={},project_grant_receipt={},project_grant_trust={})
            path=root/"config.json";path.write_bytes(canonical(config))
            calls=[]
            base=ReviewAuthority("a"*64,"c"*64,lambda k,p: calls.append(k) or True)
            verify=bind_protected_first_clock_contract(base,path,sha_file(path),"admin",ledger,
                protect=lambda p,sid:Path(p)).verify
            original=ledger.read_bytes()
            contract=_first_clock_contract(case,SimpleNamespace(path=ledger,resource_id="r"))
            self.assertTrue(verify("native_clock_initialize",contract))
            for change in (dict(budget_seconds=14401),dict(history=[{"fake":True}]),
                           dict(coordinator_identity="d"*64),dict(case_id="other")):
                self.assertFalse(verify("native_clock_initialize",dict(contract,**change)))
            self.assertEqual(calls,[])
            self.assertEqual(ledger.read_bytes(),original)
            self.assertTrue(verify("ua_native_independent_review_record",{}))
            self.assertEqual(calls,["ua_native_independent_review_record"])
            path.write_bytes(b"changed")
            self.assertFalse(verify("native_clock_initialize",contract))


    def test_explicit_stable_service_enrollment_restarts_without_new_commissioning(self):
        from server.ua_live_authority import (open_live_decision_producer,
            STABLE_SERVICE_IDENTITY,validate_enrollment)
        key=Ed25519PrivateKey.generate();sid="S-1-5-21-100-200-300-1001"
        admin="S-1-5-21-100-200-300-1002"
        trust=dict(host_id=socket.gethostname().casefold(),resource_id="r",principals={
            "independent":dict(role="independent_reviewer",public_key=base64.b64encode(
                key.public_key().public_bytes(Encoding.Raw,PublicFormat.Raw)).decode())})
        enrollment=dict(pipe=r"\\.\pipe\Paper2Simu-A04-live-review",server_identity=dict(sid=sid),
            identity_mode=STABLE_SERVICE_IDENTITY,principal="independent",
            allowed_kinds=["ua_project_grant_live"],timeout_seconds=3)
        packet=dict(statement=dict(live_authority=enrollment,project_sha256="a"*64,plan_sha256="b"*64,
            resource_id="r",source_sha256="d"*64,expires_ns=10_000_000_000))
        now=lambda:1_000_000_000
        read=lambda ref:packet
        instance=[dict(sid=sid,pid=99,birth_ns=1)]
        authority=ReviewAuthority("b"*64,"c"*64,lambda k,p:True)
        with patch("server.ua_commissioning_authority.read_commissioning",
                   return_value=(packet,trust,{}, {},read)), \
             patch("server.ua_live_authority.local_process_identity",side_effect=lambda pid:dict(instance[0])):
            first=open_live_decision_producer({}, {},admin,"commissioning",evaluator=authority,
                private_key=key,now_ns=now)
            self.assertTrue(first._recheck())
            instance[0]=dict(sid=sid,pid=100,birth_ns=2)
            self.assertFalse(first._recheck())
            second=open_live_decision_producer({}, {},admin,"commissioning",evaluator=authority,
                private_key=key,now_ns=now)
            self.assertTrue(second._recheck())
            instance[0]["sid"]="S-1-5-21-100-200-300-1003"
            self.assertFalse(second._recheck())
            with self.assertRaises(PermissionError):
                open_live_decision_producer({}, {},admin,"commissioning",evaluator=authority,
                    private_key=key,now_ns=now)
        legacy=dict(enrollment);del legacy["identity_mode"]
        with self.assertRaises(PermissionError):
            validate_enrollment(legacy,trust,admin)

    def test_stable_live_pipe_binds_actual_instance_before_and_after_exchange(self):
        import sys
        from unittest.mock import Mock
        from server.a04_pipe_host import call_stable_live_pipe
        sid="S-1-5-21-100-200-300-1001"
        instance=dict(sid=sid,pid=7,birth_ns=1)
        handle=Mock();win=Mock();win.CreateFile.return_value=handle
        pipe=r"\\.\pipe\Paper2Simu-A04-live-review"
        with patch.dict(sys.modules,{"win32file":win}), \
             patch("server.a04_windows_peer.observe_pipe_server",side_effect=[instance,instance]) as peer, \
             patch("server.a04_pipe_host.send") as send, \
             patch("server.a04_pipe_host.receive",return_value={"controlled":True}):
            self.assertEqual(call_stable_live_pipe(pipe,{"sid":sid},{"request":True}),{"controlled":True})
            self.assertEqual(peer.call_count,2)
            send.assert_called_once()
        with patch.dict(sys.modules,{"win32file":win}), \
             patch("server.a04_windows_peer.observe_pipe_server",side_effect=[instance,dict(instance,pid=8)]), \
             patch("server.a04_pipe_host.send"),patch("server.a04_pipe_host.receive",return_value={}):
            with self.assertRaises(PermissionError):
                call_stable_live_pipe(pipe,{"sid":sid},{})
        with patch.dict(sys.modules,{"win32file":win}), \
             patch("server.a04_windows_peer.observe_pipe_server",return_value=dict(instance,sid="other")), \
             patch("server.a04_pipe_host.send") as send:
            with self.assertRaises(PermissionError):
                call_stable_live_pipe(pipe,{"sid":sid},{})
            send.assert_not_called()


    def test_worker_resource_facts_are_deterministic_and_fail_closed(self):
        from server.ua_live_authority import bind_protected_worker_resource_facts
        from server.ua_production_host import APPEND_HOST_SCHEMA,retain_live_fact
        from server.ua_case_cycle import APPEND_SCHEMA,project_sha256
        from server.pc10_host_primitives import sha_file
        with TemporaryDirectory() as d:
            root=Path(d).resolve();out=root/"out";out.mkdir()
            facts=root/"facts";facts.mkdir()
            admin="admin";sid="writer";now=time.time_ns()
            writer=dict(sid=sid,pid=10,birth_ns=now-1_000_000_000)
            worker=dict(sid=sid,pid=11,birth_ns=now-1_000_000)
            peer=dict(writer,role="A04",worker_id="writer",session_id="session",endpoint_id="endpoint")
            scope=dict(operation_id="op",actor_id="writer",session_id="session",endpoint_id="endpoint",
                       output_root=str(out),case_id="case",resource_id="r",plan_sha256="a"*64,
                       model_sha256="b"*64,expires_ns=now+100_000_000_000)
            policy=root/"policy.json";policy.write_bytes(canonical(dict(a04_peer=peer,resource_id="r",
                case_id="case",plan_sha256="a"*64,human_hold=False)))
            prep=dict(parameter_updates={"T":"100[K]"},version="6.4")
            phase=dict(decision="ORIGINAL_CONTRACT_PHASE_VERIFIED",production_mph_sha256="b"*64,
                contract_sha256="c"*64,source_sha256="d"*64,worker_python_sha256="e"*64,
                vendor_build="build",production_solver_tag="sol1")
            phase_path=root/"phase.json";phase_path.write_bytes(canonical(phase))
            op=dict(review_policy=str(policy),phase_review=dict(path=str(phase_path),sha256=sha_file(phase_path)),
                    clock_evidence_root=str(facts),preparation=prep)
            project=dict(schema=APPEND_SCHEMA,plan_sha256="a"*64,resource_id="r",
                project_id="project",controller_root=str(root),expires_ns=scope["expires_ns"],cases=[
                    dict(case_id="case",clock_contract_sha256="c"*64,clock_path=str(root/"clock"),
                         spec={},candidate_scope={},sealed=True,trials=[dict(scope=scope)])])
            # Only existing resource receipt facts are used; /1 has explicit operation inventory.
            resource=dict(resource_id="r",host=socket.gethostname().casefold(),administrator_sid=admin,
                disposition="EXCLUSIVE_ADMITTED",roots=[str(out)],observations=[{"retained":True}],
                current_admission=dict(schema="current-resource-admission/1",resource_id="r",
                    epoch_id="epoch",operation_ids=["op"],excluded_entries=[dict(entry_id="legacy")]))
            rp=root/"resource.json";rp.write_bytes(canonical(resource))
            config=dict(schema=APPEND_HOST_SCHEMA,project=project,worker_python=str(root/"python.exe"),
                worker_python_sha256="e"*64,source_sha256="d"*64,a04_registry="",operations={"op":op},
                resource_receipt=dict(path=str(rp),sha256=sha_file(rp)),recovery_trust={},
                project_grant_receipt={},project_grant_trust={})
            path=root/"config.json";path.write_bytes(canonical(config))
            calls=[];instance=[worker];clock=[None]
            protect=lambda p,sid:Path(p)
            base=ReviewAuthority("a"*64,"f"*64,lambda k,p:calls.append(k) or True)
            verify=bind_protected_worker_resource_facts(base,path,sha_file(path),admin,
                protect=protect,now_ns=lambda:clock[0] or time.time_ns(),
                observe_process=lambda pid:instance[0]).verify
            prepared=dict(held=True,parameter_readback=prep["parameter_updates"],
                vendor_build="build",solver_tag="sol1",comsol_version="6.4")
            payload=dict(scope=scope,preparation=prep,prepared=prepared,phase_review=phase,worker_identity=worker)
            kind="ua_native_prepared_worker"
            fact=retain_live_fact(kind,payload,op,writer,sid,details=dict(hello=dict(
                source_sha256="d"*64,python=config["worker_python"])),protect=protect)
            self.assertTrue(verify(kind,payload))
            instance[0]=dict(worker,birth_ns=worker["birth_ns"]+1)
            self.assertFalse(verify(kind,payload))
            instance[0]=worker
            original=fact.read_bytes()
            row=json.loads(original);row["host"]["pid"]=9;fact.write_bytes(canonical(row))
            self.assertFalse(verify(kind,payload))
            fact.write_bytes(original)
            self.assertTrue(verify(kind,payload))
            obs=dict(epoch_id="epoch",operation_id="op",observed_ns=time.time_ns(),
                boot="2020-01-01T00:00:00+00:00",excluded_entries=["legacy"],idle_observed=True)
            resource_payload=dict(scope=scope,observation=obs)
            resource_kind="ua_current_resource_observation"
            rf=retain_live_fact(resource_kind,resource_payload,op,writer,sid,protect=protect)
            self.assertTrue(verify(resource_kind,resource_payload))
            bad=dict(resource_payload,observation=dict(obs,excluded_entries=[]))
            retain_live_fact(resource_kind,bad,op,writer,sid,protect=protect)
            self.assertFalse(verify(resource_kind,bad))
            clock[0]=time.time_ns()+31_000_000_000
            self.assertFalse(verify(resource_kind,resource_payload))
            clock[0]=None
            self.assertEqual(calls,[])
            self.assertTrue(verify("ua_native_independent_review_record",{}))
            self.assertEqual(calls,["ua_native_independent_review_record"])
            path.write_bytes(b"changed")
            self.assertFalse(verify(resource_kind,resource_payload))



    def test_native_review_context_checks_actual_policy_peer_and_veto(self):
        from server.ua_live_authority import bind_protected_native_review_context
        from server.ua_production_host import APPEND_HOST_SCHEMA
        from server.ua_case_cycle import APPEND_SCHEMA
        from server.autonomous_a04_review import NATIVE_SCHEMA,KINDS
        from server.review_authority import content_digest
        from server.pc10_host_primitives import sha_file
        with TemporaryDirectory() as d:
            root=Path(d).resolve();out=root/"out";out.mkdir()
            now=time.time_ns();admin="S-1-5-21-100-200-300-1001"
            sid="S-1-5-21-100-200-300-1002"
            peer=dict(role="A04",sid=sid,pid=10,birth_ns=now-1000,
                worker_id="writer",session_id="session",endpoint_id="endpoint")
            identity={k:peer[k] for k in ("sid","pid","birth_ns")}
            from server.a04_resource_gate import FIELDS
            native={k:"value" for k in FIELDS-{"expires_ns"}}
            native.update(resource_id="r",endpoint_id="endpoint",case_id="case",plan_sha256="a"*64,
                model_sha256="b"*64,output_root=str(out),actor_id="writer",session_id="session",
                operation_id="op",solver="comsol",route="comsol_java_mph",operation="solve",
                expires_ns=now+100_000_000_000)
            trial=dict(scope=native,native_run_id="run",capability={"controlled":True})
            scope=dict(native,native_run_id="run",capability_sha256=content_digest(trial["capability"]),
                native_peer=dict(role="A04",actor_id="writer",session_id="session",endpoint_id="endpoint",
                    os_identity=sid,process_id=10,process_created_ns=peer["birth_ns"]))
            roles=("A05","A07")
            reviewers={r:"S-1-5-21-100-200-300-"+str(1003+i) for i,r in enumerate(roles)}
            services={r:"S-1-5-21-100-200-300-"+str(1005+i) for i,r in enumerate(roles)}
            policy=dict(schema=NATIVE_SCHEMA,execution_mode="UNATTENDED",human_hold=False,
                resource_id="r",endpoint_id="endpoint",case_id="case",plan_sha256="a"*64,
                output_root=str(out),a04_peer=peer,reviewer_sids=reviewers,service_sids=services,
                principals={r:r for r in roles},expires_ns=native["expires_ns"],
                max_grant_ns=30_000_000_000,scopes=[content_digest(scope)])
            trust=dict(resource_id="r",endpoint_id="endpoint",reviewers={r:dict(kind=KINDS[r],
                public_key=base64.b64encode(Ed25519PrivateKey.generate().public_key().public_bytes(
                    Encoding.Raw,PublicFormat.Raw)).decode()) for r in roles})
            pp=root/"policy.json";pp.write_bytes(canonical(policy))
            tp=root/"trust.json";tp.write_bytes(canonical(trust))
            rp=root/"registry.json";rp.write_bytes(canonical([dict(peer,expires_ns=native["expires_ns"])]))
            audits={r:root/r for r in roles}
            for p in audits.values():p.mkdir()
            cfg=dict(schema=APPEND_HOST_SCHEMA,project=dict(schema=APPEND_SCHEMA,plan_sha256="a"*64,
                expires_ns=native["expires_ns"],cases=[dict(case_id="case",trials=[trial])]),
                worker_python="unused",worker_python_sha256="b"*64,source_sha256="c"*64,
                a04_registry=str(rp),operations={"op":dict(review_policy=str(pp),review_trust=str(tp),
                    review_audits={r:str(p) for r,p in audits.items()})},resource_receipt={},
                recovery_trust={},project_grant_receipt={},project_grant_trust={})
            cp=root/"config.json";cp.write_bytes(canonical(cfg))
            calls=[];actual=[identity]
            base=ReviewAuthority("a"*64,"d"*64,lambda k,p:calls.append(k) or None)
            verify=bind_protected_native_review_context(base,cp,sha_file(cp),admin,
                protect=lambda p,sid:Path(p),now_ns=lambda:now,observe_process=lambda pid:actual[0]).verify
            payload=dict(scope=scope,policy=policy,trust=trust)
            kind="ua_native_review_context"
            self.assertTrue(verify(kind,payload))
            self.assertFalse(verify(kind,dict(payload,scope=dict(scope,native_run_id="other"))))
            actual[0]=dict(identity,birth_ns=now-1)
            self.assertFalse(verify(kind,payload))
            actual[0]=identity
            held=dict(policy,human_hold=True);pp.write_bytes(canonical(held))
            self.assertFalse(verify(kind,dict(payload,policy=held)))
            pp.write_bytes(canonical(policy))
            other=audits["A05"]/"other.json";other.write_bytes(canonical(dict(request=dict(scope={}),
                response=dict(decision="DENY"))))
            self.assertTrue(verify(kind,payload))
            veto=audits["A07"]/"veto.json";veto.write_bytes(canonical(dict(request=dict(scope=scope),
                response=dict(decision="DENY"))))
            self.assertFalse(verify(kind,payload))
            self.assertEqual(calls,[])
            self.assertIsNone(verify("ua_native_independent_review_record",{}))
            self.assertEqual(calls,["ua_native_independent_review_record"])



    def test_trial_inventory_exact_append_and_scientific_denial(self):
        from server.ua_live_authority import bind_protected_trial_inventory
        from server.ua_case_cycle import APPEND_SCHEMA,_inventory,trial_approval,project_sha256
        from server.ua_production_host import APPEND_HOST_SCHEMA
        from server.pc10_host_primitives import sha_file
        from server.review_authority import content_digest
        with TemporaryDirectory() as d:
            root=Path(d).resolve();out=root/"out";out.mkdir();controller=root/"controller";controller.mkdir()
            now=time.time_ns();admin="admin";sid="writer"
            scope=dict(operation_id="op",actor_id="writer",session_id="session",endpoint_id="endpoint",
                       output_root=str(out),expires_ns=now+100_000_000_000)
            trial=dict(scope=scope,assignments=[{"controlled":True}],native_run_id="run",
                       summary_path=str(root/"summary.json"))
            case=dict(case_id="case",spec={"original":True},sealed=False,trials=[trial],
                      clock_origin="FIRST",clock_path=str(root/"clock.sqlite"))
            project=dict(schema=APPEND_SCHEMA,project_id="p",resource_id="r",plan_sha256="a"*64,
                controller_root=str(controller),expires_ns=scope["expires_ns"],cases=[case])
            registry=root/"registry.json";registry.write_bytes(canonical([dict(role="A04",sid=sid,
                worker_id="writer",session_id="session",endpoint_id="endpoint",expires_ns=scope["expires_ns"])]))
            config=dict(schema=APPEND_HOST_SCHEMA,project=project,worker_python="unused",
                worker_python_sha256="a"*64,source_sha256="b"*64,a04_registry=str(registry),
                operations={"op":{}},resource_receipt={},recovery_trust={},
                project_grant_receipt={"path":"original","sha256":"a"*64},
                project_grant_trust={"path":"trust","sha256":"b"*64})
            path=root/"config.json";path.write_bytes(canonical(config))
            snap=controller/"case.json";state=dict(case_id="case",initial_spec=case["spec"])
            snap.write_bytes(canonical(state));before=snap.read_bytes()
            decision=[True]
            def science(kind,payload):
                if kind=="ua_project_grant_live":
                    return payload==dict(project_sha256=project_sha256(project),
                        receipt=config["project_grant_receipt"],trust=config["project_grant_trust"])
                if kind=="ua_case_trial":
                    return decision[0] and payload==trial_approval(project,case,trial)
                return None
            from server.coordination import initialize
            ledger=root/"coord.sqlite";initialize(ledger,"r",roots=[out])
            verify=bind_protected_trial_inventory(ReviewAuthority("a"*64,"b"*64,science),
                path,sha_file(path),admin,protect=lambda p,sid:Path(p),now_ns=lambda:now,
                coordination_db=ledger).verify
            payload=dict(project_sha256=project_sha256(project),case_id="case",previous=None,
                         current=_inventory(project,case),trials=[trial])
            self.assertTrue(verify("ua_trial_inventory_append",payload))
            self.assertEqual(snap.read_bytes(),before)
            self.assertFalse(verify("ua_trial_inventory_append",dict(payload,trials=[])))
            decision[0]=False
            self.assertFalse(verify("ua_trial_inventory_append",payload))
            decision[0]=True
            # Empty FIRST task directory is legitimate only with the original
            # ledger, no clock, and no case-specific prior execution evidence.
            snap.unlink()
            self.assertTrue(verify("ua_trial_inventory_append",payload))
            self.assertFalse(snap.exists())
            Path(case["clock_path"]).touch()
            self.assertFalse(verify("ua_trial_inventory_append",payload))
            Path(case["clock_path"]).unlink()
            Path(trial["summary_path"]).touch()
            self.assertFalse(verify("ua_trial_inventory_append",payload))
            Path(trial["summary_path"]).unlink()
            self.assertTrue(verify("ua_trial_inventory_append",payload))
            # An existing sealed/changed prefix cannot be treated as FIRST.
            state["ua_trial_inventory"]=dict(project_sha256=project_sha256(project),trials=["f"*64],sealed=True)
            snap.write_bytes(canonical(state))
            self.assertFalse(verify("ua_trial_inventory_append",dict(payload,previous=state["ua_trial_inventory"])))

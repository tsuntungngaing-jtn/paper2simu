"""Actual delegated Ed25519 producer and original consumers; ACL/OS controlled."""
import base64
import copy
import json
from pathlib import Path
import socket
from tempfile import TemporaryDirectory
import time
from unittest import TestCase
from unittest.mock import patch

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from cryptography.hazmat.primitives.serialization import Encoding,PublicFormat
from server.historical_evidence import canonical
from server.pc10_host_primitives import sha_file
from server.review_authority import ReviewAuthority
from server.ua_case_cycle import APPEND_SCHEMA,project_grant
from server.ua_production_host import APPEND_HOST_SCHEMA,signed_project_authority
from server.ua_commissioning_authority import commissioning_statement,open_commissioned_authority
from server.ua_node_delegation import (NODE_ADMISSION,grant_statement,
    read_node_delegation,issue_delegated_packet)

H="a"*64
I="b"*64
ADMIN="S-1-5-21-100-200-300-1001"
DELEGATE="S-1-5-21-100-200-300-1002"
WRITER="S-1-5-21-100-200-300-1003"
REVIEWER="S-1-5-21-100-200-300-1004"


class NodeDelegationTests(TestCase):
    def setUp(self):
        d=TemporaryDirectory();self.addCleanup(d.cleanup)
        self.root=Path(d.name).resolve()
        self.output=self.root/"output";self.output.mkdir()
        self.controller=self.root/"controller";self.controller.mkdir()
        self.host=socket.gethostname().casefold();self.now=time.time_ns()
        self.keys={r:Ed25519PrivateKey.generate() for r in ("independent_reviewer","resource_admin","node_delegate")}
        self.trust=dict(host_id=self.host,resource_id="resource",principals={
            r:dict(role=r,public_key=base64.b64encode(k.public_key().public_bytes(Encoding.Raw,PublicFormat.Raw)).decode())
            for r,k in self.keys.items()})
        trust_ref=self.write("trust.json",self.trust)
        recovery=self.write("recovery.json",dict(host_id=self.host,resource_id="resource"))
        registry=self.write("registry.json",[dict(role="A04",sid=WRITER)])
        evidence=self.write("evidence.json",dict(controlled=True))
        scope=dict(schema=NODE_ADMISSION,epoch_id="epoch",resource_id="resource",host=self.host,
            roots=[str(self.output)],license_type="CPU_LOCKED",license_evidence=[evidence],
            coverage_evidence=[evidence],excluded_entries=[],records=[])
        self.template=dict(resource_id="resource",host=self.host,administrator_sid=ADMIN,
            disposition="EXCLUSIVE_ADMITTED",roots=[str(self.output)],observations=[evidence],current_admission=scope)
        template=self.write("template.json",self.template)
        self.project=dict(schema=APPEND_SCHEMA,resource_id="resource",project_id="project",plan_sha256=H,
            expires_ns=self.now+60_000_000_000,controller_root=str(self.controller),cases=[
                dict(case_id="case",clock_origin="FIRST",clock_contract_sha256=H,clock_path=str(self.root/"clock.sqlite"),
                     spec=dict(execution_profile="STRICT_MULTI_AGENT",review_requirement="INDEPENDENT_REQUIRED",
                               interaction_mode="AI_ONLY"),
                     candidate_scope=dict(native_scope=dict(route="comsol_java_mph")),
                     trials=[dict(scope=dict(operation_id="op",route="comsol_java_mph",plan_sha256=H,
                                             resource_id="resource",output_root=str(self.output)))],sealed=True)])
        self.config=dict(schema=APPEND_HOST_SCHEMA,project=self.project,worker_python="unused",
            worker_python_sha256=H,source_sha256=H,a04_registry=registry["path"],operations={},
            resource_receipt={},recovery_trust=recovery,project_grant_receipt={},project_grant_trust=trust_ref)
        self.node=dict(purpose="UA_NODE_DELEGATION",host_id=self.host,resource_id="resource",
            administrator_sid=ADMIN,trust_sha256=trust_ref["sha256"],delegate_principal="node_delegate",
            delegate_sid=DELEGATE,not_before_ns=self.now-1,expires_ns=self.now+120_000_000_000,
            plan_sha256s=[H],routes=["comsol_java_mph"],controller_root=str(self.controller),
            max_cases=2,allow_first=True,resource_template=template,recovery_trust=recovery)
        self.install_node()
        self.resource=read_node_delegation(self.config,ADMIN,[self.output],protect=self.protect,now_ns=lambda:self.now)[3]
        self.config["resource_receipt"]=self.write("resource.json",self.resource)
        self.live=dict(pipe=r"\\.\pipe\Paper2Simu-A04-node-live",
            server_identity=dict(sid=REVIEWER,pid=99,birth_ns=1),principal="independent_reviewer",
            allowed_kinds=["ua_project_grant_live"],timeout_seconds=2)
        self.identity=dict(sid=DELEGATE,pid=11,birth_ns=1)

    def protect(self,p,sid,*,secret=False):return Path(p)
    def write(self,name,value):
        p=self.root/name;p.write_bytes(canonical(value))
        return dict(path=str(p),sha256=sha_file(p))
    def sign(self,role,statement,review=None):
        at=time.time()-.1
        body=dict(protocol="paper2simu-reconciliation-v1",role=role,statement=statement,principal=role,signed_at=at)
        if review is not None:body["review"]=review
        return dict(principal=role,signed_at=at,signature=base64.b64encode(self.keys[role].sign(canonical(body))).decode())
    def install_node(self):
        review=self.sign("independent_reviewer",self.node)
        self.config["node_delegation"]=self.write("node.json",dict(statement=self.node,review=review,
            approval=self.sign("resource_admin",self.node,review)))
    def issue(self,purpose,*,review=None,identity=None,key=None):
        statement=(grant_statement(self.config,ADMIN,I) if purpose=="UA_PROJECT_GRANT" else
                   commissioning_statement(self.config,ADMIN,self.live))
        if review is None:review=self.sign("independent_reviewer",statement)
        with patch("server.ua_node_delegation.local_process_identity",return_value=identity or self.identity):
            return issue_delegated_packet(self.config,ADMIN,[self.output],purpose=purpose,index_sha256=I,
                review=review,private_key=key or self.keys["node_delegate"],
                live_authority=self.live if purpose=="UA_PROJECT_COMMISSIONING" else None,
                protect=self.protect,now_ns=lambda:self.now)
    def grant(self):
        packet=self.issue("UA_PROJECT_GRANT")
        self.config["project_grant_receipt"]=self.write("grant.json",packet)
        return packet
    def base(self):
        return ReviewAuthority(H,I,lambda k,p:True)
    def test_producer_and_existing_consumers_preserve_first_and_resource(self):
        packet=self.grant()
        self.assertEqual(packet["approval"]["principal"],"node_delegate")
        self.assertEqual(packet["statement"]["project"]["cases"][0]["clock_origin"],"FIRST")
        self.assertEqual(self.template["current_admission"]["schema"],NODE_ADMISSION)
        self.assertEqual(self.resource["current_admission"]["schema"],"current-resource-admission/2")
        self.assertEqual(self.resource["current_admission"]["epoch_id"],self.template["current_admission"]["epoch_id"])
        self.assertEqual(self.resource["observations"],self.template["observations"])
        verify=signed_project_authority(self.config,self.base(),ADMIN,[self.output],
            now_ns=lambda:self.now,protect=self.protect)
        self.assertTrue(verify.verify("ua_project_grant",project_grant(self.project)))
        c=self.issue("UA_PROJECT_COMMISSIONING")
        c_ref=self.write("commissioning.json",c)
        fixed=open_commissioned_authority(self.config,self.resource,self.base(),ADMIN,c_ref,
            protect=self.protect,now_ns=lambda:self.now)
        payload=dict(reference=self.config["resource_receipt"],receipt=self.resource)
        self.assertTrue(fixed.verify("ua_original_resource_receipt",payload))
        self.assertFalse(fixed.verify("ua_original_resource_receipt",dict(payload,receipt={})))
        # Revocation/drift of the retained node reference invalidates both
        # original consuming paths, without resetting or replacing anything.
        Path(self.config["node_delegation"]["path"]).write_bytes(b"revoked")
        self.assertFalse(verify.verify("ua_project_grant",project_grant(self.project)))
        self.assertFalse(fixed.verify("ua_original_resource_receipt",payload))

    def test_illegal_scope_and_first_denied(self):
        old=self.project["plan_sha256"]
        self.project["plan_sha256"]="c"*64
        with self.assertRaisesRegex(PermissionError,"outside original node"):
            self.issue("UA_PROJECT_GRANT")
        self.project["plan_sha256"]=old
        self.node["allow_first"]=False;self.install_node()
        with self.assertRaisesRegex(PermissionError,"FIRST scope"):
            self.issue("UA_PROJECT_GRANT")
        self.node["allow_first"]=True;self.install_node()
        self.now=self.project["expires_ns"]
        with self.assertRaisesRegex(PermissionError,"current local node"):
            self.issue("UA_PROJECT_GRANT")

    def test_no_self_review_wrong_key_or_native_writer(self):
        s=grant_statement(self.config,ADMIN,I)
        with self.assertRaisesRegex(PermissionError,"independent project review"):
            self.issue("UA_PROJECT_GRANT",review=self.sign("node_delegate",s))
        with self.assertRaisesRegex(PermissionError,"service identity"):
            self.issue("UA_PROJECT_GRANT",identity=dict(self.identity,sid=WRITER))
        with self.assertRaisesRegex(PermissionError,"service identity"):
            self.issue("UA_PROJECT_GRANT",key=self.keys["resource_admin"])
        self.node["delegate_sid"]=WRITER;self.install_node()
        with self.assertRaisesRegex(PermissionError,"native writer identity"):
            self.issue("UA_PROJECT_GRANT",identity=dict(self.identity,sid=WRITER))

    def test_resource_expansion_and_legacy_role_rejected(self):
        bad=copy.deepcopy(self.resource);bad["current_admission"]["epoch_id"]="changed"
        # Exercise the original public node-capability verifier itself, not
        # only the producer path which now checks its exact artifact first.
        with self.assertRaisesRegex(PermissionError,"resource receipt differs"):
            read_node_delegation(self.config,ADMIN,[self.output],protect=self.protect,
                                 now_ns=lambda:self.now,resource=bad)
        ref=self.config["resource_receipt"]
        self.config["resource_receipt"]=self.write("resource-other.json",bad)
        from server.ua_node_delegation import read_project_artifact
        with self.assertRaisesRegex(PermissionError,"resource receipt differs"):
            read_project_artifact(self.config,ADMIN,self.config["resource_receipt"],"RESOURCE",
                                  roots=[self.output],protect=self.protect,now_ns=lambda:self.now)
        with self.assertRaisesRegex(PermissionError,"resource receipt differs"):
            self.issue("UA_PROJECT_GRANT")
        self.config["resource_receipt"]=ref
        packet=self.grant()
        # A delegate role is not trusted as the original resource admin if a
        # caller drops the standing capability reference.
        del self.config["node_delegation"]
        packet["statement"]=grant_statement(self.config,ADMIN,I)
        packet["review"]=self.sign("independent_reviewer",packet["statement"])
        packet["approval"]=self.sign("node_delegate",packet["statement"],packet["review"])
        self.config["project_grant_receipt"]=self.write("grant.json",packet)
        with self.assertRaisesRegex(PermissionError,"signatures rejected"):
            signed_project_authority(self.config,self.base(),ADMIN,[self.output],now_ns=lambda:self.now,protect=self.protect)

    def test_coordinator_normalized_root_is_accepted_but_other_root_is_not(self):
        import os
        normalized=Path(os.path.normcase(self.output))
        self.assertEqual(read_node_delegation(self.config,ADMIN,[normalized],
            protect=self.protect,now_ns=lambda:self.now,resource=self.resource)[3],self.resource)
        other=self.root/"other";other.mkdir()
        with self.assertRaises(PermissionError):
            read_node_delegation(self.config,ADMIN,[other],protect=self.protect,
                                 now_ns=lambda:self.now,resource=self.resource)


    def test_delegate_service_publishes_existing_consumer_artifacts_and_replays(self):
        from server.ua_node_delegation import run_delegate_request,SERVICE_SCHEMA,REQUEST_SCHEMA
        from server.pc10_host_primitives import source_digest
        from cryptography.hazmat.primitives.serialization import PrivateFormat,NoEncryption
        from server.review_authority import content_digest
        key_dir=self.root/"private-key";key_dir.mkdir()
        publication=self.root/"published";publication.mkdir()
        self.node["publication_root"]=str(publication)
        self.install_node()
        key_path=key_dir/"delegate.key"
        key_path.write_bytes(self.keys["node_delegate"].private_bytes(Encoding.Raw,PrivateFormat.Raw,NoEncryption()))
        self.config["source_sha256"]=source_digest()
        self.project["cases"][0]["trials"][0].update(native_run_id="run",summary_path=str(self.root/"summary.json"))
        self.config["operations"]={"op":{"preparation":{"controlled":True}}}
        service=self.write("service.json",dict(schema=SERVICE_SCHEMA,administrator_sid=ADMIN,
            node_delegation=self.config["node_delegation"],project_grant_trust=self.config["project_grant_trust"],
            recovery_trust=self.config["recovery_trust"],roots=[str(self.output)],key_path=str(key_path),
            publication_root=str(publication),source_sha256=self.config["source_sha256"]))
        def make_request(purpose,review=None,live=None):
            return self.write("request.json",dict(schema=REQUEST_SCHEMA,
                host_config=self.write("host-config.json",self.config),purpose=purpose,index_sha256=I,
                review=review,live_authority=live))
        def acl(p,sid,*,secret=False):
            p=Path(p)
            if p.is_relative_to(publication):
                self.assertEqual(sid,DELEGATE,"administrator-only publication is unreachable")
            elif p.is_relative_to(key_dir):
                self.assertEqual(sid,DELEGATE)
            else:
                self.assertEqual(sid,ADMIN)
            return p
        def run(request):
            with patch("server.ua_node_delegation.local_process_identity",return_value=self.identity):
                return run_delegate_request(service,request,ADMIN,protect=acl,
                                            now_ns=lambda:self.now)
        resource_request=make_request("RESOURCE")
        result=run(resource_request)
        self.assertEqual(result["native_execution"],"NOT_RUN")
        self.assertEqual(run(resource_request),result)
        self.config["resource_receipt"]=result["reference"]
        self.assertEqual(json.loads(Path(result["reference"]["path"]).read_bytes()),self.resource)
        grant_review=self.write("grant-review.json",self.sign("independent_reviewer",grant_statement(self.config,ADMIN,I)))
        request=make_request("UA_PROJECT_GRANT",grant_review)
        grant=run(request)
        original=Path(grant["reference"]["path"]).read_bytes()
        with patch("server.ua_node_delegation.issue_delegated_packet",
                   side_effect=AssertionError("retained grant must not be signed again")):
            self.assertEqual(run(request),grant)
        self.assertEqual(Path(grant["reference"]["path"]).read_bytes(),original)
        self.config["project_grant_receipt"]=grant["reference"]
        self.assertTrue(signed_project_authority(self.config,self.base(),ADMIN,[self.output],
            now_ns=lambda:self.now,protect=acl).verify("ua_project_grant",project_grant(self.project)))
        review=self.write("commission-review.json",self.sign("independent_reviewer",
            commissioning_statement(self.config,ADMIN,self.live)))
        c_request=make_request("UA_PROJECT_COMMISSIONING",review,self.live)
        c=run(c_request)
        self.assertEqual(run(c_request),c)
        self.assertTrue(open_commissioned_authority(self.config,self.resource,self.base(),ADMIN,c["reference"],
            protect=acl,now_ns=lambda:self.now).verify("ua_original_resource_receipt",
                dict(reference=self.config["resource_receipt"],receipt=self.resource)))
        from server.ua_production_host import read_local_resource_receipt
        self.assertEqual(read_local_resource_receipt(self.config,ADMIN,"resource",protect=acl),self.resource)
        # A byte-identical signed artifact copied outside its enrolled slot
        # cannot be selected by changing the reference, even with matching hash.
        original_ref=self.config["resource_receipt"]
        self.config["resource_receipt"]=self.write("copied-resource.json",self.resource)
        with self.assertRaisesRegex(PermissionError,"exact signed delegate publication slot"):
            read_local_resource_receipt(self.config,ADMIN,"resource",protect=acl)
        self.config["resource_receipt"]=original_ref
        # The exact published artifacts and signer-owned original copies
        # must be checked separately, not counted as one flat directory.
        archive=publication/".original-publications"
        expected={Path(item["path"]).name:item for item in
                  (original_ref,grant["reference"],c["reference"])}
        self.assertEqual({p.name for p in publication.iterdir()},set(expected)|{archive.name})
        self.assertTrue(archive.is_dir())
        self.assertEqual({p.name for p in archive.iterdir()},set(expected))
        for name,ref in expected.items():
            public=publication/name;backup=archive/name
            self.assertTrue(public.is_file() and backup.is_file())
            self.assertEqual(public.read_bytes(),backup.read_bytes())
            self.assertEqual(sha_file(public),ref["sha256"])
            self.assertEqual(sha_file(backup),ref["sha256"])
        # A lost backup is recovered from the authenticated original without
        # a fresh signing action. A conflicting backup must never be replaced.
        backup=archive/Path(c["reference"]["path"]).name
        saved=backup.read_bytes();backup.unlink()
        with patch("server.ua_node_delegation.issue_delegated_packet",
                   side_effect=AssertionError("backup restoration cannot sign again")):
            self.assertEqual(run(c_request),c)
            self.assertEqual(backup.read_bytes(),saved)
            backup.write_bytes(b"{}")
            with self.assertRaises(PermissionError):
                run(c_request)
            self.assertEqual(backup.read_bytes(),b"{}")
            self.assertEqual(Path(c["reference"]["path"]).read_bytes(),saved)
        backup.write_bytes(saved)
        import copy
        previous=copy.deepcopy(self.config)
        from server import ua_host_entry as entry
        from server.coordination import initialize
        ledger=self.root/"original-coordinator.sqlite"
        initialize(ledger,"resource",[self.output])
        ledger_bytes=ledger.read_bytes()
        manifests=self.root/"manifests";manifests.mkdir()
        old_config=self.write("original-deployment.json",previous)
        old_manifest=entry.publish_installed_manifest(old_config,c["reference"],ADMIN,index_sha256=I,
            coordination_db=str(ledger),output_root=str(self.output),roles={},manifest_root=str(manifests),
            protect=self.protect,now_ns=lambda:self.now)["manifest"]
        old_manifest_bytes=Path(old_manifest["path"]).read_bytes()
        original_publications={p.name:p.read_bytes() for p in publication.glob("*.json")}
        self.config["source_sha256"]="d"*64
        self.config["worker_python_sha256"]="e"*64
        upgraded_service=self.write("upgraded-service.json",dict(
            json.loads(Path(service["path"]).read_bytes()),source_sha256=self.config["source_sha256"]))
        upgraded_review=self.write("upgraded-review.json",self.sign("independent_reviewer",
            commissioning_statement(self.config,ADMIN,self.live)))
        upgraded_config=self.write("upgraded-config.json",self.config)
        upgraded_request=self.write("upgraded-request.json",dict(schema=REQUEST_SCHEMA,
            host_config=upgraded_config,purpose="UA_PROJECT_COMMISSIONING",index_sha256=I,
            review=upgraded_review,live_authority=self.live))
        from server.ua_node_delegation import read_project_artifact
        with patch("server.pc10_host_primitives.source_digest",return_value="d"*64), \
             patch("server.ua_node_delegation.local_process_identity",return_value=self.identity):
            with self.assertRaises(PermissionError):
                read_project_artifact(self.config,ADMIN,c["reference"],"UA_PROJECT_COMMISSIONING",
                    roots=[self.output],protect=acl,now_ns=lambda:self.now)
            upgraded=run_delegate_request(upgraded_service,upgraded_request,ADMIN,
                protect=acl,now_ns=lambda:self.now)
            self.assertNotEqual(upgraded["reference"],c["reference"])
            self.assertTrue(open_commissioned_authority(self.config,self.resource,self.base(),ADMIN,
                upgraded["reference"],protect=acl,now_ns=lambda:self.now).verify(
                    "ua_original_resource_receipt",dict(reference=original_ref,receipt=self.resource)))
            with patch("server.ua_node_delegation.issue_delegated_packet",
                       side_effect=AssertionError("versioned receipt must not be signed again")):
                self.assertEqual(run_delegate_request(upgraded_service,upgraded_request,ADMIN,
                    protect=acl,now_ns=lambda:self.now),upgraded)
        rebind=self.write("rebind.json",dict(schema="ua-deployment-rebind/1",
            original_manifest=old_manifest,host_config=upgraded_config,commissioning=upgraded["reference"],
            roles={},manifest_root=str(manifests)))
        with patch.object(entry,"_windows_host",return_value=True), \
             patch.object(entry,"protected",side_effect=self.protect), \
             patch.object(entry,"source_digest",return_value="d"*64):
            rebound=entry.rebind_installed_manifest(rebind,ADMIN,protect=self.protect,now_ns=lambda:self.now)
            self.assertEqual(rebound["state_migration"],"ORIGINAL_PATHS_RETAINED")
            self.assertEqual(rebound["previous_manifest"],old_manifest)
            self.assertNotEqual(rebound["manifest"],old_manifest)
            self.assertEqual(rebound["original_coordinator"],str(ledger))
            self.assertFalse(rebound["native_execution_authorized"])
            self.assertEqual(entry.rebind_installed_manifest(rebind,ADMIN,
                protect=self.protect,now_ns=lambda:self.now),rebound)
            altered=copy.deepcopy(self.config)
            altered["project"]["cases"][0]["trials"][0]["native_run_id"]="replacement"
            bad=self.write("bad-rebind.json",dict(json.loads(Path(rebind["path"]).read_bytes()),
                host_config=self.write("changed-deployment.json",altered)))
            with self.assertRaisesRegex(PermissionError,"cannot change original project"):
                entry.rebind_installed_manifest(bad,ADMIN,protect=self.protect,now_ns=lambda:self.now)
        self.assertEqual(ledger.read_bytes(),ledger_bytes)
        self.assertEqual(Path(old_manifest["path"]).read_bytes(),old_manifest_bytes)
        self.assertFalse(Path(self.project["cases"][0]["clock_path"]).exists())
        upgraded_path=Path(upgraded["reference"]["path"])
        self.assertEqual(upgraded_path.read_bytes(),(archive/upgraded_path.name).read_bytes())
        self.assertEqual({name:(publication/name).read_bytes() for name in original_publications},
                         original_publications)
        self.config=previous
        self.assertEqual(read_project_artifact(self.config,ADMIN,c["reference"],"UA_PROJECT_COMMISSIONING",
            roots=[self.output],protect=acl,now_ns=lambda:self.now)[1],json.loads(saved))
        with self.assertRaises(PermissionError):
            read_project_artifact(self.config,ADMIN,upgraded["reference"],"UA_PROJECT_COMMISSIONING",
                roots=[self.output],protect=acl,now_ns=lambda:self.now)
        self.assertEqual(run(c_request),c)
        self.assertEqual(list(key_dir.iterdir()),[key_path])
        # An already published conflicting artifact is never replaced.
        target=Path(c["reference"]["path"]);target.write_bytes(b"{}")
        with self.assertRaises(PermissionError):
            run(c_request)
        self.assertEqual(target.read_bytes(),b"{}")


    def test_atomic_publication_validates_preexisting_conflict_at_its_own_boundary(self):
        from server.ua_node_delegation import _publish_original
        root=self.root/"atomic-publication";root.mkdir()
        path=root/"original.json"
        path.write_bytes(canonical({"original":1}))
        with self.assertRaisesRegex(PermissionError,"conflicting original delegated artifact"):
            _publish_original(path,{"original":2},lambda actual:actual=={"original":2},
                              ADMIN,self.protect)
        self.assertEqual(path.read_bytes(),canonical({"original":1}))
        self.assertEqual(list(root.iterdir()),[path])

    def test_actual_gateway_produces_independent_project_signatures(self):
        import hashlib
        from types import SimpleNamespace
        from server.host_gateway import HostGateway
        from server.review_authority import content_digest
        from server.ua_scientific_gateway import (scientific_prompt,PROJECT_REVIEW_KINDS,
                                                  issue_independent_project_review)
        provider_sid="S-1-5-21-100-200-300-1010"
        reviewer_identity=dict(sid=REVIEWER,pid=99,birth_ns=1)
        workspace=self.root/"scientific-evidence";workspace.mkdir()
        evidence=[self.write("scientific-evidence/physical.json",dict(original=True))]
        obs=dict(pid=77,process_birth_id="1",os_identity=provider_sid,provider_instance="scientist")
        config_ref=self.write("project-review-config.json",self.config)
        calls=[]
        def gateway_for(purpose,statement,decision):
            kind=PROJECT_REVIEW_KINDS[purpose]
            prompt=scientific_prompt(kind,statement,evidence)
            enrollment=dict(host_id=self.host,provider_id="codex-app-server",provider_instance="scientist",
                roles=["A05"],native_writes=False,provider_acl="READ_ONLY_ENFORCED",expires_at=time.time()+60)
            b=dict(task_id="t",plan_sha256=H,dispatch_id=purpose,operation_id="op",host_id=self.host,
                host_enrollment_sha256=content_digest(enrollment),role="A05",scope="independent_review")
            b["idempotency_key"]=content_digest({k:b[k] for k in ("task_id","plan_sha256","dispatch_id","operation_id","host_id")})
            def start(cwd):calls.append((purpose,"start"));return "thread"
            def turn(th,p):calls.append((purpose,"turn"));return "turn"
            output=dict(decision=decision,scope_sha256=content_digest(dict(kind=kind,payload=statement)),
                        reason="controlled independent physical review",evidence_sha256=[evidence[0]["sha256"]])
            client=SimpleNamespace(start_thread=start,start_turn=turn,read_turn=lambda th,tr:
                dict(thread_id=th,turn_id=tr,status="completed",outputs=[dict(text=json.dumps(output))],
                     input_sha256=hashlib.sha256(prompt.encode()).hexdigest()))
            return HostGateway(self.root/(purpose+"-"+decision+".sqlite"),enrollment=enrollment,
                roster={b["idempotency_key"]:dict(binding=b,prompt=prompt)},authority=ReviewAuthority(H,I,lambda k,p:True),
                client=client,cwd=workspace,receipt_key=b"x"*32,isolation_admission=dict(observation=obs))
        def review(purpose,gateway,key=None,identity=None,live=None):
            with patch("server.a04_windows_peer.local_process_identity",return_value=identity or reviewer_identity):
                return issue_independent_project_review(config_ref,ADMIN,[self.output],purpose=purpose,gateway=gateway,
                    private_key=key or self.keys["independent_reviewer"],observe_process=lambda client:dict(obs),
                    live_authority=live,protect=self.protect,now_ns=lambda:self.now)
        purpose="UA_PROJECT_GRANT"
        statement=grant_statement(self.config,ADMIN,I)
        denied=gateway_for(purpose,statement,"DENY")
        with self.assertRaisesRegex(PermissionError,"not ALLOW"):
            review(purpose,denied)
        with self.assertRaisesRegex(PermissionError,"not ALLOW"):
            review(purpose,denied)
        self.assertEqual(calls,[(purpose,"start"),(purpose,"turn")])
        allowed=gateway_for(purpose,statement,"ALLOW")
        with self.assertRaisesRegex(PermissionError,"separate identity"):
            review(purpose,allowed,identity=dict(reviewer_identity,sid=WRITER))
        with self.assertRaisesRegex(PermissionError,"separate identity"):
            review(purpose,allowed,key=self.keys["node_delegate"])
        actual=review(purpose,allowed)
        grant=self.issue(purpose,review=actual)
        self.config["project_grant_receipt"]=self.write("gateway-grant.json",grant)
        config_ref=self.write("project-review-config.json",self.config)
        self.assertTrue(signed_project_authority(self.config,self.base(),ADMIN,[self.output],
            now_ns=lambda:self.now,protect=self.protect).verify("ua_project_grant",project_grant(self.project)))
        purpose="UA_PROJECT_COMMISSIONING"
        commissioning=gateway_for(purpose,commissioning_statement(self.config,ADMIN,self.live),"ALLOW")
        actual=review(purpose,commissioning,live=self.live)
        packet=self.issue(purpose,review=actual)
        ref=self.write("gateway-commissioning.json",packet)
        self.assertTrue(open_commissioned_authority(self.config,self.resource,self.base(),ADMIN,ref,
            protect=self.protect,now_ns=lambda:self.now).verify("ua_original_resource_receipt",
                dict(reference=self.config["resource_receipt"],receipt=self.resource)))
        self.assertEqual(calls.count(("UA_PROJECT_GRANT","turn")),2) # denied and separate approved test roster
        self.assertEqual(calls.count(("UA_PROJECT_COMMISSIONING","turn")),1)


    def test_scientific_gateway_bootstrap_without_commissioning_or_live_authority(self):
        from test_round13_protocol import fixture_schema
        from server.ua_role_service import SCHEMA as ROLE_SCHEMA,SCIENTIFIC_CALLER,RoleLifecycle
        from server.ua_gateway_bootstrap import (PURPOSE,open_scientific_gateway,run_project_review,
            REVIEW_REQUEST_SCHEMA,read_project_review_artifact)
        from server.ua_scientific_gateway import (scientific_prompt,bind_gateway_scientific_evaluator,
            PROJECT_REVIEW_KINDS,build_project_review_roster,scientific_rubric)
        from server.ua_node_delegation import run_delegate_request,SERVICE_SCHEMA,REQUEST_SCHEMA
        from cryptography.hazmat.primitives.serialization import PrivateFormat,NoEncryption
        from server.isolation_evidence import PROBES
        from server.ua_case_cycle import project_sha256
        from server.pc10_host_primitives import source_digest
        from server.review_authority import content_digest
        from types import SimpleNamespace
        import hashlib,os
        self.config["source_sha256"]=source_digest()
        publication=self.root/"delegate-published";publication.mkdir()
        self.node["publication_root"]=str(publication);self.install_node()
        # Begin with an empty task publication directory and no project grant.
        # The actual delegate inbox produces the original resource first.
        self.config["resource_receipt"]={}
        self.project["cases"][0]["trials"][0]["scope"]["endpoint_id"]="endpoint"
        initial_cr=self.write("initial-project.json",self.config)
        from server.ua_node_delegation import publish_immutable_request
        from server.ua_host_entry import advance_commissioned_project
        from server.coordination import initialize
        delegate_key_dir=self.root/"initial-delegate-key";delegate_key_dir.mkdir()
        dk=delegate_key_dir/"delegate.key"
        dk.write_bytes(self.keys["node_delegate"].private_bytes(Encoding.Raw,PrivateFormat.Raw,NoEncryption()))
        producer_inbox=self.root/"initial-delegate-inbox";producer_inbox.mkdir()
        producer_reviews=self.root/"initial-review-inbox";producer_reviews.mkdir()
        compositions=self.root/"initial-compositions";compositions.mkdir()
        manifests=self.root/"initial-manifests";manifests.mkdir()
        role_configs=self.root/"initial-role-configs";role_configs.mkdir()
        bootstraps=self.root/"initial-bootstraps";bootstraps.mkdir()
        intake=self.root/"initial-intake";intake.mkdir()
        initial_service=self.write("initial-delegate-service.json",dict(schema=SERVICE_SCHEMA,
            administrator_sid=ADMIN,node_delegation=self.config["node_delegation"],
            project_grant_trust=self.config["project_grant_trust"],recovery_trust=self.config["recovery_trust"],
            roots=[str(self.output)],key_path=str(dk),publication_root=str(publication),
            source_sha256=self.config["source_sha256"],request_root=str(producer_inbox)))
        original_db=self.controller/"initial-coordinator.sqlite";initialize(original_db,"resource",[self.output])
        original_db_bytes=original_db.read_bytes()
        provider_sid="S-1-5-21-100-200-300-1011"
        me=dict(sid=REVIEWER,pid=os.getpid(),birth_ns=1)
        server=dict(sid=provider_sid,pid=me["pid"]+1000,birth_ns=2)
        provider=dict(sid=provider_sid,pid=me["pid"]+1001,birth_ns=3)
        workspace=self.root/"science-work";workspace.mkdir()
        profile=self.root/"science-profile";profile.mkdir()
        private=self.root/"science-private";private.mkdir()
        evidence_root=self.root/"isolation";evidence_root.mkdir()
        keydir=self.root/"science-key";keydir.mkdir()
        key=keydir/"receipt.key";key.write_bytes(b"k"*32)
        review_key=keydir/"review.key"
        review_key.write_bytes(self.keys["independent_reviewer"].private_bytes(Encoding.Raw,PrivateFormat.Raw,NoEncryption()))
        review_root=self.root/"review-published";review_root.mkdir()
        source=self.write("science-work/evidence.json",{"controlled":True})
        exe=self.root/"provider.exe";exe.write_bytes(b"controlled executable")
        schema=self.write("protocol.json",fixture_schema(False))
        enrollment=dict(host_id="science-host",provider_id="codex-app-server",provider_instance="science-instance",
            roles=["A05"],native_writes=False,provider_acl="READ_ONLY_ENFORCED",expires_at=time.time()+300)
        # Freeze scientific evidence before constructing the grant prompt;
        # actual isolation evidence will be recorded after the role config.
        project_index={"physical":dict(path="science-work/evidence.json",sha256=source["sha256"])}
        pir=self.write("scientific-project-index.json",project_index)
        index_sha=content_digest(project_index)
        kind=PROJECT_REVIEW_KINDS["UA_PROJECT_GRANT"]
        def build(purpose,config_ref,previous=None,live=None):
            return build_project_review_roster(config_ref,ADMIN,[self.output],purpose=purpose,
                project_index_ref=pir,evidence_root=self.root,workspace=workspace,evidence_ids=["physical"],
                enrollment=enrollment,previous=previous,live_authority=live,
                protect=self.protect,now_ns=lambda:self.now)
        g=dict(executable=str(exe),profile=str(profile),workspace=str(workspace),gateway_db=str(private/"db.sqlite"),
            schema_file=schema["path"],executable_sha256=sha_file(exe),schema_file_sha256=schema["sha256"],
            mode="ISOLATED_READ_ONLY",permission_mode="EXTERNAL_RESTRICTED_READS",production_access=False,
            enrollment_sha256=content_digest(enrollment))
        pipe=r"\\.\pipe\Paper2Simu-A04-science-bootstrap"
        registry=self.write("science-registry.json",[dict(me,role=SCIENTIFIC_CALLER,worker_id="review",
            session_id="session",endpoint_id="endpoint",expires_ns=self.project["expires_ns"])])
        template=self.write("science-role-template.json",dict(schema=ROLE_SCHEMA,administrator_sid=ADMIN,role="A05",
            role_sid=provider_sid,writer_sid=REVIEWER,caller_role=SCIENTIFIC_CALLER,endpoint_id="endpoint",
            pipe=pipe,source_sha256=self.config["source_sha256"],gateway_config=g,enrollment=enrollment,
            roster={},registry=registry))
        live_ref=self.write("initial-live-enrollment.json",self.live)
        seed=dict(schema="ua-project-intake/2",service=initial_service,host_config=initial_cr,
            live_authority=live_ref,review_request_root=str(producer_reviews),composition_root=str(compositions),
            manifest_root=str(manifests),coordination_db=str(original_db),output_root=str(self.output),roles={},
            project_index=pir,evidence_root=str(self.root),evidence_ids=["physical"],role_template=template,
            role_config_root=str(role_configs),bootstrap_root=str(bootstraps))
        seed_ref=publish_immutable_request(intake,seed,ADMIN,protect=self.protect)
        def staged_advance():
            return advance_commissioned_project(seed_ref,ADMIN,protect=self.protect,now_ns=lambda:self.now)
        self.assertEqual(list(publication.iterdir()),[])
        self.assertEqual(list(role_configs.iterdir()),[])
        pending=staged_advance()
        self.assertEqual(pending["status"],"AWAITING_DELEGATE")
        self.assertEqual(pending["purpose"],"RESOURCE")
        with patch("server.ua_node_delegation.local_process_identity",return_value=self.identity):
            resource_result=run_delegate_request(initial_service,pending["reference"],ADMIN,
                protect=self.protect,now_ns=lambda:self.now)
        self.config["resource_receipt"]=resource_result["reference"]
        stage=staged_advance()
        self.assertEqual(stage["status"],"AWAITING_INDEPENDENT_ISOLATION")
        self.assertEqual(stage["purpose"],"UA_PROJECT_GRANT")
        self.assertEqual(staged_advance(),stage)
        self.assertEqual(original_db.read_bytes(),original_db_bytes)
        cr=stage["host_config"];rc=stage["role_config"]
        self.assertEqual(json.loads(Path(cr["path"]).read_bytes()),self.config)
        first=build("UA_PROJECT_GRANT",cr)
        payload=first["statement"];b=first["task"]["binding"];prompt=first["task"]["prompt"];roster=first["roster"]
        self.assertEqual(json.loads(Path(rc["path"]).read_bytes())["roster"],roster)
        self.assertEqual(payload,grant_statement(self.config,ADMIN,index_sha))
        self.assertEqual(build("UA_PROJECT_GRANT",cr,roster),first)
        changed=copy.deepcopy(roster);changed[b["idempotency_key"]]["prompt"]="wrong original prompt"
        with self.assertRaisesRegex(PermissionError,"cannot be replaced"):
            build("UA_PROJECT_GRANT",cr,changed)
        pin=dict(pipe=pipe,server_identity=server,provider_identity=provider,role_config_sha256=rc["sha256"])
        full_g=dict(g,role_transport=pin)
        initialize=dict(version="controlled")
        observation=dict(pid=provider["pid"],process_birth_id=str(provider["birth_ns"]),os_identity=provider_sid,
            provider_instance=enrollment["provider_instance"],configuration_sha256=content_digest(full_g),
            service_identity=server,provider_identity=provider,initialize=initialize)
        binding=dict(configuration_sha256=content_digest(full_g),enrollment_sha256=content_digest(enrollment),process=observation)
        index={}
        def receipt(name,value):
            ref=self.write("isolation/"+name+".json",dict(receipt_id=name,**value))
            index[name]=dict(path=name+".json",sha256=ref["sha256"])
        for probe,result in PROBES.items():
            receipt(probe,dict(binding=binding,probe=probe,actual=result,evidence_class="actual_host",
                producer_worker="controlled-observer",observation=dict(controlled=True),observed_at=time.time()))
        receipt("approval",dict(binding=binding,decision="APPROVE_ACTUAL_ISOLATION",probes={p:p for p in PROBES},
            reviewer_worker="controlled-independent",reviewer_role="A07"))
        ir=self.write("isolation-index.json",index)
        statement=dict(purpose=PURPOSE,node_delegation=self.config["node_delegation"],
            project_sha256=project_sha256(self.project),plan_sha256=H,source_sha256=self.config["source_sha256"],
            role_config=rc,transport=pin,evidence_index=ir,evidence_root=str(evidence_root),
            isolation_approval_id="approval",receipt_key=dict(path=str(key),sha256=sha_file(key)),
            service_sid=REVIEWER,expires_ns=self.project["expires_ns"],
            review_publication_root=str(review_root),
            project_review_key=dict(path=str(review_key),sha256=sha_file(review_key)),
            project_evidence_index=pir)
        # Only the OS isolation boundary is controlled. Project review and
        # grant are produced by the actual subsequent entries, not seeded.
        proof=self.write(str(Path(stage["bootstrap_slot"]).relative_to(self.root)),
                         dict(statement=statement,review=self.sign("independent_reviewer",statement)))
        calls=[]
        def findings(kind):
            return [dict(criterion=row["criterion"],status="SUPPORTED",
                         evidence_sha256=[source["sha256"]],locator="controlled field original",
                         reason="controlled fixture finding") for row in scientific_rubric(kind)]
        decision=dict(decision="ALLOW",scope_sha256=content_digest(dict(kind=kind,payload=payload)),
            reason="controlled scientific decision",evidence_sha256=[source["sha256"]],findings=findings(kind))
        def start(cwd):calls.append("start");return "thread"
        def turn(th,p):calls.append("turn");return "turn"
        def read(th,tr):calls.append("read");return dict(thread_id=th,turn_id=tr,status="completed",
            outputs=[dict(text=json.dumps(decision))],input_sha256=hashlib.sha256(prompt.encode()).hexdigest())
        client=SimpleNamespace(start_thread=start,start_turn=turn,read_turn=read,start_observation=lambda t,v:None)
        info=dict(role="A05",role_config_sha256=rc["sha256"],gateway_configuration_sha256=content_digest(g),
            enrollment_sha256=content_digest(enrollment),roster_sha256=content_digest(roster),
            service_identity=server,provider_identity=provider,initialize=initialize)
        relay=RoleLifecycle(client,str(workspace),{b["idempotency_key"]:prompt},info)
        def exchange(name,expected,request):
            self.assertEqual(expected,server)
            return dict(ok=True,result=relay.dispatch(request))
        processes={x["pid"]:x for x in (me,server,provider)}
        def opened(ref=proof):
            return open_scientific_gateway(cr,ref,ADMIN,[self.output],protect=self.protect,
                now_ns=lambda:self.now,observe=lambda pid:processes[pid],exchange=exchange)
        gateway=opened()
        # Native role admission has its own signed isolation index. The
        # project live authority is deliberately a different index, and
        # cannot become an ALLOW oracle for role-specific readback.
        from server.ua_gateway_bootstrap import open_retained_native_role_authority
        native_registry=self.write("native-writer-registry.json",[dict(role="A04",sid=WRITER)])
        saved_registry=self.config["a04_registry"]
        native_config=dict(self.config,a04_registry=native_registry["path"])
        native_cr=self.write("native-role-host-config.json",native_config)
        native_role=dict(json.loads(Path(rc["path"]).read_bytes()),writer_sid=WRITER,registry=native_registry)
        native_role.pop("caller_role")
        native_rc=self.write("native-role.json",native_role)
        native_pin=dict(pin,role_config_sha256=native_rc["sha256"])
        native_g=dict(g,role_transport=native_pin)
        native_obs=dict(observation,configuration_sha256=content_digest(native_g))
        native_binding=dict(binding,configuration_sha256=content_digest(native_g),process=native_obs)
        nr=self.root/"native-isolation";nr.mkdir()
        ni={}
        for probe,expected in PROBES.items():
            p=self.write("native-isolation/"+probe+".json",dict(receipt_id=probe,binding=native_binding,
                probe=probe,actual=expected,evidence_class="actual_host",producer_worker="controlled-observer",
                observation=dict(controlled=True),observed_at=time.time()))
            ni[probe]=dict(path=probe+".json",sha256=p["sha256"])
        ar=self.write("native-isolation/approval.json",dict(receipt_id="approval",binding=native_binding,
            decision="APPROVE_ACTUAL_ISOLATION",probes={p:p for p in PROBES},
            reviewer_worker="controlled-independent",reviewer_role="A07"))
        ni["approval"]=dict(path="approval.json",sha256=ar["sha256"])
        nir=self.write("native-isolation-index.json",ni)
        ns=dict(statement,role_config=native_rc,transport=native_pin,evidence_index=nir,evidence_root=str(nr))
        nb=self.write("native-role-proof.json",dict(statement=ns,review=self.sign("independent_reviewer",ns)))
        ne=dict(role_config=native_rc,transport=native_pin,receipt_key=statement["receipt_key"],
            evidence_root=str(nr),evidence_index=nir,isolation_approval_id="approval",isolation_bootstrap=nb)
        base_native=ReviewAuthority(H,index_sha,lambda k,p:None)
        na=open_retained_native_role_authority(native_cr,ne,"A05",ADMIN,[self.output],base_native,
            protect=self.protect,now_ns=lambda:self.now,observe=lambda pid:processes[pid])
        launch=dict(role="A05",project_sha256=project_sha256(self.project),configuration=native_g,
                    enrollment=enrollment,roster=roster)
        self.assertNotEqual(na.index_sha256,index_sha)
        self.assertTrue(na.verify("ua_production_role_launch",launch))
        self.assertFalse(na.verify("ua_production_role_launch",dict(launch,roster={})))
        self.assertTrue(na.verify("round12_gateway_roster",dict(enrollment_sha256=content_digest(enrollment),roster=roster)))
        self.assertIsNone(na.verify("round12_worker_receipt",{}))
        processes[provider["pid"]]=dict(provider,birth_ns=99)
        self.assertFalse(na.verify("ua_production_role_launch",launch))
        processes[provider["pid"]]=provider
        self.assertTrue(na.verify("ua_production_role_launch",launch))
        self.assertFalse(gateway.authority.verify("ua_project_grant_live",{}))
        self.assertFalse(gateway.authority.verify("native_a04_write_grant",{}))
        self.assertFalse(gateway.authority.verify("round12_gateway_dispatch",dict(binding=b,prompt="changed")))
        self.assertNotEqual(index_sha,content_digest(index))
        self.assertEqual(gateway.authority.index_sha256,content_digest(index))
        from server.ua_scientific_gateway import scientific_project_index
        self.assertEqual(scientific_project_index(gateway),index_sha)
        gateway.scientific_project_index_sha256="f"*64
        with self.assertRaisesRegex(PermissionError,"index linkage"):
            scientific_project_index(gateway)
        gateway.scientific_project_index_sha256=index_sha
        base=ReviewAuthority(H,index_sha,lambda k,p:False)
        evaluator=bind_gateway_scientific_evaluator(base,gateway,service_sid=REVIEWER,
            writer_sids={WRITER,DELEGATE},administrator_sid=ADMIN,native_roots=[self.output],
            observe_process=lambda c:c.observation(),protect=self.protect,kinds={kind})
        self.assertEqual(calls.count("start"),0)
        self.assertEqual(calls.count("turn"),0)
        # Production one-shot entry must generate the original signature, not
        # consume a test-created review file.
        target=review_root/(content_digest(payload)+"-review.json")
        self.assertFalse(target.exists())
        from server.ua_node_delegation import advance_project_publication
        delegate_key_dir=self.root/"delegate-private";delegate_key_dir.mkdir()
        dk=delegate_key_dir/"delegate.key"
        dk.write_bytes(self.keys["node_delegate"].private_bytes(Encoding.Raw,PrivateFormat.Raw,NoEncryption()))
        producer_inbox=self.root/"producer-inbox";producer_inbox.mkdir()
        producer_reviews=self.root/"producer-review-inbox";producer_reviews.mkdir()
        service=self.write("delegate-service.json",dict(schema=SERVICE_SCHEMA,administrator_sid=ADMIN,
            node_delegation=self.config["node_delegation"],project_grant_trust=self.config["project_grant_trust"],
            recovery_trust=self.config["recovery_trust"],roots=[str(self.output)],key_path=str(dk),
            publication_root=str(publication),source_sha256=self.config["source_sha256"],request_root=str(producer_inbox)))
        def advance_publication(cfg,purpose,bootstrap,live=None):
            return advance_project_publication(service,cfg,ADMIN,purpose=purpose,index_sha256=index_sha,
                review_bootstrap=bootstrap,review_request_root=producer_reviews,live_authority_ref=live,
                protect=self.protect,now_ns=lambda:self.now)
        pending=staged_advance()
        self.assertEqual(pending["status"],"AWAITING_INDEPENDENT_REVIEW")
        request=pending["reference"]
        with patch("server.a04_windows_peer.local_process_identity",return_value=me):
            result=run_project_review(request,ADMIN,[self.output],protect=self.protect,
                now_ns=lambda:self.now,observe=lambda pid:processes[pid],exchange=exchange)
        self.assertTrue(target.is_file())
        review=json.loads(target.read_bytes())
        self.assertIs(evaluator.verify(kind,payload),True)
        self.assertEqual(calls.count("start"),1)
        self.assertEqual(calls.count("turn"),1)
        bad=self.write("forged-isolation-proof.json",dict(statement=statement,
            review=dict(self.sign("independent_reviewer",statement),
                        signature=self.sign("resource_admin",statement)["signature"])))
        with self.assertRaises(PermissionError):opened(bad)
        processes[provider["pid"]]=dict(provider,birth_ns=4)
        self.assertIsNone(evaluator.verify(kind,payload))
        processes[provider["pid"]]=provider
        original_probe=(evidence_root/"os_write.json").read_bytes()
        (evidence_root/"os_write.json").write_bytes(b"changed")
        self.assertFalse(gateway.authority.verify("round13_actual_isolation_probe",dict(receipt_id="os_write")))
        self.assertIsNone(evaluator.verify(kind,payload))
        self.assertEqual(calls.count("turn"),1)
        gateway.client.close()
        # Reuse exactly the review produced above: no manual fixture signature,
        # no second provider call and no replacement of the published receipt.
        (evidence_root/"os_write.json").write_bytes(original_probe)
        original_review=target.read_bytes()
        self.assertEqual(run_project_review(request,ADMIN,[self.output],protect=self.protect,now_ns=lambda:self.now,
            observe=lambda pid:processes[pid],exchange=lambda *args: self.fail("replay must not start provider")),result)
        self.assertEqual(target.read_bytes(),original_review)
        self.assertEqual(result["reference"]["path"],str(target))
        review_ref=result["reference"]
        self.assertEqual(target.read_bytes(),canonical(review))
        self.assertEqual(read_project_review_artifact(cr,proof,result["reference"],ADMIN,[self.output],
            purpose="UA_PROJECT_GRANT",index_sha256=index_sha,protect=self.protect,now_ns=lambda:self.now),review)
        copied=self.write("copied-review.json",review)
        with self.assertRaisesRegex(PermissionError,"exact signed project review publication slot"):
            read_project_review_artifact(cr,proof,copied,ADMIN,[self.output],purpose="UA_PROJECT_GRANT",
                index_sha256=index_sha,protect=self.protect,now_ns=lambda:self.now)
        pending=staged_advance()
        self.assertEqual(pending["status"],"AWAITING_DELEGATE")
        delegate_request=pending["reference"]
        with patch("server.ua_node_delegation.local_process_identity",return_value=self.identity):
            result=run_delegate_request(initial_service,delegate_request,ADMIN,protect=self.protect,now_ns=lambda:self.now)
        self.config["project_grant_receipt"]=result["reference"]
        self.assertTrue(signed_project_authority(self.config,ReviewAuthority(H,index_sha,lambda k,p:True),
            ADMIN,[self.output],now_ns=lambda:self.now,protect=self.protect).verify("ua_project_grant",project_grant(self.project)))
        # Commissioning is built only AFTER the actual grant is published.
        # Reuse the original gateway DB, enrollment and first call, with
        # a new controlled role instance and newly bound isolation evidence.
        grant_ref=result["reference"];original_grant=Path(grant_ref["path"]).read_bytes()
        old_row=gateway._row(b["idempotency_key"])
        # Retired role proof and its separate review file may be unavailable.
        # The original signed grant embeds the review: restore its exact bytes
        # through the real delegate, without opening another role or signing.
        old_proof=Path(proof["path"]);proof_bytes=old_proof.read_bytes()
        old_proof.unlink();target.unlink()
        grant_target=Path(grant_ref["path"]);grant_target.unlink()
        with patch("server.ua_node_delegation.issue_delegated_packet",side_effect=AssertionError("no new grant")), \
             patch("server.ua_gateway_bootstrap.open_scientific_gateway",side_effect=AssertionError("no retired role")):
            restore=staged_advance()
            self.assertEqual((restore["status"],restore["purpose"]),("AWAITING_DELEGATE","UA_PROJECT_GRANT"))
            self.assertIsNone(json.loads(Path(restore["reference"]["path"]).read_bytes())["review"])
            with patch("server.ua_node_delegation.local_process_identity",return_value=self.identity):
                restored=run_delegate_request(initial_service,restore["reference"],ADMIN,
                    protect=self.protect,now_ns=lambda:self.now)
            self.assertEqual(restored["reference"],grant_ref)
            self.assertEqual(grant_target.read_bytes(),original_grant)
            stage2=staged_advance()
        self.assertEqual(calls.count("turn"),1)
        self.assertEqual(original_db.read_bytes(),original_db_bytes)
        self.assertFalse(old_proof.exists())
        # Once the grant stage has been retained, loss of both authoritative
        # copies must not be treated as FIRST or a request for a new review.
        backup=publication/".original-publications"/grant_target.name
        backup_bytes=backup.read_bytes();grant_target.unlink();backup.unlink()
        with self.assertRaisesRegex(PermissionError,"original publication and retained copy both unavailable"):
            staged_advance()
        backup.write_bytes(backup_bytes);grant_target.write_bytes(original_grant)
        old_proof.write_bytes(proof_bytes);target.write_bytes(original_review)
        self.assertEqual(stage2["status"],"AWAITING_INDEPENDENT_ISOLATION")
        self.assertEqual(stage2["purpose"],"UA_PROJECT_COMMISSIONING")
        cr2=stage2["host_config"]
        second=build("UA_PROJECT_COMMISSIONING",cr2,roster,self.live)
        b2=second["task"]["binding"];prompt2=second["task"]["prompt"];roster2=second["roster"]
        self.assertEqual(len(roster2),2)
        self.assertEqual(roster2[b["idempotency_key"]],roster[b["idempotency_key"]])
        self.assertEqual(second["statement"],commissioning_statement(self.config,ADMIN,self.live))
        self.assertEqual(build("UA_PROJECT_COMMISSIONING",cr2,roster2,self.live),second)
        rc2=stage2["role_config"]
        self.assertEqual(json.loads(Path(rc2["path"]).read_bytes())["roster"],roster2)
        server2=dict(server,pid=server["pid"]+2000,birth_ns=20)
        provider2=dict(provider,pid=provider["pid"]+2000,birth_ns=21)
        processes.update({server2["pid"]:server2,provider2["pid"]:provider2})
        pin2=dict(pin,server_identity=server2,provider_identity=provider2,role_config_sha256=rc2["sha256"])
        g2=dict(g,role_transport=pin2)
        obs2=dict(observation,pid=provider2["pid"],process_birth_id=str(provider2["birth_ns"]),
            configuration_sha256=content_digest(g2),service_identity=server2,provider_identity=provider2)
        binding2=dict(binding,configuration_sha256=content_digest(g2),process=obs2)
        evidence2=self.root/"isolation-commissioning";evidence2.mkdir()
        index2={}
        for probe,expected in PROBES.items():
            ref=self.write("isolation-commissioning/"+probe+".json",dict(receipt_id=probe,binding=binding2,
                probe=probe,actual=expected,evidence_class="actual_host",producer_worker="controlled-observer",
                observation=dict(controlled=True),observed_at=time.time()))
            index2[probe]=dict(path=probe+".json",sha256=ref["sha256"])
        ref=self.write("isolation-commissioning/approval.json",dict(receipt_id="approval",binding=binding2,
            decision="APPROVE_ACTUAL_ISOLATION",probes={p:p for p in PROBES},
            reviewer_worker="controlled-independent",reviewer_role="A07"))
        index2["approval"]=dict(path="approval.json",sha256=ref["sha256"])
        ir2=self.write("isolation-commissioning-index.json",index2)
        statement2=dict(statement,role_config=rc2,transport=pin2,evidence_index=ir2,evidence_root=str(evidence2))
        proof2=self.write(str(Path(stage2["bootstrap_slot"]).relative_to(self.root)),dict(statement=statement2,
            review=self.sign("independent_reviewer",statement2)))
        decision2=dict(decision="ALLOW",scope_sha256=content_digest(dict(
            kind=PROJECT_REVIEW_KINDS["UA_PROJECT_COMMISSIONING"],payload=second["statement"])),
            reason="controlled commissioning scientific decision",evidence_sha256=[source["sha256"]],
            findings=findings(PROJECT_REVIEW_KINDS["UA_PROJECT_COMMISSIONING"]))
        def start2(cwd):calls.append("start2");return "thread2"
        def turn2(th,p):calls.append("turn2");return "turn2"
        def read2(th,tr):
            if th=="thread":return read(th,tr)
            return dict(thread_id=th,turn_id=tr,status="completed",outputs=[dict(text=json.dumps(decision2))],
                input_sha256=hashlib.sha256(prompt2.encode()).hexdigest())
        client2=SimpleNamespace(start_thread=start2,start_turn=turn2,read_turn=read2,start_observation=lambda t,v:None)
        info2=dict(info,role_config_sha256=rc2["sha256"],roster_sha256=content_digest(roster2),
            service_identity=server2,provider_identity=provider2)
        relay2=RoleLifecycle(client2,str(workspace),{k:v["prompt"] for k,v in roster2.items()},info2)
        def exchange2(name,expected,req):
            self.assertEqual(expected,server2)
            return dict(ok=True,result=relay2.dispatch(req))
        live_ref=self.write("commission-live-enrollment.json",self.live)
        pending=staged_advance()
        self.assertEqual(pending["status"],"AWAITING_INDEPENDENT_REVIEW")
        req2=pending["reference"]
        target2=review_root/(content_digest(second["statement"])+"-review.json")
        self.assertFalse(target2.exists())
        with patch("server.a04_windows_peer.local_process_identity",return_value=me):
            rv2=run_project_review(req2,ADMIN,[self.output],protect=self.protect,now_ns=lambda:self.now,
                observe=lambda pid:processes[pid],exchange=exchange2)
        self.assertEqual(rv2["reference"]["path"],str(target2))
        self.assertEqual(gateway._row(b["idempotency_key"]),old_row)
        self.assertEqual(calls.count("turn"),1)
        self.assertEqual(calls.count("turn2"),1)
        pending=staged_advance()
        self.assertEqual(pending["status"],"AWAITING_DELEGATE")
        delegate_request2=pending["reference"]
        with patch("server.ua_node_delegation.local_process_identity",return_value=self.identity):
            cresult=run_delegate_request(initial_service,delegate_request2,ADMIN,protect=self.protect,now_ns=lambda:self.now)
        self.assertTrue(open_commissioned_authority(self.config,self.resource,ReviewAuthority(H,index_sha,lambda k,p:True),
            ADMIN,cresult["reference"],protect=self.protect,now_ns=lambda:self.now).verify("ua_original_resource_receipt",
                dict(reference=self.config["resource_receipt"],receipt=self.resource)))
        self.assertEqual(Path(grant_ref["path"]).read_bytes(),original_grant)
        # The completed technical commissioning is also recoverable without
        # the retired scientific service or a new review. Check exact scope,
        # signature, and identical archive before any restore request.
        commission_target=Path(cresult["reference"]["path"])
        commission_bytes=commission_target.read_bytes()
        commission_backup=publication/".original-publications"/commission_target.name
        proof2_path=Path(proof2["path"]);proof2_bytes=proof2_path.read_bytes();proof2_path.unlink()
        def original_commission(index=index_sha):
            return advance_project_publication(initial_service,cr2,ADMIN,purpose="UA_PROJECT_COMMISSIONING",
                index_sha256=index,live_authority_ref=seed_live_ref,original_only=True,
                protect=self.protect,now_ns=lambda:self.now)
        seed_live_ref=json.loads(Path(seed_ref["path"]).read_bytes())["live_authority"]
        with patch("server.ua_node_delegation.issue_delegated_packet",side_effect=AssertionError("no new commissioning")):
            self.assertEqual(original_commission()["reference"],cresult["reference"])
            with self.assertRaises(PermissionError):original_commission("f"*64)
            forged=json.loads(commission_bytes);forged["review"]["signature"]=forged["approval"]["signature"]
            commission_target.write_bytes(canonical(forged));commission_backup.write_bytes(canonical(forged))
            with self.assertRaises(PermissionError):original_commission()
            commission_backup.write_bytes(commission_bytes);commission_target.unlink()
            recovery=original_commission()
            self.assertEqual(recovery["status"],"AWAITING_DELEGATE")
            with patch("server.ua_node_delegation.local_process_identity",return_value=self.identity):
                restored=run_delegate_request(initial_service,recovery["reference"],ADMIN,
                    protect=self.protect,now_ns=lambda:self.now)
                self.assertEqual(restored["reference"],cresult["reference"])
                # Even a previously valid restore request cannot issue again
                # if both original copies have disappeared.
                commission_target.unlink();commission_backup.unlink()
                with self.assertRaisesRegex(PermissionError,"original signed publication unavailable"):
                    run_delegate_request(initial_service,recovery["reference"],ADMIN,
                        protect=self.protect,now_ns=lambda:self.now)
                commission_target.write_bytes(commission_bytes);commission_backup.write_bytes(commission_bytes)
        proof2_path.write_bytes(proof2_bytes)
        # Drive the same actual resource, reviewer and delegate artifacts
        # from the new protected prepared-project intake, with no new signer.
        from server.ua_node_delegation import advance_project_publication,publish_immutable_request
        from server.ua_host_entry import advance_commissioned_project,scan_commissioned_projects
        from server.ua_gateway_bootstrap import scan_project_review_inbox
        inbox=self.root/"auto-delegate-inbox";inbox.mkdir()
        reviews=self.root/"auto-review-inbox";reviews.mkdir()
        compositions=self.root/"auto-compositions";compositions.mkdir()
        manifests=self.root/"auto-manifests";manifests.mkdir()
        intake=self.root/"auto-intake";intake.mkdir()
        service2=self.write("auto-delegate-service.json",dict(json.loads(Path(service["path"]).read_bytes()),
            request_root=str(inbox)))
        db=self.controller/"coordinator.sqlite";db.write_bytes(b"controlled original Coordinator")
        db_before=db.read_bytes()
        seed=dict(schema="ua-project-intake/1",service=service2,host_config=cr,
            grant_bootstrap=proof,commissioning_bootstrap=proof2,live_authority=live_ref,
            review_request_root=str(reviews),composition_root=str(compositions),
            manifest_root=str(manifests),coordination_db=str(db),output_root=str(self.output),roles={})
        intake_ref=publish_immutable_request(intake,seed,ADMIN,protect=self.protect)
        def advance():
            return advance_commissioned_project(intake_ref,ADMIN,protect=self.protect,now_ns=lambda:self.now)
        with patch("server.ua_node_delegation.issue_delegated_packet",side_effect=AssertionError("no new signature")), \
             patch("server.ua_gateway_bootstrap.open_scientific_gateway",side_effect=AssertionError("no new AI turn")):
            final=advance()
            self.assertEqual(final["status"],"MANIFEST_PUBLISHED")
            mpath=Path(final["manifest"]["path"]);original_manifest=mpath.read_bytes()
            self.assertEqual(advance(),final)
            mpath.unlink()
            self.assertEqual(advance(),final)
            self.assertEqual(mpath.read_bytes(),original_manifest)
            self.assertEqual(db.read_bytes(),db_before)
            self.assertEqual(Path(grant_ref["path"]).read_bytes(),original_grant)
            (intake/"invalid.json").write_text("bad",encoding="utf-8")
            rows=scan_commissioned_projects(intake,ADMIN,protect=self.protect,now_ns=lambda:self.now)["results"]
            self.assertEqual({r["status"] for r in rows},{"MANIFEST_PUBLISHED","PROJECT_BLOCKED"})
            # A transport response can be lost while processing one request.
            # Keep its state unknown and consume the other original request
            # through the actual production entry in the same scan.
            lost=intake/("0"*64+".json");lost.touch()
            def intake_response(ref,*args,**kwargs):
                if Path(ref["path"])==lost:
                    raise EOFError("lost original intake response")
                return advance_commissioned_project(ref,*args,**kwargs)
            with patch("server.ua_host_entry.advance_commissioned_project",side_effect=intake_response) as call:
                scanned=scan_commissioned_projects(intake,ADMIN,protect=self.protect,
                    now_ns=lambda:self.now)["results"]
                self.assertEqual([x.args[0]["path"] for x in call.call_args_list].count(str(lost)),1)
            self.assertEqual({r["status"] for r in scanned},
                {"REQUEST_UNCONFIRMED","MANIFEST_PUBLISHED","PROJECT_BLOCKED"})
            uncertain=next(r for r in scanned if r["request"]==lost.name)
            self.assertEqual((uncertain["publication"],uncertain["native_execution"]),("UNKNOWN","NOT_RUN"))
            lost.unlink()
            # Real reviewer inbox replay uses original signed publication.
            review_req=publish_immutable_request(reviews,json.loads(Path(request["path"]).read_bytes()),
                ADMIN,protect=self.protect)
            (reviews/"invalid.json").write_text("bad",encoding="utf-8")
            rows=scan_project_review_inbox(reviews,ADMIN,[self.output],protect=self.protect,
                now_ns=lambda:self.now,observe=lambda pid:me)["results"]
            self.assertEqual({r["status"] for r in rows},{"INDEPENDENT_PROJECT_REVIEW_PUBLISHED","REQUEST_BLOCKED"})
            lost=reviews/("0"*64+".json");lost.touch()
            def review_response(ref,*args,**kwargs):
                if Path(ref["path"])==lost:
                    raise EOFError("lost original provider response")
                return run_project_review(ref,*args,**kwargs)
            with patch("server.ua_gateway_bootstrap.run_project_review",side_effect=review_response) as call:
                scanned=scan_project_review_inbox(reviews,ADMIN,[self.output],protect=self.protect,
                    now_ns=lambda:self.now,observe=lambda pid:me)["results"]
                self.assertEqual([x.args[0]["path"] for x in call.call_args_list].count(str(lost)),1)
            self.assertEqual({r["status"] for r in scanned},
                {"REQUEST_UNCONFIRMED","INDEPENDENT_PROJECT_REVIEW_PUBLISHED","REQUEST_BLOCKED"})
            uncertain=next(r for r in scanned if r["request"]==lost.name)
            self.assertEqual((uncertain["publication"],uncertain["native_execution"]),("UNKNOWN","NOT_RUN"))
            lost.unlink()
            self.assertEqual(Path(review_ref["path"]).read_bytes(),original_review)
            # The retained independent bytes repair a deleted publication
            # without another provider turn or any signer call.
            target.unlink()
            restored=run_project_review(request,ADMIN,[self.output],protect=self.protect,
                now_ns=lambda:self.now,observe=lambda pid:me)
            self.assertEqual(restored["reference"],review_ref)
            self.assertEqual(target.read_bytes(),original_review)
            grant_target=Path(grant_ref["path"])
            grant_target.unlink()
            with patch("server.ua_node_delegation.local_process_identity",return_value=self.identity):
                recovered=run_delegate_request(initial_service,delegate_request,ADMIN,
                    protect=self.protect,now_ns=lambda:self.now)
            self.assertEqual(recovered["reference"],grant_ref)
            self.assertEqual(grant_target.read_bytes(),original_grant)
            self.assertEqual(advance(),final)
        Path(pir["path"]).write_bytes(b"changed")
        with self.assertRaisesRegex(PermissionError,"hash mismatch"):
            read_project_review_artifact(cr,proof,review_ref,ADMIN,[self.output],
                purpose="UA_PROJECT_GRANT",index_sha256=index_sha,protect=self.protect,now_ns=lambda:self.now)
        self.assertEqual(calls.count("turn"),1)
        self.assertEqual(calls.count("turn2"),1)


    def test_delegate_inbox_isolates_bad_requests_and_preserves_receipts(self):
        import hashlib
        from server.ua_node_delegation import scan_delegate_inbox,run_delegate_request,SERVICE_SCHEMA,REQUEST_SCHEMA
        from server.pc10_host_primitives import source_digest
        from cryptography.hazmat.primitives.serialization import PrivateFormat,NoEncryption
        inbox=self.root/"inbox";inbox.mkdir()
        keys=self.root/"delegate-keys";keys.mkdir()
        publication=self.root/"published-inbox";publication.mkdir()
        self.node["publication_root"]=str(publication);self.install_node()
        key=keys/"delegate.key";key.write_bytes(self.keys["node_delegate"].private_bytes(
            Encoding.Raw,PrivateFormat.Raw,NoEncryption()))
        self.config["source_sha256"]=source_digest()
        startup=self.write("inbox-service.json",dict(schema=SERVICE_SCHEMA,administrator_sid=ADMIN,
            node_delegation=self.config["node_delegation"],project_grant_trust=self.config["project_grant_trust"],
            recovery_trust=self.config["recovery_trust"],roots=[str(self.output)],key_path=str(key),
            publication_root=str(publication),source_sha256=self.config["source_sha256"],request_root=str(inbox)))
        def submit(raw):
            sha=hashlib.sha256(raw).hexdigest()
            path=inbox/(sha+".json");path.write_bytes(raw)
            return dict(path=str(path),sha256=sha)
        cr=self.write("inbox-resource-config.json",self.config)
        from server.ua_node_delegation import advance_project_publication
        pending=advance_project_publication(startup,cr,ADMIN,purpose="RESOURCE",index_sha256=I,
            protect=self.protect,now_ns=lambda:self.now)
        self.assertEqual(pending["status"],"AWAITING_DELEGATE")
        resource=pending["reference"]
        self.assertEqual(advance_project_publication(startup,cr,ADMIN,purpose="RESOURCE",index_sha256=I,
            protect=self.protect,now_ns=lambda:self.now),pending)
        blocked=submit(b"{invalid JSON")
        (inbox/"unfinished.tmp").write_bytes(b"not committed")
        def scan():
            with patch("server.ua_node_delegation.local_process_identity",return_value=self.identity):
                return scan_delegate_inbox(startup,ADMIN,protect=self.protect,now_ns=lambda:self.now)
        rows={x["request"]:x for x in scan()["results"]}
        self.assertEqual(rows[Path(blocked["path"]).name]["status"],"REQUEST_BLOCKED")
        r=rows[Path(resource["path"]).name]
        self.assertEqual(r["status"],"DELEGATED_ARTIFACT_PUBLISHED")
        lost=inbox/("0"*64+".json");lost.touch()
        def delegate_response(service,ref,*args,**kwargs):
            if Path(ref["path"])==lost:
                raise EOFError("lost original delegate response")
            return run_delegate_request(service,ref,*args,**kwargs)
        with patch("server.ua_node_delegation.run_delegate_request",side_effect=delegate_response) as call:
            scanned={x["request"]:x for x in scan()["results"]}
            self.assertEqual([x.args[1]["path"] for x in call.call_args_list].count(str(lost)),1)
        self.assertEqual(scanned[Path(resource["path"]).name],r)
        uncertain=scanned[lost.name]
        self.assertEqual((uncertain["status"],uncertain["publication"],uncertain["native_execution"]),
            ("REQUEST_UNCONFIRMED","UNKNOWN","NOT_RUN"))
        lost.unlink()
        self.config["resource_receipt"]=r["reference"]
        review=self.write("inbox-grant-review.json",self.sign("independent_reviewer",grant_statement(self.config,ADMIN,I)))
        cr2=self.write("inbox-grant-config.json",self.config)
        grant=submit(canonical(dict(schema=REQUEST_SCHEMA,host_config=cr2,purpose="UA_PROJECT_GRANT",
            index_sha256=I,review=review,live_authority=None)))
        rows={x["request"]:x for x in scan()["results"]}
        g=rows[Path(grant["path"]).name]
        self.assertEqual(g["status"],"DELEGATED_ARTIFACT_PUBLISHED")
        original=Path(g["reference"]["path"]).read_bytes()
        with patch("server.ua_node_delegation.issue_delegated_packet",
                   side_effect=AssertionError("retained grant cannot be signed again")):
            self.assertEqual({x["request"]:x for x in scan()["results"]},rows)
        self.assertEqual(Path(g["reference"]["path"]).read_bytes(),original)
        copied=self.write("outside-inbox.json",json.loads(Path(grant["path"]).read_bytes()))
        with patch("server.ua_node_delegation.local_process_identity",return_value=self.identity):
            with self.assertRaisesRegex(PermissionError,"exact immutable original delegate inbox request"):
                run_delegate_request(startup,copied,ADMIN,protect=self.protect,now_ns=lambda:self.now)
        Path(blocked["path"]).write_bytes(b"tampered")
        self.assertEqual({x["request"]:x for x in scan()["results"]}[Path(blocked["path"]).name]["status"],
                         "REQUEST_BLOCKED")
        with patch("server.ua_node_delegation.local_process_identity",return_value=dict(self.identity,sid=WRITER)):
            with self.assertRaises(PermissionError):
                scan_delegate_inbox(startup,ADMIN,protect=self.protect,now_ns=lambda:self.now)
        self.assertEqual(len(list(publication.glob("*.json"))),2)
        self.assertEqual(len(list((publication/".original-publications").glob("*.json"))),2)


    def test_installed_live_science_entry_prepares_once_and_uses_commissioned_key(self):
        from server.ua_gateway_bootstrap import (run_installed_scientific_live_service,PURPOSE)
        from server.ua_scientific_gateway import scientific_prompt
        from server.ua_host_entry import SCHEMA
        from server.ua_case_cycle import project_sha256
        from server.pc10_host_primitives import source_digest
        from server.review_authority import content_digest
        from server.host_gateway import HostGateway
        from server.ua_live_authority import open_live_decision_producer,PROTOCOL
        from cryptography.hazmat.primitives.serialization import PrivateFormat,NoEncryption
        import os,hashlib
        from types import SimpleNamespace

        self.config["source_sha256"]=source_digest()
        self.project["cases"][0]["trials"][0]["scope"]["endpoint_id"]="writer"
        me=dict(sid=REVIEWER,pid=os.getpid(),birth_ns=1)
        self.live.update(server_identity=me,allowed_kinds=["ua_case_trial","ua_project_grant_live"])
        workspace=self.root/"live-work";workspace.mkdir()
        profile=self.root/"live-profile";profile.mkdir()
        private=self.root/"live-private";private.mkdir()
        keydir=self.root/"live-keys";keydir.mkdir()
        audit=self.root/"live-audit";audit.mkdir()
        published=self.root/"live-published";published.mkdir()
        proofroot=self.root/"live-isolation";proofroot.mkdir()
        k=keydir/"review.key";k.write_bytes(self.keys["independent_reviewer"].private_bytes(
            Encoding.Raw,PrivateFormat.Raw,NoEncryption()))
        receiptkey=keydir/"receipt.key";receiptkey.write_bytes(b"z"*32)
        evidence=self.write("live-work/source.json",{"controlled":True})
        index=self.write("live-index.json",{"physical":dict(path="live-work/source.json",sha256=evidence["sha256"])})
        index_sha=content_digest(json.loads(Path(index["path"]).read_bytes()))
        with patch("server.ua_node_delegation.local_process_identity",return_value=self.identity):
            grant=issue_delegated_packet(self.config,ADMIN,[self.output],purpose="UA_PROJECT_GRANT",
                index_sha256=index_sha,review=self.sign("independent_reviewer",grant_statement(self.config,ADMIN,index_sha)),
                private_key=self.keys["node_delegate"],protect=self.protect,now_ns=lambda:self.now)
            self.config["project_grant_receipt"]=self.write("installed-live-grant.json",grant)
            commission=issue_delegated_packet(self.config,ADMIN,[self.output],purpose="UA_PROJECT_COMMISSIONING",
                index_sha256=index_sha,review=self.sign("independent_reviewer",commissioning_statement(self.config,ADMIN,self.live)),
                private_key=self.keys["node_delegate"],live_authority=self.live,
                protect=self.protect,now_ns=lambda:self.now)
        cref=self.write("installed-live-commission.json",commission)
        cr=self.write("installed-live-config.json",self.config)
        isolation=self.write("live-isolation-index.json",{"controlled":"isolation"})
        rc=self.write("live-role-config.json",dict(gateway_config=dict(workspace=str(workspace),
            profile=str(profile),gateway_db=str(private/"gateway.sqlite"))))
        statement=dict(purpose=PURPOSE,node_delegation=self.config["node_delegation"],
            project_sha256=project_sha256(self.project),plan_sha256=H,source_sha256=self.config["source_sha256"],
            role_config=rc,transport={},evidence_index=isolation,evidence_root=str(proofroot),
            isolation_approval_id="approval",receipt_key=dict(path=str(receiptkey),sha256=sha_file(receiptkey)),
            service_sid=REVIEWER,expires_ns=self.project["expires_ns"],review_publication_root=str(published),
            project_review_key=dict(path=str(k),sha256=sha_file(k)),project_evidence_index=index)
        proof=self.write("live-proof.json",dict(statement=statement,review=self.sign("independent_reviewer",statement)))
        db=self.controller/"coordinator.sqlite";db.touch()
        manifest=self.write("live-manifest.json",dict(schema=SCHEMA,administrator_sid=ADMIN,host_id=self.host,
            source_sha256=self.config["source_sha256"],host_config=cr,commissioning=cref,index_sha256=index_sha,
            coordination_db=str(db),output_root=str(self.output),roles={}))
        provider_sid="S-1-5-21-100-200-300-1099"
        obs=dict(pid=77,process_birth_id="2",os_identity=provider_sid,provider_instance="scientist")
        enrollment=dict(host_id=self.host,provider_id="codex-app-server",provider_instance="scientist",
            roles=["A05"],native_writes=False,provider_acl="READ_ONLY_ENFORCED",expires_at=time.time()+300)
        payload=dict(original="controlled case");kind="ua_case_trial"
        prompt=scientific_prompt(kind,payload,[evidence])
        b=dict(task_id="t",plan_sha256=H,dispatch_id="science",operation_id="op",host_id=self.host,
            host_enrollment_sha256=content_digest(enrollment),role="A05",scope="independent_review")
        b["idempotency_key"]=content_digest({key:b[key] for key in ("task_id","plan_sha256","dispatch_id","operation_id","host_id")})
        calls=[]
        decision=dict(decision="ALLOW",scope_sha256=content_digest(dict(kind=kind,payload=payload)),
                      reason="controlled finding",evidence_sha256=[evidence["sha256"]])
        def start(cwd):calls.append("start");return "thread"
        def turn(th,p):calls.append("turn");return "turn"
        def read(th,tr):calls.append("read");return dict(thread_id=th,turn_id=tr,status="completed",
            outputs=[dict(text=json.dumps(decision))],input_sha256=hashlib.sha256(prompt.encode()).hexdigest())
        client=SimpleNamespace(start_thread=start,start_turn=turn,read_turn=read,
            observation=lambda:dict(obs),close=lambda:calls.append("close"))
        live_payload=dict(project_sha256=project_sha256(self.project),
            receipt=self.config["project_grant_receipt"],trust=self.config["project_grant_trust"])
        live_prompt=scientific_prompt("ua_project_grant_live",live_payload,[evidence])
        b2=dict(b,dispatch_id="project-live")
        b2["idempotency_key"]=content_digest({key:b2[key] for key in
            ("task_id","plan_sha256","dispatch_id","operation_id","host_id")})
        live_decision=dict(decision="ALLOW",scope_sha256=content_digest(dict(kind="ua_project_grant_live",payload=live_payload)),
            reason="controlled independent project decision",evidence_sha256=[evidence["sha256"]])
        def start2(cwd):
            calls.append("start")
            return "thread"+str(calls.count("start"))
        def turn2(th,p):
            calls.append("turn")
            return "turn"
        # The Gateway canonicalizes roster order by key; bind replies to
        # exact dispatched prompt rather than assuming dictionary ordering.
        started={}
        def turn3(th,p):
            started[th]=p
            return turn2(th,p)
        def read3(th,tr):
            calls.append("read")
            p=started[th];d=decision if p==prompt else live_decision
            return dict(thread_id=th,turn_id=tr,status="completed",outputs=[dict(text=json.dumps(d))],
                input_sha256=hashlib.sha256(p.encode()).hexdigest())
        client.start_thread=start2;client.start_turn=turn3;client.read_turn=read3
        gateway=HostGateway(private/"gateway.sqlite",enrollment=enrollment,
            roster={b["idempotency_key"]:dict(binding=b,prompt=prompt),
                    b2["idempotency_key"]:dict(binding=b2,prompt=live_prompt)},
            authority=ReviewAuthority(H,index_sha,lambda k,p:True),
            client=client,cwd=workspace,receipt_key=b"x"*32,isolation_admission=dict(observation=obs))
        def serve(path,sha,admin,commissioning_ref,**kwargs):
            self.assertEqual(commissioning_ref,cref)
            self.assertEqual(kwargs["installed_manifest"],manifest)
            self.assertEqual(kwargs["endpoint_id"],"writer")
            self.assertEqual(calls,["start","turn","read"]*2)
            evaluator=kwargs["evaluator"]
            with patch("server.ua_live_authority.local_process_identity",return_value=me):
                producer=open_live_decision_producer(self.config,self.resource,ADMIN,cref,
                    evaluator=evaluator,private_key=kwargs["private_key"],
                    protect=self.protect,now_ns=lambda:self.now)
            request=dict(protocol=PROTOCOL,scope=producer.scope,kind=kind,payload=payload,
                         nonce="e"*64,requested_ns=self.now)
            peer=dict(role="A04",sid=WRITER)
            with (patch("server.ua_live_authority.local_process_identity",return_value=me),
                  patch.object(gateway,"dispatch_or_lookup",side_effect=AssertionError("live call must only read"))):
                result=producer.respond(request,observe_peer=lambda:peer)
                self.assertEqual(result["statement"]["decision"],"ALLOW")
                self.keys["independent_reviewer"].public_key().verify(
                    base64.b64decode(result["signature"]),canonical(result["statement"]))
                result=producer.respond(dict(request,kind="ua_project_grant_live",payload={}),observe_peer=lambda:peer)
                self.assertEqual(result["statement"]["decision"],"HOLD")
                result=producer.respond(dict(request,kind="ua_project_grant_live",payload=live_payload),observe_peer=lambda:peer)
                self.assertEqual(result["statement"]["decision"],"ALLOW")
                self.assertIsNone(evaluator.verify("ua_project_grant_live",dict(live_payload,receipt={})))
                Path(evidence["path"]).write_bytes(b"changed")
                self.assertIsNone(evaluator.verify(kind,payload))
            return "controlled live exit"
        with patch("server.ua_host_entry._windows_host",return_value=True),              patch("server.ua_host_entry.protected",side_effect=self.protect),              patch("server.ua_gateway_bootstrap.open_scientific_gateway",return_value=gateway) as opened,              patch("server.ua_live_authority.serve_enrolled_live_authority",side_effect=serve):
            self.assertEqual(run_installed_scientific_live_service(manifest,proof,ADMIN,
                audit_dir=str(audit),endpoint_id="writer",protect=self.protect,
                now_ns=lambda:self.now,observe=lambda pid:me),"controlled live exit")
            self.assertEqual(calls,["start","turn","read"]*2+["close"])
            with self.assertRaisesRegex(PermissionError,"commissioned independent live identity"):
                run_installed_scientific_live_service(manifest,proof,ADMIN,audit_dir=str(audit),
                    endpoint_id="writer",protect=self.protect,now_ns=lambda:self.now,
                    observe=lambda pid:dict(me,sid=WRITER))
            k.write_bytes(b"x"*32)
            with self.assertRaisesRegex(PermissionError,"original live signing key differs"):
                run_installed_scientific_live_service(manifest,proof,ADMIN,audit_dir=str(audit),
                    endpoint_id="writer",protect=self.protect,now_ns=lambda:self.now,observe=lambda pid:me)
            self.assertEqual(opened.call_count,1)

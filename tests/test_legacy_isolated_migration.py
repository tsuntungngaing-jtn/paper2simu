import base64
import hashlib
import json
import socket
import tempfile
import time
import unittest
from pathlib import Path
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat
from server.coordination import Coordinator, initialize as init_coordinator
from server.historical_evidence import canonical
from server.legacy_isolated_migration import initialize, append, verified_history, prepare_review, verify
from server.shared_guard import check_history

class LegacyMigrationTests(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.base=Path(tmp.name).resolve()
        self.roots=[self.base/"old",self.base/"new"]
        for root in self.roots: root.mkdir()
        self.folder=self.roots[0]/"isolated-jobs"/"legacy-001"
        self.folder.mkdir(parents=True)
        self.host=socket.gethostname().casefold()
        self.c=Coordinator(self.base/"coord.sqlite3","fixture")
        init_coordinator(self.c.path,self.c.resource_id,self.roots)
        self.keys=[Ed25519PrivateKey.generate(),Ed25519PrivateKey.generate()]
        self.trust=self.base/"trust.json"
        self.trust.write_text(json.dumps({"host_id":self.host,"resource_id":"fixture","principals":{
            principal:{"role":role,"public_key":base64.b64encode(key.public_key().public_bytes(Encoding.Raw,PublicFormat.Raw)).decode()}
            for principal,role,key in zip(("review","admin"),("independent_reviewer","resource_admin"),self.keys)}}))
        self.req=self.folder/"request.json"
        self.req.write_text(json.dumps({"operation_id":"old-op"}))
        self.state=self.folder/"state.json"
        self.state.write_text(json.dumps({"operation_id":"old-op","status":"process_completed","native_stop_verified":True,
                                         "active_processes":0,"native_stopped_at_unix":time.time()-10}))
        self.proof=self.base/"identity.txt"
        self.proof.write_text("synthetic independent observation")
        initialize(self.c,self.trust)
    def sha(self,p):
        return hashlib.sha256(p.read_bytes()).hexdigest()
    def packet(self):
        s=dict(schema="legacy-isolated/1",folder=str(self.folder),operation_id="old-op",request_sha256=self.sha(self.req),
               state_sha256=self.sha(self.state),host_id=self.host,resource_id="fixture",
               terminal_evidence=[{"path":str(self.proof),"sha256":self.sha(self.proof)}],
               scope="CLEAR_THIS_LEGACY_FOLDER_ONLY",scientific_status="UNVERIFIED",historical_budget="UNCHANGED")
        records={}
        for i,(principal,role) in enumerate((("review","independent_reviewer"),("admin","resource_admin"))):
            stamp=time.time()
            body=dict(protocol="paper2simu-reconciliation-v1",role=role,statement=s,principal=principal,signed_at=stamp)
            if i: body["review"]=records["review"]
            records["review" if i==0 else "approval"]=dict(principal=principal,signed_at=stamp,
                      signature=base64.b64encode(self.keys[i].sign(canonical(body))).decode())
        return dict(statement=s,**records)
    def test_guard_and_idempotence(self):
        with self.assertRaises(ValueError): check_history(self.roots,[])
        p=self.packet()
        self.assertFalse(append(self.c,self.folder,p,self.trust)["existing"])
        self.assertTrue(append(self.c,self.folder,p,self.trust)["existing"])
        legacy=verified_history(self.c,self.roots,self.trust)
        check_history(self.roots,[],operation_id="new-op",legacy_receipts=legacy)
        self.assertEqual(self.c.inspect(),[])
        with self.assertRaises(ValueError): check_history(self.roots,[],operation_id="old-op",legacy_receipts=legacy)
    def test_tampering_and_no_termination(self):
        p=self.packet()
        self.state.write_text(self.state.read_text()+" ")
        with self.assertRaises(ValueError): append(self.c,self.folder,p,self.trust)
        state=json.loads(self.state.read_text())
        state["active_processes"]=1
        self.state.write_text(json.dumps(state))
        with self.assertRaises(ValueError): append(self.c,self.folder,self.packet(),self.trust)
    def test_duplicate_and_changed_bytes_block(self):
        append(self.c,self.folder,self.packet(),self.trust)
        legacy=verified_history(self.c,self.roots,self.trust)
        other=self.roots[1]/"isolated-jobs"/"unresolved"
        other.mkdir(parents=True)
        (other/"request.json").write_text(self.req.read_text())
        with self.assertRaises(ValueError): check_history(self.roots,[],legacy_receipts=legacy)
        self.req.write_text(self.req.read_text()+" ")
        with self.assertRaises(ValueError): verified_history(self.c,self.roots,self.trust)

    def test_prepare_review_signing_protocol_compatibility(self):
        statement = self.packet()["statement"]
        signed = {}
        for idx, (role, principal) in enumerate((("independent_reviewer", "review"), ("resource_admin", "admin"))):
            body = prepare_review(self.c, self.roots, self.folder, statement, self.trust, role, principal, signed.get("review"))
            signature = self.keys[idx].sign(canonical(body))
            signed[("review", "approval")[idx]] = dict(principal=principal, signed_at=body["signed_at"],
                                                       signature=base64.b64encode(signature).decode())
        self.assertEqual(verify(self.c, self.roots, self.folder, dict(statement=statement, **signed), self.trust), statement)
        self.assertEqual(verified_history(self.c, self.roots, self.trust), {})

    def test_preparation_rejects_wrong_role_missing_review_or_changed_original(self):
        statement = self.packet()["statement"]
        for role, principal in (("native_a04_write_grant", "admin"), ("independent_reviewer", "admin"),
                                ("resource_admin", "admin")):
            with self.subTest(role=role), self.assertRaises(ValueError):
                prepare_review(self.c, self.roots, self.folder, statement, self.trust, role, principal)
        self.req.write_text(self.req.read_text() + " ")
        with self.assertRaises(ValueError):
            prepare_review(self.c, self.roots, self.folder, statement, self.trust, "independent_reviewer", "review")

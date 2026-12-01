"""Offline reviewer fixtures only; no real OS or AI authentication claim."""
import unittest
from server.autonomous_a04_review import authorize_scope,review_and_sign
from server.review_authority import content_digest
from server.a04_signed_build import BuildEndpoint,DispatchUncertain
from tests import test_a04_signed_build as base

class AutonomousTests(unittest.TestCase):
    def setUp(self):
        self.fixture=base.Tests("test_three_actions_readback_reopen")
        self.fixture.setUp()
        self.addCleanup(self.fixture.doCleanups)
        f=self.fixture
        self.now=base.NOW
        self.policy=dict(execution_mode="UNATTENDED",human_hold=False,resource_id="resource",
                         endpoint_id="endpoint",case_id="isolated_test",provider_sha256=f.provider.fingerprint(),
                         plan_sha256=base.H,plan_revision="rev1",output_root=str(f.root),a04_peer=f.peer,
                         reviewer_sids={"A05":"S-1-5-21-2005","A07":"S-1-5-21-2007"},
                         service_sids={"A05":"S-1-5-21-3005","A07":"S-1-5-21-3007"},
                         principals={"A05":"review0","A07":"review1"},expires_ns=self.now+1000,max_grant_ns=80,
                         models={"fixture":{"create_name":"fixture","parameters":{"L":["2[mm]","3[mm]"]},
                                            "save_paths":[str(f.root/"fixture.mph")]}})
        self.endpoint=BuildEndpoint(provider=f.provider,journal=f.journal,trust=f.trust,now_ns=lambda:self.now,
                                     coordinator=f.c,history_check=f.endpoint.history_check,
                                     authorize_scope=lambda s,n:authorize_scope(self.policy,s,n))
    def peer(self,role):
        return dict(role=role,worker_id="reviewer-"+role,session_id="session-"+role,endpoint_id="endpoint",
                    sid=self.policy["reviewer_sids"][role],pid=20 if role=="A05" else 30,birth_ns=1)
    def sign(self,scope,role,decision="ALLOW",peer=None):
        review=dict(decision=decision,scope_sha256=content_digest(scope),reason="offline independent fixture review",
                    evidence_sha256=[base.H])
        return review_and_sign(policy=self.policy,scope=scope,review=review,role=role,
                               observe_reviewer=lambda:peer if peer is not None else self.peer(role),
                               private_key=self.fixture.keys[0 if role=="A05" else 1],now_ns=lambda:self.now)
    def request(self,scope):
        return {"scope":scope,"approvals":[self.sign(scope,r)["approval"] for r in ("A05","A07")]}
    def execute(self,scope):
        return self.endpoint.dispatch(self.request(scope),lambda:self.fixture.peer)
    def test_unattended_create_modify_repair_save_no_human_callback(self):
        f=self.fixture
        self.assertEqual(self.execute(f.scope())["decision"],"ALLOW")
        self.assertEqual(self.execute(f.scope("parameter",{"name":"L","expression":"2[mm]"},"op2"))["decision"],"ALLOW")
        # A subsequent independent review can reject the first candidate and
        # authorize a fresh in-scope correction without a human signature.
        s=f.scope("parameter",{"name":"L","expression":"3[mm]"},"op3")
        self.assertNotIn("approval",self.sign(s,"A07","DENY"))
        s=f.scope("parameter",{"name":"L","expression":"3[mm]"},"op4")
        self.assertEqual(self.execute(s)["readback"]["state"]["parameters"],{"L":"3[mm]"})
        s=f.scope("save",{"path":str(f.root/"fixture.mph")},"op5")
        self.assertTrue(self.execute(s)["readback"]["reopen_verified"])
    def test_supervised_does_not_wait_for_optional_window(self):
        self.policy["execution_mode"]="SUPERVISED"
        self.assertEqual(self.execute(self.fixture.scope())["decision"],"ALLOW")
    def test_human_required_does_not_auto_sign(self):
        self.policy["execution_mode"]="HUMAN_REQUIRED"
        with self.assertRaises(PermissionError): self.sign(self.fixture.scope(),"A05")
    def test_hold_revokes_already_issued_grant(self):
        req=self.request(self.fixture.scope());self.policy["human_hold"]=True
        with self.assertRaises(PermissionError):self.endpoint.dispatch(req,lambda:self.fixture.peer)
        self.assertEqual(self.fixture.c.inspect(),[])
    def test_no_role_impersonation_or_shared_signers(self):
        s=self.fixture.scope()
        with self.assertRaises(PermissionError):self.sign(s,"A05",peer=self.fixture.peer)
        self.policy["service_sids"]["A07"]=self.policy["service_sids"]["A05"]
        with self.assertRaises(PermissionError):self.sign(s,"A05")
    def test_scope_expansion_denied(self):
        f=self.fixture
        for key,value in (("case_id","P044"),("plan_revision","rev2"),("resource_id","production"),
                          ("model_id","outside"),("expires_ns",self.now+1001)):
            s=f.scope();s[key]=value
            with self.subTest(key=key),self.assertRaises(PermissionError):self.sign(s,"A05")
        with self.assertRaises(PermissionError):
            self.sign(f.scope("parameter",{"name":"L","expression":"999[mm]"},"op2"),"A07")
    def test_tampered_approval_and_replay_remain_denied(self):
        f=self.fixture;s=f.scope();req=self.request(s)
        req["scope"]["arguments"]["name"]="other"
        with self.assertRaises(PermissionError):self.endpoint.dispatch(req,lambda:f.peer)
        s=f.scope();req=self.request(s);self.endpoint.dispatch(req,lambda:f.peer)
        with self.assertRaises(PermissionError):self.endpoint.dispatch(req,lambda:f.peer)
    def test_missing_independent_ai_review_blocks(self):
        f=self.fixture;s=f.scope()
        req={"scope":s,"approvals":[self.sign(s,"A05")["approval"]]}
        with self.assertRaises(PermissionError):self.endpoint.dispatch(req,lambda:f.peer)
    def test_expiry_and_human_hold(self):
        s=self.fixture.scope();self.now+=1001
        with self.assertRaises(PermissionError):self.sign(s,"A07")
    def test_readonly_commissioning_no_policy_then_install_and_hold(self):
        from server.autonomous_a04_review import FixtureTaskGate
        f=self.fixture;missing=[True]
        def load():
            if missing[0]:raise FileNotFoundError("not commissioned")
            return self.policy
        gate=FixtureTaskGate(resource_id="resource",endpoint_id="endpoint",root=str(f.root),
                             host_sid="S-1-5-21-4000",load_policy=load,load_trust=lambda:f.trust)
        with self.assertRaises(PermissionError):gate.authorize(f.scope(),self.now)
        self.assertIsNone(gate.pinned)
        missing[0]=False
        self.assertTrue(gate.authorize(f.scope(),self.now))
        self.policy["human_hold"]=True
        with self.assertRaises(PermissionError):gate.authorize(f.scope(),self.now)
        self.policy["human_hold"]=False
        self.policy["plan_revision"]="rev2"
        with self.assertRaises(PermissionError):gate.authorize(f.scope(),self.now)
    def test_private_key_provisioning_is_explicit_and_non_overwriting(self):
        from server.a04_autonomous_signer_host import initialize_key,_key_file,public_record
        p=self.fixture.base/"private.key"
        record=initialize_key(p)
        self.assertEqual(record,public_record(_key_file(p)))
        self.assertNotIn("private_key",record)
        with self.assertRaises(FileExistsError):initialize_key(p)

if __name__=="__main__":unittest.main()

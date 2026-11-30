"""Offline fixtures; not a real Windows/COMSOL/PC10 authorization certificate."""
import base64
import hashlib
import json
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from cryptography.hazmat.primitives.serialization import Encoding,PublicFormat
from server.a04_signed_build import BuildEndpoint,Journal,DispatchUncertain,save_target
from server.a04_isolated_mph import IsolatedMphBuild
from server.coordination import Coordinator,initialize
from server.historical_evidence import canonical
from server.review_authority import content_digest
from server.shared_guard import check_history

H="a"*64
NOW=10_000

class Model:
    def __init__(self,tag,name):
        self.java=SimpleNamespace(tag=lambda:tag)
        self.name=name;self.params={}
    def parameters(self):return dict(self.params)
    def parameter(self,k,v=None):
        if v is None:return self.params[k]
        self.params[k]=v
    def save(self,path):Path(path).write_text(json.dumps(self.params))
class Client:
    standalone=True;version="fixture"
    java=SimpleNamespace(getComsolVersion=lambda:"fixture-build")
    def __init__(self):self.items=[];self.n=0;self.fail=False
    def models(self):return list(self.items)
    def names(self):return [m.name for m in self.items]
    def caching(self,state):pass
    def create(self,name):
        if self.fail:raise RuntimeError("fixture lost reply")
        self.n+=1;m=Model("tag"+str(self.n),name);self.items.append(m);return m
    def load(self,path):
        m=self.create("reopened");m.params=json.loads(Path(path).read_text());return m
    def remove(self,m):self.items.remove(m)
class Tests(unittest.TestCase):
    def setUp(self):
        t=tempfile.TemporaryDirectory();self.addCleanup(t.cleanup)
        self.base=Path(t.name).resolve();self.root=self.base/"outputs";self.root.mkdir()
        self.c=Coordinator(self.base/"coord.sqlite3","resource")
        initialize(self.c.path,self.c.resource_id,[self.root])
        self.client=Client()
        self.provider=IsolatedMphBuild(self.client,root=self.root,resource_id="resource",endpoint_id="endpoint",host_fingerprint={"fixture":True})
        self.journal=Journal(self.base/"journal.sqlite3");self.journal.initialize()
        self.peer=dict(role="A04",worker_id="worker",session_id="session",endpoint_id="endpoint",sid="S-1-5-21-1001",pid=10,birth_ns=1)
        self.keys=[Ed25519PrivateKey.generate(),Ed25519PrivateKey.generate()]
        self.kinds=["native_a04_endpoint_isolation","native_a04_write_grant"]
        self.trust=dict(resource_id="resource",endpoint_id="endpoint",reviewers={
            "review"+str(i):{"kind":k,"public_key":base64.b64encode(self.keys[i].public_key().public_bytes(Encoding.Raw,PublicFormat.Raw)).decode()}
            for i,k in enumerate(self.kinds)})
        self.endpoint=BuildEndpoint(provider=self.provider,journal=self.journal,trust=self.trust,now_ns=lambda:NOW,
                    coordinator=self.c,history_check=check_history)
    def scope(self,action="create",args=None,op="op1",model="fixture"):
        return dict(resource_id="resource",case_id="isolated_test",provider="comsol_isolated_mph",endpoint_id="endpoint",
            provider_sha256=self.provider.fingerprint(),plan_sha256=H,plan_revision="rev1",operation_id=op,
            model_id=model,model_sha256=self.provider.state_digest(model),output_root=str(self.root),
            action=action,arguments=args if args is not None else {"name":"fixture"},expires_ns=NOW+100,peer=dict(self.peer))
    def request(self,s):
        approvals=[]
        for i,k in enumerate(self.kinds):
            a=dict(kind=k,principal="review"+str(i),decision="ALLOW",scope_sha256=content_digest(s),
                   issued_ns=NOW-10,expires_ns=NOW+50)
            a["signature"]=base64.b64encode(self.keys[i].sign(canonical({"protocol":"paper2simu-a04-build/1","decision":a}))).decode()
            approvals.append(a)
        return dict(scope=s,approvals=approvals)
    def dispatch(self,s):
        return self.endpoint.dispatch(self.request(s),lambda:dict(self.peer))
    def test_three_actions_readback_reopen(self):
        a=self.dispatch(self.scope())
        self.assertEqual(a["decision"],"ALLOW")
        b=self.dispatch(self.scope("parameter",{"name":"L","expression":"2[mm]"},"op2"))
        self.assertEqual(b["readback"]["state"]["parameters"],{"L":"2[mm]"})
        p=self.root/"fixture.mph"
        c=self.dispatch(self.scope("save",{"path":str(p)},"op3"))
        self.assertTrue(c["readback"]["reopen_verified"])
        self.assertEqual(c["readback"]["mph_sha256"],hashlib.sha256(p.read_bytes()).hexdigest())
        self.assertTrue(all(j["released"] for j in self.c.inspect()))
    def test_four_other_roles_three_actions_denied(self):
        for role in ("A00","A01","A03","A06"):
            for action,args in (("create",{"name":"fixture"}),("parameter",{"name":"L","expression":"3[mm]"}),("save",{"path":str(self.root/"deny.mph")})):
                req=self.request(self.scope(action,args))
                actual=dict(self.peer,role=role,sid="S-1-5-21-2001")
                with self.subTest(role=role,action=action),self.assertRaises(PermissionError):
                    self.endpoint.dispatch(req,lambda:actual)
        self.assertEqual(self.client.models(),[]);self.assertEqual(self.c.inspect(),[])
        self.assertFalse((self.root/"deny.mph").exists())
    def test_exact_signed_action_tamper_and_expiry(self):
        req=self.request(self.scope())
        req["scope"]["arguments"]["name"]="different"
        with self.assertRaises(PermissionError):self.endpoint.dispatch(req,lambda:self.peer)
        s=self.scope();s["expires_ns"]=NOW
        with self.assertRaises(PermissionError):self.dispatch(s)
        self.assertEqual(self.c.inspect(),[])
    def test_wrong_peer_pid_birth_and_wrong_model_digest(self):
        s=self.scope();req=self.request(s)
        for peer in (dict(self.peer,pid=11),dict(self.peer,birth_ns=2)):
            with self.assertRaises(PermissionError):self.endpoint.dispatch(req,lambda:peer)
        s["model_sha256"]="b"*64
        with self.assertRaises(PermissionError):self.dispatch(s)
    def test_existing_file_and_escape(self):
        target=self.root/"existing.mph";target.write_bytes(b"original")
        for p in (target,self.base/"escape.mph",self.root/"NUL.mph",self.root/"absent"/"x.mph"):
            with self.subTest(p=p),self.assertRaises((PermissionError,FileNotFoundError)):
                save_target(self.root,str(p))
        self.assertEqual(target.read_bytes(),b"original")
    def test_lost_reply_retains_original_claim(self):
        self.client.fail=True
        with self.assertRaises(DispatchUncertain):self.dispatch(self.scope())
        self.assertFalse(self.c.get(operation_id="op1")["released"])
        with self.assertRaises(ValueError):self.dispatch(self.scope(op="op2"))
        self.assertEqual(len(self.c.inspect()),1)
    def test_same_key_not_independent(self):
        self.keys[1]=self.keys[0]
        self.endpoint.trust["reviewers"]["review1"]["public_key"]=self.endpoint.trust["reviewers"]["review0"]["public_key"]
        with self.assertRaises(PermissionError):self.dispatch(self.scope())
    def test_existing_operation_not_replayed(self):
        self.dispatch(self.scope())
        with self.assertRaises(PermissionError):self.dispatch(self.scope())
        self.assertEqual(len(self.client.models()),1)
    def test_peer_changes_after_reservation(self):
        req=self.request(self.scope())
        peers=iter([self.peer,dict(self.peer,pid=12)])
        with self.assertRaises(DispatchUncertain):self.endpoint.dispatch(req,lambda:next(peers))
        self.assertEqual(self.client.models(),[])
        self.assertFalse(self.c.get(operation_id="op1")["released"])

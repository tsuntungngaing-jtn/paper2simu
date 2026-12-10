"""Exact-action, independently signed A04 build endpoint for isolated fixtures.

Trusted host owns protected registry/trust/ledger, serializes calls and
supplies actual peer observation. No arbitrary code, solve, or production
attach. No automatic issuer or OS ACL provisioning.
"""
import base64
import hashlib
import json
import os
import re
import sqlite3
import stat
import time
from pathlib import Path
from threading import Lock
from contextlib import closing
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey
from cryptography.exceptions import InvalidSignature
from .review_authority import content_digest
from .historical_evidence import canonical

ID=re.compile(r"[A-Za-z][A-Za-z0-9_]{0,63}")
HASH=re.compile(r"[0-9a-f]{64}")
SID=re.compile(r"S-1-(?:[0-9]+-)*[0-9]+")
SCOPE={"resource_id","case_id","provider","endpoint_id","provider_sha256","plan_sha256",
       "plan_revision","operation_id","model_id","model_sha256","output_root","action",
       "arguments","expires_ns","peer"}
PEER={"role","worker_id","session_id","endpoint_id","sid","pid","birth_ns"}
ACTIONS={"create":{"name"},"parameter":{"name","expression"},"save":{"path"}}

def check(ok,why):
    if not ok: raise PermissionError(why)

def _json_clone(value):
    return json.loads(canonical(value))

def verify_approvals(scope,approvals,trust,now,*,protocol="paper2simu-a04-build/1"):
    check(protocol in {"paper2simu-a04-build/1","paper2simu-a04-native/1"},"unsupported signature domain")
    check(isinstance(approvals,list) and len(approvals)==2,"exact two signed independent decisions required")
    check(isinstance(trust,dict) and set(trust)=={"resource_id","endpoint_id","reviewers"},"protected trust schema invalid")
    check(trust["resource_id"]==scope["resource_id"] and trust["endpoint_id"]==scope["endpoint_id"],"trust scope mismatch")
    keys=set(); principals=set(); kinds=set()
    for a in approvals:
        check(isinstance(a,dict) and set(a)=={"kind","principal","decision","scope_sha256","issued_ns","expires_ns","signature"},"signed decision schema invalid")
        kind=a["kind"]; principal=a["principal"]
        check(kind in {"native_a04_endpoint_isolation","native_a04_write_grant"} and kind not in kinds,"two distinct decision kinds required")
        check(a["decision"]=="ALLOW" and a["scope_sha256"]==content_digest(scope),"decision not bound to exact scope")
        check(type(a["issued_ns"]) is int and type(a["expires_ns"]) is int and 0<a["issued_ns"]<=now<a["expires_ns"]<=scope["expires_ns"],"decision expired or chronology invalid")
        reviewer=trust["reviewers"].get(principal)
        check(isinstance(reviewer,dict) and set(reviewer)=={"kind","public_key"} and reviewer["kind"]==kind,"reviewer not enrolled")
        try:
            key=base64.b64decode(reviewer["public_key"],validate=True)
            sig=base64.b64decode(a["signature"],validate=True)
            body={k:v for k,v in a.items() if k!="signature"}
            Ed25519PublicKey.from_public_bytes(key).verify(sig,canonical({"protocol":protocol,"decision":body}))
        except (ValueError,InvalidSignature,TypeError) as exc:
            raise PermissionError("independent signature invalid") from exc
        check(key not in keys and principal not in principals,"independent keys and principals required")
        keys.add(key); principals.add(principal); kinds.add(kind)
    return [content_digest(a) for a in approvals]

def _canonical_directory(path):
    p=Path(path)
    check(p.is_absolute() and str(p.resolve(strict=True))==str(p) and p.is_dir(),"canonical protected directory required")
    for item in (p,*p.parents):
        st=item.lstat()
        check(not stat.S_ISLNK(st.st_mode) and not getattr(st,"st_file_attributes",0)&0x400,"linked/reparse directory denied")
    return p

def save_target(root,value):
    check(isinstance(value,str) and value and "\x00" not in value,"invalid save path")
    root=_canonical_directory(root)
    p=Path(value)
    check(p.is_absolute() and str(p)==value and p.suffix==".mph","exact absolute MPH path required")
    check(p.stem.upper() not in {"CON","PRN","AUX","NUL",*[f"COM{i}" for i in range(1,10)],*[f"LPT{i}" for i in range(1,10)]} and ID.fullmatch(p.stem) is not None,"restricted fresh fixture basename required")
    # Existing parent, no implicit mkdir; forbid dot, ADS, alias and reparse paths.
    check(p.parent==_canonical_directory(p.parent) and p.parent.is_relative_to(root),"save escapes protected root")
    check(p.resolve(strict=False)==p and not os.path.lexists(p),"existing or aliased save target denied")
    return p

def validate(scope,peer,trust,approvals,provider,now):
    check(isinstance(scope,dict) and set(scope)==SCOPE,"exact action scope required")
    check(isinstance(peer,dict) and set(peer)==PEER and scope["peer"]==peer and peer["role"]=="A04","actual A04 peer mismatch")
    check(isinstance(peer["sid"],str) and SID.fullmatch(peer["sid"]) and type(peer["pid"]) is int and peer["pid"]>0
          and type(peer["birth_ns"]) is int and 0<peer["birth_ns"]<=now,"invalid observed process identity")
    check(all(isinstance(peer[k],str) and peer[k].strip() for k in ("worker_id","session_id","endpoint_id")),"worker/session identity required")
    check(all(isinstance(scope[k],str) and scope[k].strip() for k in SCOPE-{"arguments","peer","expires_ns"}),"missing binding")
    check(all(HASH.fullmatch(scope[k]) for k in ("provider_sha256","plan_sha256","model_sha256")),"digest binding required")
    check(ID.fullmatch(scope["model_id"]) and len(scope["operation_id"])<=128,"invalid model/operation identity")
    check(type(scope["expires_ns"]) is int and now<scope["expires_ns"],"grant expired")
    check(scope["provider"]=="comsol_isolated_mph" and scope["endpoint_id"]==peer["endpoint_id"]==provider.endpoint_id,"provider/endpoint mismatch")
    check(scope["resource_id"]==provider.resource_id and scope["provider_sha256"]==provider.fingerprint(),"actual provider mismatch")
    check(scope["output_root"]==str(provider.root),"output root mismatch")
    check(scope["action"] in ACTIONS and isinstance(scope["arguments"],dict) and set(scope["arguments"])==ACTIONS[scope["action"]],"unsupported or overbroad write")
    args=scope["arguments"]
    if scope["action"] in {"create","parameter"}:
        check(isinstance(args["name"],str) and ID.fullmatch(args["name"]),"invalid exact name")
    if scope["action"]=="parameter":
        check(isinstance(args["expression"],str) and 0<len(args["expression"])<=1024 and not any(ord(c)<32 for c in args["expression"]),"invalid exact expression")
    if scope["action"]=="save": save_target(provider.root,args["path"])
    check(provider.state_digest(scope["model_id"])==scope["model_sha256"],"actual model state digest mismatch")
    provider.preflight(scope["model_id"],scope["action"],args)
    return verify_approvals(scope,approvals,trust,now)

class Journal:
    """Explicit private append-only operation intent/result; never replay unknown."""
    def __init__(self,path):
        self.path=Path(path)
        check(self.path.is_absolute() and self.path.resolve()==self.path,"protected journal path required")
    def initialize(self):
        fd=os.open(self.path,os.O_CREAT|os.O_EXCL|os.O_WRONLY,0o600);os.close(fd)
        with closing(sqlite3.connect(self.path)) as db,db:
            db.execute("CREATE TABLE intents (operation_id TEXT PRIMARY KEY, scope_sha256 TEXT NOT NULL, payload TEXT NOT NULL)")
            db.execute("CREATE TABLE results (operation_id TEXT PRIMARY KEY, payload TEXT NOT NULL)")
            for table in ("intents","results"):
                for action in ("UPDATE","DELETE"):
                    db.execute(f"CREATE TRIGGER {table}_{action.lower()} BEFORE {action} ON {table} BEGIN SELECT RAISE(ABORT,'append-only'); END")
    def _db(self):
        check(self.path.is_file() and self.path.stat().st_nlink==1 and self.path.resolve()==self.path,"original journal unavailable")
        db=sqlite3.connect(self.path.as_uri()+"?mode=rw",uri=True,timeout=5)
        db.execute("PRAGMA synchronous=FULL")
        if db.execute("PRAGMA integrity_check").fetchall()!=[("ok",)] or set(r[0] for r in db.execute("SELECT name FROM sqlite_master WHERE name NOT LIKE 'sqlite_%'"))!={"intents","results","intents_update","intents_delete","results_update","results_delete"}:
            db.close();raise PermissionError("original journal schema/integrity invalid")
        return db
    def begin(self,scope,record):
        with closing(self._db()) as db,db:
            db.execute("BEGIN IMMEDIATE")
            check(db.execute("SELECT 1 FROM intents WHERE operation_id=?",(scope["operation_id"],)).fetchone() is None,"original operation already recorded; reconcile")
            check(db.execute("SELECT 1 FROM intents LEFT JOIN results USING(operation_id) WHERE results.operation_id IS NULL").fetchone() is None,"unresolved original write; reconcile")
            db.execute("INSERT INTO intents VALUES (?,?,?)",(scope["operation_id"],content_digest(scope),canonical(record).decode()))
    def finish(self,operation_id,result):
        with closing(self._db()) as db,db:
            db.execute("BEGIN IMMEDIATE")
            check(db.execute("SELECT 1 FROM intents WHERE operation_id=?",(operation_id,)).fetchone() is not None,"original intent missing")
            db.execute("INSERT INTO results VALUES (?,?)",(operation_id,canonical(result).decode()))

class DispatchUncertain(RuntimeError):
    pass

class BuildEndpoint:
    def __init__(self,*,provider,journal,trust,now_ns=time.time_ns,coordinator,history_check,authorize_scope=None):
        self.provider=provider;self.journal=journal;self.trust=_json_clone(trust);self.now_ns=now_ns
        self.coordinator=coordinator;self.history_check=history_check;self.lock=Lock()
        self.authorize_scope=authorize_scope
        check(authorize_scope is None or callable(authorize_scope),"protected task policy callback required")
        check(not journal.path.is_relative_to(provider.root),"private journal outside writable output required")
        check(coordinator.resource_id==provider.resource_id,"canonical resource mismatch")
    def dispatch(self,request,observe_peer):
        with self.lock:
            check(isinstance(request,dict) and set(request)=={"scope","approvals"},"exact request envelope required")
            request=_json_clone(request);scope=request["scope"];approvals=request["approvals"]
            peer=observe_peer();now=self.now_ns()
            if self.authorize_scope is not None:
                check(self.authorize_scope(scope,now) is True,"task policy denied")
            signatures=validate(scope,peer,self.trust,approvals,self.provider,now)
            record={"scope":scope,"observed_peer":peer,"approvals":approvals,"at_ns":now,"approval_sha256":signatures}
            # The same canonical resource ledger excludes other participating native calls.
            claim=self.coordinator.reserve(scope["operation_id"],{"scope":scope,"output_root":str(self.provider.root)},
                    peer["worker_id"],"a04_scoped_build",check_history=self.history_check)
            check(not claim["existing"],"original resource operation already exists; reconcile")
            try:
                self.journal.begin(scope,record)
                self.coordinator.transition(claim["job_id"],claim["owner"],"launching")
                self.coordinator.transition(claim["job_id"],claim["owner"],"running")
                check(observe_peer()==peer,"peer changed before dispatch")
                validate(scope,peer,self.trust,approvals,self.provider,self.now_ns())
                if self.authorize_scope is not None:
                    check(self.authorize_scope(scope,self.now_ns()) is True,"task policy denied before mutation")
                # Errors or missing readback leave intent and claim unresolved.
                result=self.provider.apply(scope["model_id"],scope["action"],scope["arguments"])
                receipt={"decision":"ALLOW","scope_sha256":content_digest(scope),"operation_id":scope["operation_id"],
                         "job_id":claim["job_id"],"observed_peer":peer,"provider_sha256":self.provider.fingerprint(),
                         "at_ns":self.now_ns(),"readback":result,"approval_sha256":signatures}
                self.journal.finish(scope["operation_id"],receipt)
                self.coordinator.release(claim["job_id"],claim["owner"],{"native_stopped":True,"evidence":receipt})
                return receipt
            except Exception as exc:
                raise DispatchUncertain('original operation retained for reconciliation: '+scope['operation_id']) from exc

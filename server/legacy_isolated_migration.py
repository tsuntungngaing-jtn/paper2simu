"""Explicit local administrative import of reviewed legacy isolated records.

Independent reviewer and resource administrator sign the exact original
request, state and retained terminal evidence. Does not synthesize an old
owner/job_id, change an active claim, or alter scientific/time outcomes.
"""
import argparse
import base64
from contextlib import closing, contextmanager
import hashlib
import json
import math
import os
from pathlib import Path
import socket
import sqlite3
import time
from cryptography.exceptions import InvalidSignature
from .coordination import Coordinator, CoordinationError
from .historical_evidence import canonical, _signer
from .native_first import digest

SCHEMA = {
    "domain":"CREATE TABLE domain (binding TEXT PRIMARY KEY)",
    "receipts":"CREATE TABLE receipts (folder TEXT PRIMARY KEY, operation_id TEXT NOT NULL UNIQUE, packet TEXT NOT NULL, sha256 TEXT NOT NULL)",
}
for table in ("domain","receipts"):
    for action in ("update","delete"):
        name=f"{table}_no_{action}"
        SCHEMA[name]=f"CREATE TRIGGER {name} BEFORE {action} ON {table} BEGIN SELECT RAISE(ABORT, 'append-only'); END"

def _require(ok, why):
    if not ok: raise CoordinationError(why)

def _keys(value, keys):
    _require(isinstance(value,dict) and set(value)==set(keys.split()),"legacy packet schema mismatch")

def _path(path):
    p=Path(path)
    _require(p.is_absolute() and p.resolve(strict=True)==p,"canonical existing path required")
    _require(not (getattr(p.stat(),"st_file_attributes",0)&0x400),"reparse point not allowed")
    return p

def _read(path, sha):
    p=_path(path)
    _require(p.is_file() and p.stat().st_nlink==1 and digest(sha),"reviewed single-link file required")
    raw=p.read_bytes()
    _require(hashlib.sha256(raw).hexdigest()==sha,"legacy artifact hash mismatch")
    return raw

def sidecar(c):
    return c.path.with_name(c.path.name+".legacy-isolated.sqlite3")

def _binding(c,trust,roots):
    trust=_path(trust)
    protected=(c.path,sidecar(c),trust)
    for root in roots:
        _require(_path(root).is_dir() and not any(p.is_relative_to(root) for p in protected),"private ledger/trust must be outside enrolled output roots")
    for p in protected:
        if p.exists():
            _require(_path(p).stat().st_nlink==1,"ledger alias")
    st=c.path.stat()
    _require(bool(st.st_ino),"coordination file identity required")
    return canonical([str(c.path),st.st_dev,st.st_ino,c.resource_id,socket.gethostname().casefold(),str(trust)]).decode()

def initialize(c,trust):
    with c.history_snapshot() as (roots,_):
        binding=_binding(c,trust,roots)
        fd=os.open(sidecar(c),os.O_CREAT|os.O_EXCL|os.O_WRONLY,0o600)
        os.close(fd)
        with closing(sqlite3.connect(sidecar(c))) as db,db:
            for sql in SCHEMA.values(): db.execute(sql)
            db.execute("INSERT INTO domain VALUES (?)",(binding,))
            db.execute("PRAGMA user_version=1")

@contextmanager
def _open(c,trust,roots,write=False):
    try:
        p=_path(sidecar(c))
        mode="rw" if write else "ro"
        with closing(sqlite3.connect(p.as_uri()+"?mode="+mode,uri=True)) as db,db:
            db.execute("BEGIN IMMEDIATE" if write else "BEGIN")
            _require(dict(db.execute("SELECT name,sql FROM sqlite_master WHERE name NOT LIKE 'sqlite_%'"))==SCHEMA,"legacy ledger schema invalid")
            _require(db.execute("PRAGMA user_version").fetchone()==(1,) and db.execute("PRAGMA integrity_check").fetchall()==[("ok",)],"legacy ledger corrupt")
            _require(db.execute("SELECT binding FROM domain").fetchall()==[(_binding(c,trust,roots),)],"legacy ledger domain drift")
            yield db
    except (OSError,sqlite3.Error) as exc:
        raise CoordinationError("legacy isolated ledger unavailable") from exc

def _verified_statement(c, roots, folder, s, trust_path):
    """Read the original records and verify the resource scope before review."""
    try:
        _keys(s,"schema folder operation_id request_sha256 state_sha256 host_id resource_id terminal_evidence scope scientific_status historical_budget")
        _require(s["schema"]=="legacy-isolated/1" and s["scope"]=="CLEAR_THIS_LEGACY_FOLDER_ONLY"
                 and s["scientific_status"]=="UNVERIFIED" and s["historical_budget"]=="UNCHANGED","invalid legacy migration scope")
        folder=_path(folder)
        _require(folder.is_dir() and folder.parent.name=="isolated-jobs" and folder.parent.parent in roots
                 and s["folder"]==str(folder),"legacy folder not enrolled")
        req=json.loads(_read(folder/"request.json",s["request_sha256"]))
        state=json.loads(_read(folder/"state.json",s["state_sha256"]))
        op=s["operation_id"]
        _require(isinstance(op,str) and op.strip() and req.get("operation_id")==op
                 and not req.get("job_id") and not req.get("owner"),"not an identifiable unmigrated legacy request")
        _require(state.get("operation_id")==op and state.get("native_stop_verified") is True
                 and type(state.get("active_processes")) is int and state["active_processes"]==0
                 and state.get("status") in {"process_completed","process_failed","deadline_terminated","owned_stop_confirmed"},"legacy terminal receipt absent or unsupported schema")
        end=state.get("native_stopped_at_unix")
        _require(type(end) in (float,int) and math.isfinite(end) and 0<end<=time.time(),"legacy stop chronology invalid")
        for key in ("resource_id","host_id"):
            if key in req: _require(req[key]==s[key],"legacy request domain conflict")
        evidence=s["terminal_evidence"]
        _require(isinstance(evidence,list) and evidence,"retained independent terminal/identity evidence required")
        for ref in evidence:
            _keys(ref,"path sha256")
            _require(bool(_read(ref["path"],ref["sha256"])),"empty terminal evidence")
        trust=json.loads(_path(trust_path).read_bytes())
        _keys(trust,"host_id resource_id principals")
        _require(s["host_id"]==trust["host_id"]==socket.gethostname().casefold()
                 and s["resource_id"]==trust["resource_id"]==c.resource_id,"wrong resource or host")
        return trust, end
    except (OSError, KeyError, TypeError, OverflowError) as exc:
        raise CoordinationError("legacy statement evidence invalid") from exc


def prepare_review(c, roots, folder, statement, trust_path, role, principal, review=None):
    """Prepare the existing protocol's unsigned body for a separately enrolled signer."""
    trust, stopped_at = _verified_statement(c, roots, folder, statement, trust_path)
    _require(role in {"independent_reviewer", "resource_admin"}, "unsupported migration review role")
    entry = trust["principals"].get(principal)
    _require(isinstance(entry, dict) and entry.get("role") == role, "unregistered migration signer")
    signed_at = time.time()
    body = dict(protocol="paper2simu-reconciliation-v1", role=role, principal=principal,
                statement=statement, signed_at=signed_at)
    if role == "independent_reviewer":
        _require(review is None, "unexpected prior review")
    else:
        _require(isinstance(review, dict), "independent review required before admin preparation")
        reviewer_key = _signer(review, "independent_reviewer", trust, statement)
        _require(principal != review["principal"] and
                 base64.b64decode(entry["public_key"], validate=True) != reviewer_key and
                 stopped_at <= review["signed_at"] <= signed_at, "independent prior review required")
        body["review"] = review
    return body


def verify(c, roots, folder, packet, trust_path):
    try:
        _keys(packet,"statement review approval")
        s=packet["statement"]
        trust, end = _verified_statement(c, roots, folder, s, trust_path)
        review,approval=packet["review"],packet["approval"]
        key1=_signer(review,"independent_reviewer",trust,s)
        key2=_signer(approval,"resource_admin",trust,s,review)
        _require(key1!=key2 and review["principal"]!=approval["principal"]
                 and end<=review["signed_at"]<=approval["signed_at"],"independent migration approval required")
        return s
    except (OSError,KeyError,TypeError,InvalidSignature,OverflowError) as exc:
        raise CoordinationError("legacy migration evidence invalid") from exc

def verified_history(c,roots,trust):
    result={}
    with _open(c,trust,roots) as db:
        for folder,op,encoded,sha in db.execute("SELECT folder,operation_id,packet,sha256 FROM receipts"):
            _require(hashlib.sha256(encoded.encode()).hexdigest()==sha,"legacy ledger packet drift")
            statement=verify(c,roots,folder,json.loads(encoded),trust)
            _require(statement["operation_id"]==op,"legacy operation mapping drift")
            result[Path(folder)]=statement
    return result

def append(c,folder,packet,trust):
    with c.history_snapshot() as (roots,jobs):
        s=verify(c,roots,folder,packet,trust)
        _require(not any(j["operation_id"]==s["operation_id"] for j in jobs),"operation already registered in canonical ledger")
        # Import cannot modify or release the original canonical claims.
        encoded=canonical(packet).decode()
        sha=hashlib.sha256(encoded.encode()).hexdigest()
        with _open(c,trust,roots,True) as db:
            old=db.execute("SELECT operation_id,packet,sha256 FROM receipts WHERE folder=?",(s["folder"],)).fetchone()
            if old is not None:
                _require(old==(s["operation_id"],encoded,sha),"conflicting legacy migration")
                return {"existing":True,"operation_id":s["operation_id"],"receipt_sha256":sha}
            db.execute("INSERT INTO receipts VALUES (?,?,?,?)",(s["folder"],s["operation_id"],encoded,sha))
        return {"existing":False,"operation_id":s["operation_id"],"receipt_sha256":sha}

def main():
    parser=argparse.ArgumentParser(description=__doc__)
    sub=parser.add_subparsers(dest="action",required=True)
    sub.add_parser("init")
    add=sub.add_parser("append")
    add.add_argument("folder",type=Path)
    add.add_argument("packet",type=Path)
    prepare = sub.add_parser("prepare-review", help="emit an unsigned body for an enrolled S04 reviewer")
    prepare.add_argument("folder", type=Path)
    prepare.add_argument("statement", type=Path)
    prepare.add_argument("role", choices=("independent_reviewer", "resource_admin"))
    prepare.add_argument("principal")
    prepare.add_argument("--review", type=Path, help="signed first review for the administrator")
    args=parser.parse_args()
    try:
        path=Path(os.environ["PAPER2SIMU_COORDINATION_DB"])
        _require(path.is_absolute() and os.environ.get("COMSOL_TOOL_ROLE")=="operator","explicit local operator required")
        c=Coordinator(path,os.environ["PAPER2SIMU_RESOURCE_ID"])
        trust=os.environ["PAPER2SIMU_RECONCILIATION_TRUST"]
        if args.action=="init":
            initialize(c,trust)
            result={"initialized":str(sidecar(c))}
        elif args.action == "prepare-review":
            review = json.loads(args.review.read_bytes()) if args.review else None
            statement = json.loads(args.statement.read_bytes())
            result = prepare_review(c, c.roots(), args.folder, statement, trust, args.role, args.principal, review)
        else:
            result=append(c,args.folder,json.loads(args.packet.read_bytes()),trust)
        print(json.dumps(result))
    except (ValueError,OSError,KeyError,sqlite3.Error) as exc:
        parser.exit(1,f"Legacy isolated migration blocked: {exc}\n")

if __name__=="__main__":
    main()

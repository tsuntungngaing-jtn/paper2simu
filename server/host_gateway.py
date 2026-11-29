"""Durable local gateway for independently approved read-only thread workers.

SQLite is local to this single gateway host, NOT a cross-host lock. All
dispatches reserve capacity before external calls. UNKNOWN retains capacity.
A Codex thread is the gateway worker; a turn is the provider call. Neither is
asserted to be a Codex internal subagent identifier.
"""
import hashlib
import hmac
import json
import sqlite3
from contextlib import contextmanager
import time
from pathlib import Path
from .host_enrollment import EnrolledHost
from .readonly_dispatch import READ_ROLES
from .review_authority import content_digest,require_verified

TERMINAL={"completed","failed","interrupted"}

def canonical(value):
    return json.dumps(value,sort_keys=True,separators=(",",":"),ensure_ascii=False,allow_nan=False).encode()

class HostGateway:
    def __init__(self,db,*,enrollment,roster,authority,client,cwd,receipt_key):
        self.db=Path(db).resolve()
        self.enrollment=json.loads(canonical(enrollment))
        self.roster=json.loads(canonical(roster))
        self.authority=authority
        self.client=client
        self.cwd=Path(cwd).resolve(strict=True)
        if not isinstance(receipt_key,bytes) or len(receipt_key)<32:
            raise ValueError("operator-owned receipt authentication key required")
        self.key=receipt_key
        if self.db.is_relative_to(self.cwd):
            raise ValueError("gateway store must be outside worker workspace")
        if self.enrollment.get("provider_id")!="codex-app-server" or self.enrollment.get("native_writes") is not False or self.enrollment.get("provider_acl")!="READ_ONLY_ENFORCED":
            raise ValueError("read-only App Server enrollment required")
        # Approval must cover actual OS/account isolation and tool inventory;
        # sandbox flags alone are not proof of role or MCP permissions.
        require_verified(authority,"round12_gateway_isolation",self.enrollment)
        require_verified(authority,"round12_gateway_roster",{"enrollment_sha256":content_digest(self.enrollment),"roster":self.roster})
        with self._db() as c:
            c.execute("CREATE TABLE IF NOT EXISTS calls (k TEXT PRIMARY KEY, binding BLOB NOT NULL, state TEXT NOT NULL, thread TEXT, turn TEXT, receipt BLOB)")
            c.execute("CREATE TABLE IF NOT EXISTS metadata (id INTEGER PRIMARY KEY CHECK(id=1), enrollment TEXT NOT NULL)")
            c.execute("INSERT OR IGNORE INTO metadata VALUES(1,?)",(content_digest(self.enrollment),))
            if c.execute("SELECT enrollment FROM metadata WHERE id=1").fetchone()[0]!=content_digest(self.enrollment):
                raise ValueError("gateway enrollment changed; original reconciliation required")

    @contextmanager
    def _db(self):
        c=sqlite3.connect(self.db,timeout=10)
        try:
            c.execute("PRAGMA synchronous=FULL")
            with c:
                yield c
        finally:
            c.close()

    def as_host(self):
        return EnrolledHost(self.enrollment,self.invoke_readonly,self.lookup_original)

    def _admit(self,binding,*,lookup=False):
        if binding.get("host_id")!=self.enrollment["host_id"] or binding.get("host_enrollment_sha256")!=content_digest(self.enrollment):
            raise PermissionError("original enrollment mismatch")
        if binding.get("role") not in READ_ROLES or binding.get("role") not in self.enrollment["roles"] or binding.get("scope") not in {"read_only","independent_review"}:
            raise PermissionError("gateway role denied")
        if time.time()>=self.enrollment["expires_at"]:
            raise PermissionError("enrollment expired")
        key=content_digest({k:binding[k] for k in ("task_id","plan_sha256","dispatch_id","operation_id","host_id")})
        if binding.get("idempotency_key")!=key:
            raise ValueError("idempotency key mismatch")
        task=self.roster.get(key)
        if not isinstance(task,dict) or task.get("binding")!=binding or not isinstance(task.get("prompt"),str) or not task["prompt"].strip():
            raise PermissionError("not in approved immutable roster")
        require_verified(self.authority,"round12_gateway_lookup" if lookup else "round12_gateway_dispatch",task)
        return key,task

    def _row(self,k):
        with self._db() as c:
            return c.execute("SELECT binding,state,thread,turn,receipt FROM calls WHERE k=?",(k,)).fetchone()

    def _persist(self,k,field,value):
        if field not in {"thread","turn"}:
            raise ValueError("invalid field")
        with self._db() as c:
            cur=c.execute("UPDATE calls SET "+field+"=? WHERE k=? AND "+field+" IS NULL AND state='RESERVED'",(value,k))
            if cur.rowcount!=1:
                raise ValueError("original identity already bound")

    def invoke_readonly(self,binding):
        k,task=self._admit(binding)
        with self._db() as c:
            c.execute("BEGIN IMMEDIATE")
            old=c.execute("SELECT binding FROM calls WHERE k=?",(k,)).fetchone()
            if old:
                raise ValueError("original dispatch exists; lookup only")
            if c.execute("SELECT count(*) FROM calls WHERE state='RESERVED'").fetchone()[0]>=3:
                raise PermissionError("three outstanding specialists already reserved")
            c.execute("INSERT INTO calls(k,binding,state) VALUES(?,?,'RESERVED')",(k,canonical(binding)))
        # Persist each provider ID immediately. Lost thread/start or turn/start
        # response before persistence is deliberately UNKNOWN, never replayed.
        thread=self.client.start_thread(self.cwd)
        self._persist(k,"thread",thread)
        turn=self.client.start_turn(thread,task["prompt"])
        self._persist(k,"turn",turn)
        if callable(getattr(self.client,"wait_terminal",None)):
            self.client.wait_terminal(thread,turn)
        return self.lookup_original(binding)

    def lookup_original(self,binding):
        k,task=self._admit(binding,lookup=True)
        row=self._row(k)
        if not row or row[0]!=canonical(binding) or not row[2] or not row[3]:
            raise ValueError("original provider identity unresolved")
        if row[4] is not None:
            return row[4]
        observed=self.client.read_turn(row[2],row[3])
        if observed.get("thread_id")!=row[2] or observed.get("turn_id")!=row[3] or observed.get("status") not in TERMINAL:
            raise ValueError("original turn not terminal")
        if observed.get("input_sha256")!=hashlib.sha256(task["prompt"].encode()).hexdigest():
            raise ValueError("provider input readback mismatch")
        actual=dict(provider_id=self.enrollment["provider_id"],provider_instance=self.enrollment["provider_instance"],
                    worker_id=row[2],thread_id=row[2],call_id=row[3])
        payload=dict(receipt_id="app-"+k,host_binding=binding,actual_identity=actual,call_id=row[3],
                     enrollment_sha256=content_digest(self.enrollment),identity_kind="app_server_thread_worker",
                     provider_observation=observed,prompt_sha256=hashlib.sha256(task["prompt"].encode()).hexdigest())
        payload["gateway_mac"]=hmac.new(self.key,canonical(payload),hashlib.sha256).hexdigest()
        data=canonical(payload)
        with self._db() as c:
            c.execute("BEGIN IMMEDIATE")
            existing=c.execute("SELECT receipt FROM calls WHERE k=?",(k,)).fetchone()[0]
            if existing is not None:
                return existing
            c.execute("UPDATE calls SET receipt=?,state='TERMINAL' WHERE k=? AND state='RESERVED'",(data,k))
        return data

    def prompt_contains(self,binding,text):
        k,task=self._admit(binding,lookup=True)
        row=self._row(k)
        return bool(row and row[4] and text and text in task["prompt"]
                    and self.verify_receipt(json.loads(row[4])))

    def verify_receipt(self,receipt):
        """Authentication by gateway key plus exact durable receipt bytes.
        Independent scientific/deployment approvals use a separate authority.
        """
        try:
            payload=dict(receipt)
            mac=payload.pop("gateway_mac")
            expected=hmac.new(self.key,canonical(payload),hashlib.sha256).hexdigest()
            key=receipt["host_binding"]["idempotency_key"]
            row=self._row(key)
            return (hmac.compare_digest(mac,expected) and row is not None and
                    row[4]==canonical(receipt) and row[1]=="TERMINAL")
        except (KeyError,TypeError,ValueError):
            return False

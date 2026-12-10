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
from .review_authority import content_digest,require_verified,ReviewAuthority

TERMINAL={"completed","failed","interrupted"}

def canonical(value):
    return json.dumps(value,sort_keys=True,separators=(",",":"),ensure_ascii=False,allow_nan=False).encode()

class HostGateway:
    def __init__(self,db,*,enrollment,roster,authority,client,cwd,receipt_key,isolation_admission=None,append_project_sha256=None):
        self.db=Path(db).resolve()
        self.enrollment=json.loads(canonical(enrollment))
        self.roster=json.loads(canonical(roster))
        self.authority=authority
        self.client=client
        self.cwd=Path(cwd).resolve(strict=True)
        if not isinstance(receipt_key,bytes) or len(receipt_key)<32:
            raise ValueError("operator-owned receipt authentication key required")
        self.key=receipt_key
        self.isolation_admission=json.loads(canonical(isolation_admission)) if isolation_admission is not None else None
        require_verified(authority,"round13_gateway_isolation_admission",{"enrollment_sha256":content_digest(self.enrollment),"admission":self.isolation_admission})
        if self.db.is_relative_to(self.cwd):
            raise ValueError("gateway store must be outside worker workspace")
        if self.enrollment.get("provider_id")!="codex-app-server" or self.enrollment.get("native_writes") is not False or self.enrollment.get("provider_acl")!="READ_ONLY_ENFORCED":
            raise ValueError("read-only App Server enrollment required")
        # Approval must cover actual OS/account isolation and tool inventory;
        # sandbox flags alone are not proof of role or MCP permissions.
        require_verified(authority,"round12_gateway_isolation",self.enrollment)
        require_verified(authority,"round12_gateway_roster",{"enrollment_sha256":content_digest(self.enrollment),"roster":self.roster})
        if append_project_sha256 is not None:
            from .native_first import digest
            if (not digest(append_project_sha256) or len(self.enrollment.get("roles",[]))!=1
                    or self.enrollment["roles"][0] not in {"A05","A07"}):
                raise ValueError("strict original project and independent role required for roster append")
        with self._db() as c:
            c.execute("BEGIN IMMEDIATE")
            c.execute("CREATE TABLE IF NOT EXISTS calls (k TEXT PRIMARY KEY, binding BLOB NOT NULL, state TEXT NOT NULL, thread TEXT, turn TEXT, receipt BLOB)")
            c.execute("CREATE TABLE IF NOT EXISTS start_intents (k TEXT PRIMARY KEY, intent BLOB NOT NULL, accepted BLOB, recovery BLOB)")
            c.execute("CREATE TABLE IF NOT EXISTS metadata (id INTEGER PRIMARY KEY CHECK(id=1), enrollment TEXT NOT NULL)")
            c.execute("INSERT OR IGNORE INTO metadata VALUES(1,?)",(content_digest(self.enrollment),))
            if c.execute("SELECT enrollment FROM metadata WHERE id=1").fetchone()[0]!=content_digest(self.enrollment):
                raise ValueError("gateway enrollment changed; original reconciliation required")
            c.execute("CREATE TABLE IF NOT EXISTS roster_entries (k TEXT PRIMARY KEY, task BLOB NOT NULL)")
            retained={k:json.loads(v) for k,v in c.execute("SELECT k,task FROM roster_entries")}
            if retained and retained!=self.roster:
                if append_project_sha256 is None:
                    raise ValueError("durable roster changed; use approved additive extension")
                if any(self.roster.get(k)!=v for k,v in retained.items()):
                    raise ValueError("original durable roster changed or removed")
                delta={k:v for k,v in self.roster.items() if k not in retained}
                self._validate_addition(delta,authority)
                if (any(t["binding"].get("plan_sha256")!=authority.plan_sha256
                        for t in retained.values())
                        or any(t["binding"]["scope"]!="independent_review" for t in delta.values())):
                    raise ValueError("strict additive review roster must retain original plan and role")
                require_verified(authority,"ua_gateway_roster_resume_append",{
                    "project_sha256":append_project_sha256,
                    "enrollment_sha256":content_digest(self.enrollment),
                    "previous_roster_sha256":content_digest(retained),
                    "addition_sha256":content_digest(delta),
                    "current_roster_sha256":content_digest(self.roster),
                    "plan_sha256":authority.plan_sha256,"index_sha256":authority.index_sha256,
                    "previous":retained,"addition":delta})
                # Verify and commit within the original gateway transaction;
                # no new call or receipt is created by extending the roster.
                c.executemany("INSERT INTO roster_entries VALUES(?,?)",
                              [(k,canonical(t)) for k,t in delta.items()])
            if not retained and self.roster:
                if c.execute("SELECT count(*) FROM calls").fetchone()[0]:
                    require_verified(authority,"round13_legacy_roster_migration",{"enrollment_sha256":content_digest(self.enrollment),"roster":self.roster})
                c.executemany("INSERT INTO roster_entries VALUES(?,?)",[(k,canonical(t)) for k,t in self.roster.items()])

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

    def _validate_addition(self,addition,new_authority):
        if not isinstance(addition,dict) or not addition or not isinstance(new_authority,ReviewAuthority):
            raise ValueError("additive roster and independent authority required")
        for k,task in addition.items():
            if not isinstance(task,dict):
                raise ValueError("unapproved new roster binding")
            b=task.get("binding",{})
            if (b.get("idempotency_key")!=k or b.get("host_id")!=self.enrollment["host_id"]
                    or b.get("host_enrollment_sha256")!=content_digest(self.enrollment)
                    or b.get("role") not in READ_ROLES or b.get("role") not in self.enrollment["roles"]
                    or b.get("scope") not in {"read_only","independent_review"}
                    or not isinstance(task.get("prompt"),str) or not task["prompt"].strip()
                    or b.get("plan_sha256")!=new_authority.plan_sha256):
                raise ValueError("unapproved new roster binding")
            expected=content_digest({name:b[name] for name in ("task_id","plan_sha256","dispatch_id","operation_id","host_id")})
            if k!=expected:
                raise ValueError("new roster idempotency mismatch")
    def extend_roster(self,delta,*,new_authority):
        """Independently approved additive tasks; never change old inputs."""
        if not isinstance(delta,dict) or set(delta)&set(self.roster):
            raise ValueError("additive roster and independent authority required")
        addition=json.loads(canonical(delta))
        self._validate_addition(addition,new_authority)
        merged=dict(self.roster,**addition)
        transition={"enrollment_sha256":content_digest(self.enrollment),"old_roster_sha256":content_digest(self.roster),
                    "delta_sha256":content_digest(addition),"new_roster_sha256":content_digest(merged),
                    "new_plan_sha256":new_authority.plan_sha256,"new_index_sha256":new_authority.index_sha256}
        require_verified(self.authority,"round13_roster_extension",transition)
        require_verified(new_authority,"round12_gateway_roster",{"enrollment_sha256":content_digest(self.enrollment),"roster":merged})
        with self._db() as c:
            c.execute("BEGIN IMMEDIATE")
            retained={k:json.loads(v) for k,v in c.execute("SELECT k,task FROM roster_entries")}
            if retained!=self.roster:
                raise ValueError("durable roster changed concurrently")
            c.executemany("INSERT INTO roster_entries VALUES(?,?)",[(k,canonical(t)) for k,t in addition.items()])
        self.roster=merged
        self.authority=new_authority
        return {"status":"APPROVED_ADDITIVE_ROSTER","native_execution_authorized":False}

    def _admit(self,binding,*,lookup=False):
        if binding.get("host_id")!=self.enrollment["host_id"] or binding.get("host_enrollment_sha256")!=content_digest(self.enrollment):
            raise PermissionError("original enrollment mismatch")
        if binding.get("role") not in READ_ROLES or binding.get("role") not in self.enrollment["roles"] or binding.get("scope") not in {"read_only","independent_review"}:
            raise PermissionError("gateway role denied")
        require_verified(self.authority,"round13_active_isolation",{"enrollment_sha256":content_digest(self.enrollment),"admission":self.isolation_admission,"lookup":lookup})
        if time.time()>=self.enrollment["expires_at"]:
            raise PermissionError("enrollment expired")
        key=content_digest({k:binding[k] for k in ("task_id","plan_sha256","dispatch_id","operation_id","host_id")})
        if binding.get("idempotency_key")!=key:
            raise ValueError("idempotency key mismatch")
        task=self.roster.get(key)
        if not isinstance(task,dict) or task.get("binding")!=binding or not isinstance(task.get("prompt"),str) or not task["prompt"].strip():
            raise PermissionError("not in approved immutable roster")
        with self._db() as c:
            retained=c.execute("SELECT task FROM roster_entries WHERE k=?",(key,)).fetchone()
        if retained is None or retained[0]!=canonical(task):
            raise PermissionError("durable approved roster mismatch")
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

    def invoke_readonly(self,binding,*,wait=False):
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
        # Installed role transports bind the same durable roster identity
        # before starting the provider thread. Legacy enrolled App Server
        # clients retain their original supported lifecycle.
        start_approved=getattr(type(self.client),"start_approved_thread",None)
        thread=(start_approved(self.client,binding,task["prompt"],self.cwd)
                if callable(start_approved) else self.client.start_thread(self.cwd))
        self._persist(k,"thread",thread)
        # Persist intent before sending turn/start. Recovery cannot create this
        # marker retrospectively. A crash before the RPC is intentionally UNKNOWN.
        intent={"binding":binding,"thread_id":thread,"input_sha256":hashlib.sha256(task["prompt"].encode()).hexdigest(),
                "provider_instance":self.enrollment["provider_instance"],"attempted_at":time.time()}
        with self._db() as c:
            c.execute("INSERT INTO start_intents(k,intent) VALUES(?,?)",(k,canonical(intent)))
        turn=self.client.start_turn(thread,task["prompt"])
        observe=getattr(self.client,"start_observation",None)
        accepted=observe(thread,turn) if callable(observe) else None
        with self._db() as c:
            c.execute("BEGIN IMMEDIATE")
            cur=c.execute("UPDATE calls SET turn=? WHERE k=? AND thread=? AND turn IS NULL AND state='RESERVED'",(turn,k,thread))
            if cur.rowcount!=1:
                raise ValueError("original turn concurrently bound; reconcile")
            c.execute("UPDATE start_intents SET accepted=? WHERE k=?",(canonical(accepted),k))
        # No wait under the transport lock. Other independent threads may be
        # admitted while this one is running; poll the original only.
        return self.lookup_original(binding,wait=wait)

    def dispatch_or_lookup(self,binding):
        """Use the immutable roster and original durable call identity.

        No retry on an unresolved provider response. A later invocation
        reads the original thread/turn, never submits another turn.
        """
        key,_=self._admit(binding,lookup=True)
        if self._row(key) is not None:
            return self.lookup_original(binding,wait=True)
        return self.invoke_readonly(binding,wait=True)

    def approved_prompt(self,binding):
        """Read original immutable roster input without starting a turn."""
        _key,task=self._admit(binding,lookup=True)
        return task["prompt"]

    def verify_original_thread_binding(self,approval):
        """Independent bootstrap verifier: re-observe the exact persisted intent.

        The independent service's pinned provider readback is the source,
        not the requesting gateway payload. Never accept an empty/ambiguous
        thread, changed prompt, fabricated intent or another enrollment.
        Does not bind the turn or authorize a native write.
        """
        try:
            if not isinstance(approval,dict) or set(approval)!={
                    "original_start_intent","provider_readback","enrollment_sha256"}:
                return False
            intent=approval["original_start_intent"]; observed=approval["provider_readback"]
            if (set(intent)!={"binding","thread_id","input_sha256","provider_instance","attempted_at"}
                    or approval["enrollment_sha256"]!=content_digest(self.enrollment)):
                return False
            binding=intent["binding"];key=binding["idempotency_key"]
            task=self.roster.get(key);row=self._row(key)
            if (task is None or task["binding"]!=binding or row is None
                    or row[0]!=canonical(binding) or row[1]!="RESERVED"
                    or not row[2] or row[2]!=intent["thread_id"] or row[3] is not None
                    or intent["provider_instance"]!=self.enrollment["provider_instance"]
                    or intent["input_sha256"]!=hashlib.sha256(task["prompt"].encode()).hexdigest()
                    or type(intent["attempted_at"]) not in (int,float)
                    or not 0<intent["attempted_at"]<=time.time()):
                return False
            with self._db() as c:
                saved=c.execute("SELECT intent,accepted,recovery FROM start_intents WHERE k=?",(key,)).fetchone()
            if saved is None or saved[0]!=canonical(intent) or saved[1] is not None or saved[2] is not None:
                return False
            discover=getattr(self.client,"discover_original_turn",None)
            if not callable(discover):
                return False
            actual=discover(row[2])
            return (actual==observed and actual["thread_id"]==row[2]
                    and isinstance(actual["turn_id"],str) and bool(actual["turn_id"])
                    and actual["status"] in TERMINAL|{"inProgress"}
                    and actual["input_sha256"]==intent["input_sha256"]
                    and self._row(key)==row)
        except (OSError,ValueError,TypeError,KeyError,AttributeError,RuntimeError):
            return False

    def recover_thread_only(self,binding):
        """Only a separately verified unique readback can bind an unknown turn."""
        k,task=self._admit(binding,lookup=True)
        row=self._row(k)
        if not row or row[0]!=canonical(binding) or row[1]!="RESERVED" or not row[2] or row[3]:
            raise ValueError("thread-only unresolved dispatch required")
        with self._db() as c:
            saved=c.execute("SELECT intent FROM start_intents WHERE k=?",(k,)).fetchone()
        if saved is None:
            raise ValueError("no original turn-start intent")
        intent=json.loads(saved[0])
        if (intent["binding"]!=binding or intent["thread_id"]!=row[2]
                or intent["provider_instance"]!=self.enrollment["provider_instance"]
                or intent["input_sha256"]!=hashlib.sha256(task["prompt"].encode()).hexdigest()):
            raise ValueError("original start intent mismatch")
        discover=getattr(self.client,"discover_original_turn",None)
        if not callable(discover):
            raise ValueError("original provider history unavailable")
        observed=discover(row[2])
        turn=observed.get("turn_id")
        if (not isinstance(turn,str) or not turn or observed.get("thread_id")!=row[2]
                or observed.get("input_sha256")!=intent["input_sha256"]
                or observed.get("status") not in TERMINAL|{"inProgress"}):
            raise ValueError("unique original provider turn not established")
        approval={"original_start_intent":intent,"provider_readback":observed,
                  "enrollment_sha256":content_digest(self.enrollment)}
        # The independent verifier must validate actual provider identity,
        # complete history, start time/evidence, and authorize this exact bind.
        require_verified(self.authority,"round13_thread_only_binding",approval)
        with self._db() as c:
            c.execute("BEGIN IMMEDIATE")
            cur=c.execute("UPDATE calls SET turn=? WHERE k=? AND thread=? AND turn IS NULL AND state='RESERVED'",(turn,k,row[2]))
            if cur.rowcount!=1:
                raise ValueError("original turn concurrently bound; reconcile")
            c.execute("UPDATE start_intents SET recovery=? WHERE k=?",(canonical(approval),k))
        return {"status":"ORIGINAL_TURN_BOUND","thread_id":row[2],"turn_id":turn,"native_execution_authorized":False}


    def lookup_original(self,binding,*,wait=False):
        k,task=self._admit(binding,lookup=True)
        row=self._row(k)
        if not row or row[0]!=canonical(binding) or not row[2]:
            raise ValueError("original provider identity unresolved")
        if not row[3]:
            self.recover_thread_only(binding)
            row=self._row(k)
        if row[4] is not None:
            return row[4]
        observed=self.client.read_turn(row[2],row[3])
        if (wait and observed.get("thread_id")==row[2] and observed.get("turn_id")==row[3]
                and observed.get("status")=="inProgress"):
            waiter=getattr(self.client,"wait_terminal",None)
            if not callable(waiter):
                raise ValueError("original provider wait unavailable")
            waiter(row[2],row[3])
            observed=self.client.read_turn(row[2],row[3])
        if observed.get("thread_id")!=row[2] or observed.get("turn_id")!=row[3] or observed.get("status") not in TERMINAL:
            raise ValueError("original turn not terminal")
        if observed.get("input_sha256")!=hashlib.sha256(task["prompt"].encode()).hexdigest():
            raise ValueError("provider input readback mismatch")
        actual=dict(provider_id=self.enrollment["provider_id"],provider_instance=self.enrollment["provider_instance"],
                    worker_id=row[2],thread_id=row[2],call_id=row[3])
        with self._db() as c:
            start=c.execute("SELECT intent,accepted,recovery FROM start_intents WHERE k=?",(k,)).fetchone()
        if start is None:
            raise ValueError("original start intent unavailable")
        lifecycle={"start_intent":json.loads(start[0]),"accepted":json.loads(start[1]) if start[1] else None,
                   "recovered":json.loads(start[2]) if start[2] else None}
        payload=dict(lifecycle=lifecycle,receipt_id="app-"+k,host_binding=binding,actual_identity=actual,call_id=row[3],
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

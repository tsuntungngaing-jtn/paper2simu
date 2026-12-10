"""Durable native-solve clock sidecar for one resource and physical case.

Canonical Coordinator still owns native claims. This sidecar never releases
a claim or infers terminal evidence. Trusted native observers supply actual
phase timestamps; preparation and saving are outside solve intervals.
"""
from contextlib import closing, contextmanager
import json
import os
from pathlib import Path
import sqlite3
import tempfile
import time
from .native_solve_accounting import NS, project
from .native_first import digest
from .review_authority import ReviewAuthority, require_verified, content_digest

SCHEMA={
 "contract":"CREATE TABLE contract (payload TEXT NOT NULL, sha256 TEXT NOT NULL)",
 "events":"CREATE TABLE events (seq INTEGER PRIMARY KEY, operation_id TEXT NOT NULL, phase TEXT NOT NULL, payload TEXT NOT NULL, sha256 TEXT NOT NULL, UNIQUE(operation_id,phase))",
}
for table in ("contract","events"):
    for action in ("update","delete"):
        name=f"{table}_no_{action}"
        SCHEMA[name]=f"CREATE TRIGGER {name} BEFORE {action} ON {table} BEGIN SELECT RAISE(ABORT, 'append-only'); END"

def encoded(value):
    return json.dumps(value,sort_keys=True,separators=(",",":"),allow_nan=False)

def observed_duration(observation):
    """Only same-call samples from the original Worker share a monotonic epoch."""
    first = observation.get("call_start_mono_ns")
    last = observation.get("call_end_mono_ns")
    if type(first) is not int or type(last) is not int or not 0 <= first <= last:
        raise ValueError("original Worker monotonic call interval required")
    return last - first


def interval_start(start, end):
    """Returned Workers measure entry after the pre-call acknowledgement."""
    if end is not None and "elapsed_mono_ns" in end and (
            "call_start_ns" not in end or type(end["elapsed_mono_ns"]) is not int or end["elapsed_mono_ns"] < 0):
        raise ValueError("invalid measured Worker duration")
    if end is None or "call_start_ns" not in end:
        return start["at_ns"]
    actual = end["call_start_ns"]
    if type(actual) is not int or not start["at_ns"] <= actual <= end["at_ns"]:
        raise ValueError("native call interval outside observed boundaries")
    return actual


class PersistentNativeClock:
    def __init__(self,path,authority,now_ns=time.time_ns,*,read_only=False):
        self.path=Path(path)
        if not self.path.is_absolute() or self.path.resolve()!=self.path:
            raise ValueError("absolute private native clock path required")
        if not isinstance(authority,ReviewAuthority):
            raise PermissionError("independent clock authority required")
        self.authority=authority
        self.now_ns=now_ns
        self.read_only=read_only

    @contextmanager
    def db(self):
        if not self.path.is_file() or self.path.stat().st_nlink!=1:
            raise ValueError("original native clock unavailable")
        mode="ro" if self.read_only else "rw"
        with closing(sqlite3.connect(self.path.as_uri()+"?mode="+mode,uri=True,timeout=5)) as db,db:
            if self.read_only:
                db.execute("PRAGMA query_only=ON")
            else:
                db.execute("PRAGMA synchronous=FULL")
            db.execute("BEGIN" if self.read_only else "BEGIN IMMEDIATE")
            if (dict(db.execute("SELECT name,sql FROM sqlite_master WHERE name NOT LIKE 'sqlite_%'"))!=SCHEMA
                    or db.execute("PRAGMA user_version").fetchone()!=(1,)
                    or db.execute("PRAGMA integrity_check").fetchall()!=[("ok",)]):
                raise ValueError("native clock schema/integrity invalid")
            yield db

    def initialize(self,contract):
        """Explicit one-time administrative creation, never on automatic recovery."""
        if self.read_only:
            raise PermissionError("read-only native clock cannot initialize")
        keys={"resource_id","case_id","budget_seconds","contract_sha256","coordinator_identity","history"}
        if not isinstance(contract,dict) or set(contract)!=keys:
            raise ValueError("exact immutable case/coordination/history contract required")
        if not all(isinstance(contract[k],str) and contract[k].strip() for k in ("resource_id","case_id","coordinator_identity")) or not digest(contract["contract_sha256"]):
            raise ValueError("original case/coordination binding required")
        h=project(case_id=contract["case_id"],budget_seconds=contract["budget_seconds"],
                  intervals=contract["history"],inventory_complete=True)
        if h["remaining_settled_ns"] is None:
            raise ValueError("unresolved historical solve interval")
        require_verified(self.authority,"native_clock_initialize",contract)
        if os.path.lexists(self.path):
            raise FileExistsError(str(self.path))
        # Build and commit in the original private directory. A process loss
        # during SQLite setup must not expose an empty/corrupt final clock.
        fd,name=tempfile.mkstemp(prefix=".native-clock-",suffix=".tmp",dir=self.path.parent)
        os.close(fd)
        staged=Path(name)
        try:
            with closing(sqlite3.connect(staged)) as db,db:
                db.execute("PRAGMA synchronous=FULL")
                db.execute("BEGIN IMMEDIATE")
                for sql in SCHEMA.values(): db.execute(sql)
                db.execute("INSERT INTO contract VALUES (?,?)",(encoded(contract),content_digest(contract)))
                db.execute("PRAGMA user_version=1")
            with staged.open("rb+") as f:
                os.fsync(f.fileno())
            # Windows rename is an atomic, no-replace publication. POSIX
            # rename replaces existing files, so retain exclusive publication
            # via link. An interrupted link/unlink remains fail-closed under
            # the existing single-link check; never overwrite the original.
            if os.name=="nt":
                os.rename(staged,self.path)
            else:
                os.link(staged,self.path)
                staged.unlink()
        finally:
            if staged.exists():
                staged.unlink()

    def _load(self,db):
        rows=db.execute("SELECT payload,sha256 FROM contract").fetchall()
        if len(rows)!=1: raise ValueError("original native clock contract missing")
        raw,sha=rows[0]; contract=json.loads(raw)
        if content_digest(contract)!=sha: raise ValueError("native clock contract changed")
        require_verified(self.authority,"native_clock_initialize",contract)
        attempts={}
        for seq,op,phase,raw,sha in db.execute("SELECT seq,operation_id,phase,payload,sha256 FROM events ORDER BY seq"):
            payload=json.loads(raw)
            if content_digest(payload)!=sha or payload.get("operation_id")!=op:
                raise ValueError("native clock event identity changed")
            require_verified(self.authority,"native_clock_event",{"contract_sha256":contract["contract_sha256"],"phase":phase,"event":payload})
            prior=attempts.setdefault(op,{})
            allowed=({"reserve"} if not prior else {"start","never_started"} if set(prior)=={"reserve"}
                     else {"end"} if set(prior)=={"reserve","start"}
                     else {"terminal"} if set(prior)=={"reserve","start","end"} else set())
            if phase not in allowed: raise ValueError("invalid persisted native phase")
            if phase == "end":
                interval_start(prior["start"], payload)
            prior[phase]=payload
        return contract,attempts

    def _view(self,contract,attempts):
        intervals=list(contract["history"])
        pending=[]
        for op,phases in attempts.items():
            reserve=phases["reserve"]
            if "terminal" not in phases and "never_started" not in phases:
                pending.append(op)
            if "start" in phases:
                start=phases["start"]; end=phases.get("end")
                intervals.append(dict(case_id=contract["case_id"],operation_id=op,
                    native_run_id=reserve["native_run_id"],interval_id="1",start_ns=interval_start(start,end),
                    end_ns=end["at_ns"] if end else None,start_evidence_sha256=(
                        end["evidence_sha256"] if end and "call_start_ns" in end else start["evidence_sha256"]),
                    end_evidence_sha256=end["evidence_sha256"] if end else None))
                if end and "elapsed_mono_ns" in end:
                    intervals[-1]["elapsed_mono_ns"] = end["elapsed_mono_ns"]
        p=project(case_id=contract["case_id"],budget_seconds=contract["budget_seconds"],
                  intervals=intervals,inventory_complete=True)
        # A known reserve without a start is an unresolved submission, not idle.
        return dict(p,pending_operations=pending,resource_id=contract["resource_id"],
                    can_reserve=not pending and p["state"]=="SETTLED_CANDIDATE")

    def pristine_contract(self):
        with self.db() as db:
            contract, attempts=self._load(db)
            if contract['history'] or attempts:
                raise ValueError('original native clock is not pristine')
            return contract

    def status(self):
        with self.db() as db:
            c,a=self._load(db)
            return self._view(c,a)

    def append(self,phase,event):
        with self.db() as db:
            contract,attempts=self._load(db)
            return self._append(db,contract,attempts,phase,event)

    def settle_terminal(self,end_event,terminal_event):
        """Settle independently observed end and terminal in one transaction.
        A rejected terminal event does not persist a partial new end.
        """
        if (not isinstance(end_event,dict) or not isinstance(terminal_event,dict)
                or end_event.get("operation_id")!=terminal_event.get("operation_id")
                or end_event.get("native_run_id")!=terminal_event.get("native_run_id")):
            raise ValueError("matching observed end and terminal events required")
        with self.db() as db:
            contract,attempts=self._load(db)
            self._append(db,contract,attempts,"end",end_event)
            return self._append(db,contract,attempts,"terminal",terminal_event)

    def _append(self,db,c,a,phase,event):
        if phase not in {"reserve","start","end","terminal","never_started"} or not isinstance(event,dict):
            raise ValueError("unsupported native phase")
        op=event.get("operation_id")
        common={"operation_id","native_run_id","at_ns","evidence_sha256"}
        required=common|({"provider","claim_id","owner","resource_id","case_id","grant_sha256"} if phase=="reserve" else set())
        fields = set(event)
        if phase == "end":
            fields.difference_update(("call_start_ns","elapsed_mono_ns"))
        if (fields!=required or not all(isinstance(event[k],str) and event[k].strip() for k in required-{"at_ns"})
                or not digest(event["evidence_sha256"]) or type(event["at_ns"]) is not int
                or not 0<=event["at_ns"]<=self.now_ns()):
            raise ValueError("exact authenticated native event required")
        old=a.get(op,{})
        if phase in old:
            if old[phase]!=event: raise ValueError("conflicting original native event")
            return self._view(c,a)
        if phase=="reserve":
            if old or not self._view(c,a)["can_reserve"]:
                raise ValueError("native clock exhausted or original operation unresolved")
            if (event["resource_id"]!=c["resource_id"] or event["case_id"]!=c["case_id"]
                    or not digest(event["grant_sha256"])):
                raise ValueError("native reserve contract mismatch")
            if any(row["operation_id"]==op or row["native_run_id"]==event["native_run_id"] for row in c["history"]):
                raise ValueError("historical native operation already exists")
            if any(p["reserve"]["native_run_id"]==event["native_run_id"] for p in a.values()):
                raise ValueError("native run already bound")
        else:
            allowed=({"start","never_started"} if set(old)=={"reserve"} else
                     {"end"} if set(old)=={"reserve","start"} else
                     {"terminal"} if set(old)=={"reserve","start","end"} else set())
            if phase not in allowed or event["native_run_id"]!=old["reserve"]["native_run_id"]:
                raise ValueError("original phase/run identity mismatch")
            if event["at_ns"]<max(e["at_ns"] for e in old.values()):
                raise ValueError("native phase clock regressed")
            if phase == "end":
                interval_start(old["start"], event)
        require_verified(self.authority,"native_clock_event",{"contract_sha256":c["contract_sha256"],"phase":phase,"event":event})
        db.execute("INSERT INTO events(operation_id,phase,payload,sha256) VALUES (?,?,?,?)",
                   (op,phase,encoded(event),content_digest(event)))
        a.setdefault(op,{})[phase]=event
        return self._view(c,a)

    def attempt(self,operation_id):
        with self.db() as db:
            c,a=self._load(db)
            return c,a.get(operation_id)

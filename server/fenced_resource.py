"""Single authoritative coordinator + resource-side fencing for synthetic fixtures.

Multiple clients can reach this one service; its database is private local
storage, NEVER a shared SQLite file. The protected operation and fence check
are one SQL transaction. No native solver writer is exposed by this module.
A distributed deployment needs authenticated transport and resource integration.
"""
import math
import sqlite3
from contextlib import contextmanager
import time
import json
from pathlib import Path
from .review_authority import require_verified,content_digest

KEYS=("task_id","case_id","resource_domain","operation_id","job_id","case_started_at_unix","deadline_at_unix","input_sha256")

class FencedResource:
    def __init__(self,db,*,authority,resource_domain):
        if not isinstance(resource_domain,str) or not resource_domain.startswith("fixture:"):
            raise ValueError("only synthetic resource domain supported")
        self.db=Path(db).resolve()
        self.authority=authority
        self.domain=resource_domain
        with self._db() as c:
            c.execute("CREATE TABLE IF NOT EXISTS fences (domain TEXT PRIMARY KEY, binding TEXT NOT NULL, owner TEXT NOT NULL, epoch INTEGER NOT NULL, expires REAL NOT NULL)")
            c.execute("CREATE TABLE IF NOT EXISTS writes (domain TEXT, request_id TEXT, request TEXT, value TEXT, PRIMARY KEY(domain,request_id))")

    @contextmanager
    def _db(self):
        c=sqlite3.connect(self.db,timeout=10)
        try:
            c.execute("PRAGMA synchronous=FULL")
            with c:
                yield c
        finally:
            c.close()

    def _binding(self,binding):
        b={k:binding[k] for k in KEYS}
        if b["resource_domain"]!=self.domain or any(not isinstance(b[k],str) or not b[k].strip() for k in KEYS if k not in {"case_started_at_unix","deadline_at_unix"}):
            raise ValueError("invalid resource binding")
        start,end=b["case_started_at_unix"],b["deadline_at_unix"]
        if (type(start) not in (int,float) or type(end) not in (int,float) or not math.isfinite(start)
                or not math.isfinite(end) or not 0<end-start<=14400):
            raise ValueError("original 4h clock required")
        return b

    def _lease(self,b,owner,expires):
        now=time.time()
        if not isinstance(owner,str) or not owner.strip() or type(expires) not in (int,float) or not math.isfinite(expires) or not b["case_started_at_unix"]<=now<expires<=b["deadline_at_unix"]:
            raise ValueError("lease outside original clock")
        return now

    def create(self,binding,owner,expires):
        b=self._binding(binding)
        require_verified(self.authority,"round12_fixture_initial_owner",dict(binding=b,owner=owner,expires_at=expires))
        with self._db() as c:
            c.execute("BEGIN IMMEDIATE")
            self._lease(b,owner,expires)
            c.execute("INSERT INTO fences VALUES(?,?,?,?,?)",(self.domain,content_digest(b),owner,1,expires))
        return dict(binding=b,owner=owner,epoch=1,expires_at=expires)

    def transfer(self,binding,*,previous_owner,previous_epoch,target_owner,expires,terminal_receipt):
        b=self._binding(binding)
        if previous_owner==target_owner or type(previous_epoch) is not int or previous_epoch<1:
            raise ValueError("invalid transfer identities")
        expected=dict(binding=b,owner=previous_owner,epoch=previous_epoch)
        if (terminal_receipt.get("binding")!=expected or terminal_receipt.get("terminal_verified") is not True
                or terminal_receipt.get("resource_released") is not True):
            raise ValueError("original terminal and release evidence required")
        require_verified(self.authority,"round12_fixture_terminal_receipt",terminal_receipt)
        require_verified(self.authority,"round12_fixture_transfer",dict(binding=b,previous_owner=previous_owner,
                         previous_epoch=previous_epoch,target_owner=target_owner,expires_at=expires,
                         terminal_sha256=content_digest(terminal_receipt)))
        with self._db() as c:
            c.execute("BEGIN IMMEDIATE")
            self._lease(b,target_owner,expires)
            old=c.execute("SELECT binding,owner,epoch FROM fences WHERE domain=?",(self.domain,)).fetchone()
            if old!=(content_digest(b),previous_owner,previous_epoch):
                raise PermissionError("stale owner or changed original binding")
            epoch=previous_epoch+1
            c.execute("UPDATE fences SET owner=?,epoch=?,expires=? WHERE domain=?",(target_owner,epoch,expires,self.domain))
        return dict(binding=b,owner=target_owner,epoch=epoch,expires_at=expires)

    def write_fixture(self,token,*,actor,request_id,value):
        """Only a harmless synthetic value is written, no callback or native command."""
        b=self._binding(token["binding"])
        if actor!=token.get("owner") or type(token.get("epoch")) is not int or not isinstance(request_id,str) or not request_id:
            raise PermissionError("token actor mismatch")
        request=dict(token=token,actor=actor,request_id=request_id,value=value)
        require_verified(self.authority,"round12_fixture_resource_write",request)
        encoded=json.dumps(value,allow_nan=False,sort_keys=True)
        with self._db() as c:
            c.execute("BEGIN IMMEDIATE")
            now=self._lease(b,actor,token["expires_at"])
            row=c.execute("SELECT binding,owner,epoch,expires FROM fences WHERE domain=?",(self.domain,)).fetchone()
            if row!=(content_digest(b),actor,token["epoch"],token["expires_at"]) or now>=row[3]:
                raise PermissionError("resource rejects stale or conflicting fence")
            prior=c.execute("SELECT request FROM writes WHERE domain=? AND request_id=?",(self.domain,request_id)).fetchone()
            digest=content_digest(request)
            if prior:
                if prior[0]!=digest:
                    raise ValueError("request identity conflict")
                return {"status":"ALREADY_RECORDED","native_execution_authorized":False}
            c.execute("INSERT INTO writes VALUES(?,?,?,?)",(self.domain,request_id,digest,encoded))
        return {"status":"FIXTURE_WRITE_RECORDED","native_execution_authorized":False}

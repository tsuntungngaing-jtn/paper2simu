"""A copied ledger cannot authorize a retry or manufacture a terminal."""
import json
import sqlite3
from contextlib import closing

import pytest

from server import clinic_reconcile as rec, local_cases


@pytest.mark.parametrize("change",["missing","duplicate","wrong_operation","guard","clock","parent","other"])
def test_stale_snapshot(tmp_path,change):
    source=tmp_path/"copy.db"
    end=1+local_cases.FOUR_HOURS_NS
    base=dict(paper="p",case_id="c",operation_id="op",solver="fluent",input_sha256="base",
              first_submit_ns=1,deadline_ns=end,job_root_pid=10,job_created=20,
              guard=dict(token="a"*32,job_root_pid=10,deadline_ns=end),state="SUBMITTED",submissions=1)
    row=dict(base,revision_of="base",input_sha256="r",job_root_pid=11,job_created=23,
             guard=dict(base["guard"],job_root_pid=11))
    if change=="clock": row["deadline_ns"]+=1
    if change=="guard": row["guard"]["job_root_pid"]=10
    if change=="parent": row["revision_of"]="other"
    if change=="wrong_operation": row["operation_id"]="other"
    with closing(sqlite3.connect(source)) as db:
        db.execute("create table cases(paper text,id text,op text,data text)")
        db.execute("create table case_revisions(paper text,case_id text,input_sha256 text,data text)")
        db.execute("insert into cases values ('p','c','op',?)",(json.dumps(base),))
        if change in ("duplicate","other"):
            db.execute("insert into cases values ('p','d',?,?)",
                       ("op" if change=="duplicate" else "op2",json.dumps(base)))
        db.execute("insert into case_revisions values ('p','c','r',?)",(json.dumps(row),))
        db.commit()
    before=source.read_bytes()
    def check():
        return rec.snapshot(source,"p","c","r",operation="op")
    if change in ("missing","other"):
        result=rec.inspect(check(),tmp_path)
        assert result["classification"]=="HOLD_RECONCILE"
        assert result["deadline_elapsed"] and not result["execution_performed"]
        assert not result["retry_authorized"]
    else:
        with pytest.raises(ValueError):
            check()
    assert source.read_bytes()==before
    assert list(tmp_path.iterdir())==[source]

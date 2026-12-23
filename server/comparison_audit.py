"""Read-only replay of an already consumed comparison proof. No launch or seal."""
from contextlib import closing
from pathlib import Path
import re
import sqlite3
import time

from . import legacy_pair, local_cases as local, science_workflow as wf, version_comparison as vc
from .fyp_legacy import direct, require, sha


def audit(consumer, pin, *, expected=None):
    registry = consumer.parent
    home = registry.parent.parent
    require(home.name == vc.HOME and registry.parent.name == "registry", "wrong registry")
    files = {}

    def bind(path):
        require(direct(path).stat().st_nlink == 1, "linked evidence")
        files[path] = sha(path)
        return path

    bind(consumer)
    require(files[consumer] == pin, "consumer registry digest changed")
    owner = wf.read(consumer)
    key = owner["identity"]
    require(registry.name == wf.digest(key[:2]), "wrong pair")
    records = {}
    for path in registry.glob("*.json"):
        rec = wf.read(bind(path))
        exp = rec["experiment_id"]
        require(re.fullmatch(r"[a-z0-9][a-z0-9_-]{0,95}", exp) and path.name == exp+".json"
                and rec["identity"] == key and rec["parent"] == owner["parent"]
                and exp not in records, "registry identity or parent mismatch")
        records[exp] = rec
    name = owner["experiment_id"]
    require(consumer.name == name+".json" and records[name] == owner and
            [k for k,v in records.items() if v.get("legacy_nonoverlap")] == [name],
            "ambiguous proof consumer")
    require(len(owner["legacy_nonoverlap"]) == 1, "expected one consumed sibling")
    proof, = owner["legacy_nonoverlap"]
    old = proof["experiment_id"]
    require(old != name and old in records, "missing original sibling")
    if expected is not None:
        require(expected == (home/old, key), "proof for another experiment")
    grant = wf.read(bind(home/"authorizations"/(name+".json")))
    require(wf.digest(grant) == owner["snapshot"]["selection_sha256"]
            and grant["authorized"] is True and grant["independent_version_experiment"] is True
            and grant["experiment_id"] == name and grant["parent"] == owner["parent"]
            and any(list(local.identity(x)) == key for x in grant["cases"])
            and grant["round_id"] == owner["round_id"] and owner["pair_key"] == key[:2]
            and grant["pair_key"] == key[:2] and grant["built_sha256"] == owner["built_sha256"]
            and grant["version_sha256"] == owner["version_sha256"], "selection changed")

    def quiet(path):
        for ext in ("-wal","-shm","-journal"):
            try:
                Path(str(path)+ext).lstat()
            except FileNotFoundError:
                continue
            raise ValueError("need standalone comparison ledger")

    def read(root, legacy=False):
        file = bind(vc._ledger(root))
        quiet(file)
        with closing(sqlite3.connect(file.as_uri()+"?mode=ro&immutable=1",uri=True)) as db:
            db.execute("PRAGMA trusted_schema=OFF")
            (p,c,o,data), = db.execute("SELECT paper,id,op,data FROM cases")
            base = wf.decode(data)
            require([p,c,o] == key == list(local.identity(base)) and base["solver"] == "fluent"
                    and base["submissions"] == 1 and base["job_root_pid"] > 0 and base["job_created"]
                    and 0 < base["first_submit_ns"] == base["deadline_ns"]-local.FOUR_HOURS_NS,
                    "original Job or clock mismatch")
            rows = [base]
            if db.execute("SELECT 1 FROM sqlite_master WHERE name='case_revisions'").fetchone():
                for p,c,data in db.execute("SELECT paper,case_id,data FROM case_revisions"):
                    row = wf.decode(data)
                    require([p,c] == key[:2] == list(local.identity(row)[:2]), "foreign revision")
                    rows.append(row)
        if legacy:
            require(len(rows)==1, "unexpected legacy revision")
        else:
            for r in rows:
                require(r["state"] in ("CLOSED","FAILED","TIMEOUT") and r["finished_ns"] > 0
                        and type(r["active_at_close"]) is int and r["active_at_close"] == 0,
                        "unresolved parent, sibling or revision")
        return base

    parent = read(home.parent)
    require(vc._parent_key(parent) == owner["parent"], "parent Job changed")
    jobs = {}
    seen = {parent["input_sha256"]}
    for exp, rec in records.items():
        row = jobs[exp] = read(home/exp, exp == old)
        require(row["input_sha256"] == rec["built_sha256"] and row["input_sha256"] not in seen,
                "changed or reused comparison input")
        seen.add(row["input_sha256"])
    source, child = jobs[old], jobs[name]
    require(child["state"] == "CLOSED" and source["deadline_ns"] < proof["boot"]["started_ns"]
            <= child["first_submit_ns"] <= child["finished_ns"] <= time.time_ns()
            and proof["boot"]["record"] > 0, "unproven comparison chronology")
    fresh = legacy_pair.inspect(home/old, source, records[old])
    require(wf.digest(dict(fresh,boot=proof["boot"])) == wf.digest(proof)
            and (fresh["boot"] == proof["boot"] or fresh["boot"]["started_ns"] > child["first_submit_ns"]),
            "legacy proof changed")
    require(set(registry.glob("*.json")) == {registry/(x+".json") for x in records},
            "registry changed during audit")
    for path, stamp in files.items():
        if path.name == "cases.sqlite3":
            quiet(path)
        require(sha(direct(path)) == stamp, "evidence changed during audit")
    return dict(state="LEGACY_NONOVERLAP_ONLY",legacy_state="SUBMITTED",original_exit="UNKNOWN",
                identity=key,consumer_state=child["state"],consumer_active_at_close=child["active_at_close"],
                consumer_first_submit_ns=child["first_submit_ns"],consumer_deadline_ns=child["deadline_ns"],
                experiment_id=old,job_root_pid=source["job_root_pid"],deadline_ns=source["deadline_ns"],
                first_submit_ns=source["first_submit_ns"],parent_pid=parent["job_root_pid"],
                consumer=name,consumer_pid=child["job_root_pid"],consumer_sha256=pin,
                boot_record=proof["boot"]["record"],proof_sha256=wf.digest(proof),
                case_complete=False,scientific_pass=False,release_authorized=False,new_submissions=0)


def for_task(task):
    key = list(local.identity(wf.read(direct(task))))
    registry = task.parent.parent/"registry"/wf.digest(key[:2])
    registry.stat()
    owners = [p for p in registry.glob("*.json") if wf.read(direct(p)).get("legacy_nonoverlap")]
    require(len(owners) == 1, "missing or ambiguous legacy_nonoverlap consumer")
    owner, = owners
    return audit(owner,sha(owner),expected=(task.parent,key))

"""Opt-in new physical phase from a pinned, reopened local COMSOL result."""
from contextlib import closing
import hashlib
import json
import math
from pathlib import Path
import re
import sqlite3

from .fluent_round import _hash
from .numerical import positive, require


def grid(c):
    p = c["phase"]
    require(c["mode"] == "maximum" and c.get("strict") is True
            and "correction" not in c and not c.get("resume_from_point")
            and positive(p["start_s"]) and p["start_s"] < c["target_s"]
            and math.isclose(c["checkpoint_s"],c["target_s"]-p["start_s"],rel_tol=0,abs_tol=1e-9)
            and isinstance(p["outputs"],list) and p["outputs"]
            and all(isinstance(w,list) and len(w)==2 for w in p["outputs"])
            and p["outputs"][0][1] == c["output_s"], "invalid phase span")
    times = [p["start_s"]]
    for end, step in p["outputs"]:
        require(positive(end) and positive(step) and times[-1] < end <= c["target_s"],
                "invalid phase window")
        n = round((end-times[-1])/step)
        require(n > 0 and math.isclose(times[-1]+n*step,end,rel_tol=0,abs_tol=1e-9),
                "unaligned phase output")
        start = times[-1]
        times.extend(start+j*step for j in range(1,n))
        times.append(end)
    require(times[-1] == c["target_s"] and all(b>a for a,b in zip(times,times[1:])), "phase does not cover target")
    cuts=p.get("breaks_s",[])
    require(isinstance(cuts,list) and all(positive(t) and t in times[1:-1] for t in cuts)
            and cuts==sorted(set(cuts)), "invalid phase checkpoints")
    return times


def validate_trial(c,p):
    require(c["mode"]=="maximum" and "correction" not in c
            and not ("phase" in c and "in_segment" in c)
            and positive(p["collapse_s"]) and positive(p["retry_initial_s"])
            and p["collapse_s"] < p["retry_initial_s"] <= c["internal_s"]
            and p["collapse_s"] < c.get("initial_s",c["internal_s"])
            and p["retry_initial_s"] != c.get("initial_s")
            and isinstance(p["basis"],str) and p["basis"].strip(), "invalid recovery settings")


def validate(c):
    p = c["phase"]
    grid(c)
    validate_trial(c,p)
    fields=p.get("continuous_fields")
    require(isinstance(fields,dict) and fields and all(re.fullmatch(r"[A-Za-z][A-Za-z0-9_.]*",k)
            and positive(v) for k,v in fields.items()),"identify differential fields and absolute tolerances")
    require(isinstance(p["file"],str) and not any(ch in p["file"] for ch in "\r\n\0")
            and re.fullmatch("[A-Za-z][A-Za-z0-9_]*",p["study"])
            and all(re.fullmatch("[a-f0-9]{64}",p[k]) for k in ("sha256","receipt_sha256"))
            and type(p["maxsegiter"]) is int and p["maxsegiter"]>=0, "invalid phase controls")


def source(plan):
    """Called while the worker holds a deny-write lock on the original MPH."""
    from .science_workflow import digest
    from .local_cases import identity
    from .fluent_round import content_digest
    c = plan["transient"]
    p = c["phase"]
    path = Path(p["file"])
    require(path.is_absolute() and path.resolve(strict=True)==path and path.is_file() and path.stat().st_nlink==1
            and re.fullmatch(r"point-[1-9]\d*\.mph",path.name), "unexpected checkpoint path")
    native = path.parent
    folder = native.parent
    storage = folder.parent
    require(storage.name == ".paper2simu-local" and folder.name.startswith(("run-","revision-")),"unknown run")
    receipt = path.with_suffix(".json")
    for file in (receipt,folder/"plan.json",folder/"terminal-c2.json",storage/"cases.sqlite3",
                 folder/"NativeRecipe.java"):
        require(file.resolve(strict=True)==file and file.is_file(),"indirect source record")
    data = receipt.read_bytes()
    require(hashlib.sha256(data).hexdigest()==p["receipt_sha256"],"changed receipt")
    item = json.loads(data)
    old = json.loads((folder/"plan.json").read_bytes())
    paper,case,op = identity(old)
    require((paper,case)==identity(plan)[:2] and op!=identity(plan)[2]
            and old["solver"]==plan["solver"]=="comsol" and old["version"]==plan["version"]
            and old["transient"]["context"]==c["context"]
            and sorted(old["transient"]["physics"])==sorted(c["physics"]), "foreign source")
    db = storage/"cases.sqlite3"
    with closing(sqlite3.connect(db.as_uri()+"?mode=ro",uri=True)) as conn:
        entry = conn.execute("SELECT data FROM cases WHERE paper=? AND id=? AND op=?",
                             (paper,case,op)).fetchone()
        require(entry is not None,"missing source ledger")
        row = json.loads(entry[0])
        if folder.name.startswith("revision-"):
            child=conn.execute("SELECT data FROM case_revisions WHERE paper=? AND case_id=? AND input_sha256=?",
                               (paper,case,old["case_sha256"])).fetchone()
            require(child is not None,"missing revision ledger")
            base,row=row,json.loads(child[0])
            require(row["revision_of"]==base["input_sha256"] and base["active_at_close"]==0
                    and row["first_submit_ns"]==base["first_submit_ns"]
                    and row["deadline_ns"]==base["deadline_ns"],"unbound revision")
    terminal=(folder/"terminal-c2.json").read_bytes()
    unstaged={k:v for k,v in old.items() if k!="case_sha256"}
    require(row.get("plan_sha256") in (content_digest(old),content_digest(unstaged))
            and hashlib.sha256(terminal).hexdigest()==row.get("terminal_sha256")
            and json.loads(terminal)=={k:v for k,v in row.items() if k!="terminal_sha256"}
            and row["submissions"]==1 and identity(row)==identity(old)
            and 0<row["first_submit_ns"] and row["deadline_ns"]-row["first_submit_ns"]==14400*10**9
            and _hash(folder/"NativeRecipe.java")==row["input_sha256"],"unverified terminal")
    require((row["state"],row["exit_code"]) in (("CLOSED",0),("TIMEOUT",124)) and row["active_at_close"]==0
            and Path(row["folder"])==folder and Path(row["ready"]["folder"])==native
            and row["operation_id"]==item["operation"]==old["operation_id"]
            and item["contract"]==row["time_contract"]==digest(old["transient"])
            and item["recipe"]==row["input_sha256"]==old["case_sha256"]
            and item["deadline_ns"]==row["deadline_ns"]
            and item["reopened_s"]==p["start_s"]
            and item["checkpoint"]==path.name==f"point-{item['index']}.mph"
            and item["sha256"]==p["sha256"]==_hash(path),"unverified source point")
    return path


def wire(c):
    p = c["phase"]
    return "\n".join((p["file"],p["study"]," ".join(map(str,p.get("breaks_s",[]))),
        f"{p['collapse_s']} {p['retry_initial_s']} {p['maxsegiter']}",
        " ".join(f"{k}={v}" for k,v in p["continuous_fields"].items()),
        " ".join(map(str,grid(c)))))

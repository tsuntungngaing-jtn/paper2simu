from pathlib import Path
import sqlite3,socket,time,json,os,hashlib
from contextlib import closing
LEGACY_HOST_SHA256 = "c5e9aec41fe8828f2cd9c9f1a6e14591d65e39df8f83d22eb2a110eea34e3e7a"

def key(x):
    return ' '.join(x.casefold().split())
def admit(task,paths,read,execute,*,verify_existing=False):
    host=socket.gethostname().upper()
    doc=read(task)
    decision=doc.get("crosscheck",{})
    if decision.get("host")!=host or set(decision.get("sources",{}))!={"PC7","PC8","PC10"} or not all(isinstance(v,str) and v.strip() for v in decision["sources"].values()):
        raise ValueError("crosscheck must identify this host and PC7/PC8/PC10 evidence")
    keys=[]
    for p in paths:
        row=read(p)
        paper,case=map(key,(row["paper"],row["case_id"]))
        if not paper or not case or not (p.parent/"reproduction-task.md").is_file():
            raise ValueError("missing case identity or reproduction-task.md")
        if not row.get("plan") or row.get("environment_block"):
            raise ValueError("prepared native case required")
        plan=read(p.parent/row["plan"])
        if [plan[k] for k in ("paper","case_id","operation_id")]!=[row[k] for k in ("paper","case_id","operation_id")]:
            raise ValueError("plan identity")
        asset=(p.parent/plan["case"]).resolve(strict=True)
        if not asset.is_relative_to(p.parent) or not asset.name.endswith(".cas.h5") or plan["solver"]!="fluent":
            raise ValueError("expected local Fluent case")
        if plan["version"]!=("23.1" if hashlib.sha256(host.encode()).hexdigest()==LEGACY_HOST_SHA256 else "24.2"):
            raise ValueError("wrong native version")
        with asset.open("rb") as f:
            h=hashlib.sha256()
            for chunk in iter(lambda:f.read(1048576),b""):h.update(chunk)
        if h.hexdigest()!=plan["case_sha256"]: raise ValueError("case changed")
        from .attended_revision import candidates
        pool=candidates(p,row,plan)
        keys.extend('case:'+h for h in pool)
        keys.extend(["identity:"+json.dumps([paper,case]),"case:"+h.hexdigest()])
    if len(set(keys))!=len(keys):raise ValueError("duplicate case")
    if verify_existing:
        file=Path(os.environ["LOCALAPPDATA"])/"Paper2Simu"/"online"/"reservations.sqlite3"
        with closing(sqlite3.connect(file.as_uri()+"?mode=ro",uri=True,timeout=0)) as db:
            db.execute("BEGIN")
            for k in keys:
                if db.execute("SELECT campaign FROM reserved WHERE k=?",(k,)).fetchall()!=[(str(task),)]:
                    raise ValueError("reservation mismatch")
    if not execute:return
    folder=Path(os.environ["LOCALAPPDATA"])/"Paper2Simu"/"online"
    folder.mkdir(parents=True,exist_ok=True)
    with closing(sqlite3.connect(folder/"reservations.sqlite3",timeout=0)) as db:
        db.execute("CREATE TABLE IF NOT EXISTS reserved(k TEXT PRIMARY KEY, campaign TEXT, at_ns INTEGER)")
        db.execute("BEGIN IMMEDIATE")
        for k in keys:
            old=db.execute("select campaign from reserved where k=?",(k,)).fetchone()
            if old:raise ValueError("PRIOR_RESERVATION_HOLD "+old[0])
            db.execute("insert into reserved values(?,?,?)",(k,str(task),time.time_ns()))
        db.commit()

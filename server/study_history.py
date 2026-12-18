"""Audit a pre-fix requested-step observation without modifying a single job record."""
from pathlib import Path
from contextlib import closing
import sqlite3
from . import fluent_round as fr, fluent_trace


def requested(ret):
    return any(x.get("source")=="rp_vars(number-of-iterations)"
               for x in ret.get("telemetry",{}).get("counters",[]))


def corroborate(row):
    """Ledger-pinned stream summary plus matching saved residual series and two transcripts."""
    try:
        import h5py
        ret=row["returned"]
        root=Path(row["folder"]).resolve(strict=True)
        rb=row["readback"]
        plan=fr.read(root/"plan.json")
        from .local_cases import snapshot
        db=root.parent/"cases.sqlite3"
        if db.is_symlink() or root.parent.name!=".paper2simu-local":
            return None
        with closing(sqlite3.connect(db.as_uri()+"?mode=ro",uri=True)) as handle:
            original=snapshot(handle,plan)
        if not original or any(row.get(k)!=v for k,v in original.items()):
            return None
        raw_read=fr.read(root/"readback.json")
        if (rb.get("additional_iterations")!=0 or rb["iterations_after"]!=rb["iterations_before"]
                or rb["pid"]!=raw_read["pid"] or any(rb.get(k)!=v for k,v in raw_read.items())):
            return None
        t=ret["telemetry"]
        n=t["last_step"]
        limit=ret["iteration_limit"]
        release=fr.read(root/"release.json")
        if (not requested(ret) or row["state"]!="CLOSED" or row["solver"]!="fluent"
                or not all(row.get(k) for k in fluent_trace._KEYS)
                or row["exit_code"] or row["active_at_close"] or row["submissions"]!=1
                or t["subscription"]!="REGISTERED" or type(n)!=int or not 2<=n<=limit
                or n!=t["residual_rows"] or ret!=fr.read(root/"returned.json")
                or ret["iteration_delta"]!=limit or plan["iterations"]!=limit
                or plan["version"]!="24.2" or release["deadline_ns"]!=row["deadline_ns"]
                or not row["first_submit_ns"]<=ret["at_ns"]<=row["finished_ns"]<row["deadline_ns"]
                or release["operation_id"]!=row["operation_id"]
                or any(plan[k]!=row[k] for k in ("paper","case_id","operation_id"))
                or row["input_sha256"]!=plan["case_sha256"]
                or fr._hash(root/"current.cas.h5")!=row["input_sha256"]
                or fr.read(root/"ready.json")!=row["ready"] or rb["pid"]==row["ready"]["pid"]
                or fr.read(root/"readback.json")["raw"]!=rb["raw"]
                or any(fr._hash(root/name)!=row["saved"][name] for name in ("result.cas.h5","result.dat.h5"))):
            return None
        with h5py.File(root/"result.dat.h5","r") as h:
            groups=h["results/residuals/phase-1"]
            if not {"continuity","energy"}<=set(groups):
                return None
            for group in groups.values():
                if group["iterations"][:].flatten().tolist()!=list(range(1,n+1)):
                    return None
        logs=sorted(root.glob("fluent-*.trn"))
        if len(logs)!=2 or any(p.is_symlink() for p in logs):
            return None
        a,b=[p.read_text(errors="replace") for p in logs]
        if (str(root/"current.cas.h5") not in a or "Hybrid initialization is done." not in a
                or "Shutdown Complete." not in b or any(str(root/name) not in text
                    for text in (a,b) for name in ("result.cas.h5","result.dat.h5"))):
            return None
        stream=fluent_trace.Stream(limit)
        for line in a.split("Hybrid initialization is done.",1)[1].splitlines():
            stream.feed(line)
        if (stream.result(None,None)!=(n,True) or stream.lines[-1]!=t["terminal_line"]
                or len(stream.lines)!=n+1 or any(fluent_trace._STEP.fullmatch(line)
                or fluent_trace._END.fullmatch(line) for line in b.splitlines())):
            return None
        return dict(count=n,logs={p.name:fr._hash(p) for p in logs},
                    reopen="NO_ITERATE_IN_TRANSCRIPT",data=row["saved"]["result.dat.h5"])
    except (ImportError,OSError,sqlite3.Error,ValueError,KeyError,AttributeError,TypeError,IndexError):
        return None

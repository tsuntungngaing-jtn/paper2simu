"""Non-overlap only, for an expired local Fluent sibling. Never seal or resume it."""
import ctypes
import json
from pathlib import Path
import re
import time

from . import local_cases as local


def require(ok, reason):
    if not ok:
        raise ValueError("HOLD_RECONCILE: "+reason)


def kernel(folder):
    import win32api
    from .managed_workflow import boot_marker
    api=ctypes.windll.kernel32
    require(api.GetDriveTypeW(folder.anchor)==3,"original local volume required")
    api.GetTickCount64.restype=ctypes.c_ulonglong
    event=boot_marker()
    now=time.time_ns()
    uptime=api.GetTickCount64()
    require(uptime>0,"unknown kernel uptime")
    return win32api.GetComputerName(),event,now-uptime*10**6


def live_birth(pid):
    from .windows_job import process_identity
    return process_identity(pid)


def inspect(root,row,record):
    from .science_workflow import digest
    require(row.get("state")=="SUBMITTED" and row.get("solver")=="fluent"
            and not any(k in row for k in ("guard","workflow_boot","terminal_sha256",
                                           "finished_ns","active_at_close","exit_code"))
            and row.get("submissions")==1 and row.get("job_created")
            and row.get("supervisor_pid",0)>0 and row.get("job_root_pid",0)>0,
            "not an unsealed legacy Fluent submission")
    end=row["deadline_ns"]
    require(0<row["first_submit_ns"]==end-local.FOUR_HOURS_NS and end<time.time_ns(),
            "old deadline not elapsed")
    folder=Path(row["folder"])
    require(folder.parent==root/".paper2simu-local" and folder.name.startswith("run-")
            and folder.resolve(strict=True)==folder and not list(folder.glob("guard-*"))
            and not (folder/"terminal-c2.json").exists(),"original legacy folder required")
    host,boot,epoch=kernel(folder)
    require(boot["record"]>0 and end<boot["started_ns"]<=time.time_ns()
            and end<epoch<=time.time_ns(),"no independent post-deadline kernel restart")
    for pid,birth in ((row["job_root_pid"],row["job_created"]),
                      (row["supervisor_pid"],row.get("supervisor_birth"))):
        live=live_birth(pid)
        require(live is None or (birth and birth!=live and live*10**9>end),"active or uncertain owner")
    hashes={}

    def file(name):
        p=folder/name
        require(p.is_file() and p.resolve()==p and p.stat().st_nlink==1,
                "missing or redirected "+name)
        stat=p.stat()
        require(max(getattr(stat,"st_birthtime_ns",stat.st_ctime_ns),stat.st_mtime_ns)
                <min(epoch,boot["started_ns"]),"receipt not from previous boot: "+name)
        hashes[name]=local.fr._hash(p)
        return p

    plan=json.loads(file("plan.json").read_bytes())
    ready=json.loads(file("ready.json").read_bytes())
    release=json.loads(file("release.json").read_bytes())
    # stage() expands the case path and inserts round=1 after claim().
    case=Path(plan["case"])
    require(case.parent==root,"case outside registered sibling")
    variants=[dict(plan,case=name) for name in (str(case),case.name)]
    if plan.get("round")==1:
        variants += [{k:v for k,v in item.items() if k!="round"} for item in variants]
    require(list(local.identity(row))==record["identity"]==list(local.identity(plan))
            and plan["solver"]=="fluent" and plan["experiment_id"]==root.name==record["experiment_id"]
            and any(row.get("plan_sha256")==local.fr.content_digest(v)
                    and record["snapshot"]["plan_sha256"]==digest(v) for v in variants)
            and ready==row.get("ready") and ready["pid"]>0
            and release==dict(operation_id=row["operation_id"],deadline_ns=end),
            "plan, ready or release identity mismatch")
    file("current.cas.h5")
    require(hashes["current.cas.h5"]==row["input_sha256"]==plan["case_sha256"]==record["built_sha256"],
            "legacy input mismatch")
    transcripts=list(folder.glob("fluent-*.trn"))
    require(len(transcripts)==1,"ambiguous local transcript")
    with file(transcripts[0].name).open("rb") as f:
        header=f.read(65536).decode("ascii","replace")
    nodes=re.findall(r'^Host spawning Node \d+ on machine "([^"]+)"',header,re.M)
    require(host and nodes and all(n.casefold()==host.casefold() for n in nodes)
            and f'Current Directory: "{folder}"' in header,"foreign or distributed Fluent session")
    return dict(classification="LEGACY_NONOVERLAP_ONLY",legacy_state="SUBMITTED",
                job_root_pid=row["job_root_pid"],deadline_ns=end,experiment_id=root.name,
                row_sha256=digest(row),record_sha256=digest(record),files=hashes,boot=boot)

"""Internal handshake for the enrolled workflow. No solver launch API."""
from contextvars import ContextVar
from pathlib import Path
import math
import os
import subprocess
import time

from . import fluent_round as files

binding = ContextVar("workflow_binding",default=None)


def require(ok, reason):
    if not ok:
        raise ValueError(reason)


def check_open():
    cancel=getattr(binding.get(),"cancel",None)
    if cancel is not None and cancel.is_set() is True:
        raise InterruptedError("OPERATION_STOP")
    closed=getattr(binding.get(),"closed",None)
    if closed is not None and closed.is_set() is True:
        raise InterruptedError("HOST_CLOSED")


def recovery():
    owner=binding.get()
    return getattr(owner,"recovery",None)


def ceiling(base):
    record=recovery()
    if record:
        require(base["terminal_sha256"]==record["parent"] and
                base["deadline_ns"]==record["deadline_ns"],"CHANGED_RECOVERY_PARENT")
        return record["end_tick"]
    return base["watch_end_tick"]


def remaining(deadline):
    left=deadline-time.time_ns()
    clock=recovery()
    return min(left,clock["end_tick"]-time.perf_counter_ns()) if clock else left


def stop_path(root, ref):
    record=recovery()
    if record:
        require(ref=="stop-drill/stop.json" and root==binding.get().root,"UNBOUND_REBOOT_DRILL")
        return root/("stop-drill-"+files.content_digest(record))/"stop.json"
    return root/ref


def check_drill(task, base):
    """Protect the drill itself, including calls outside the stdio service."""
    owner=binding.get()
    if not owner and not (base and (base.get("workflow_owner") or base.get("s09_profile"))):
        return
    require(owner and owner.task==task and owner.cfg.get("allow_stop_drill") is True
            and base and owner.parent and owner.parent==base["terminal_sha256"],
            "STOP_DRILL_NOT_ENROLLED")
    owner.check(base,base)
    require(time.time_ns()<base["deadline_ns"] and time.perf_counter_ns()<ceiling(base),
            "EXPIRED")


def arm(row, job, guard):
    g=row.get("guard") or {}
    require(g.get("state")=="ARMED" and g.get("job_root_pid")==job.pid==row["job_root_pid"]
            and g.get("pid")==guard.p.pid and g.get("token")==guard.token
            and (g.get("end_tick")==row["watch_end_tick"] or
                 (row.get("revision_of") and 0 < g["end_tick"] < row["watch_end_tick"])) and g.get("deadline_ns")==row["deadline_ns"]
            and row["deadline_ns"]-row["first_submit_ns"]==14_400_000_000_000,
            "STOP_GUARD_NOT_BOUND")
    guard.verify()
    members=job.member_pids()
    require(row["ready"]["pid"] in members and job.pid in members
            and row["ready"]["java_pid"] in members and row["ready"]["java_pid"]not in (job.pid,row["ready"]["pid"]),
            "SOLVER_OUTSIDE_JOB")


def compile_reader(native):
    from scripts.check_comsol_java import java_environment, tools
    source=native.folder/"source"
    api=native.root/"apiplugins"
    if not api.is_dir():
        api=native.root/"plugins"
    subprocess.run([tools(native.root)/"javac.exe","-proc:none","-encoding","UTF-8",
                    "-cp",str(source)+os.pathsep+str(api/"*"),"-d",str(source),
                    Path(__file__).resolve().parents[1]/"scripts/IndependentRead.java"],
                   cwd=source,check=True,timeout=90,env=java_environment(native.root))


def reopen(native):
    from scripts.check_comsol_java import java_environment, tools
    from .windows_job import lock_input
    folder=native.folder
    cp=getattr(native,"phase_cp",str(folder/"source")+os.pathsep+str(native.root/"plugins/*"))
    with lock_input(folder/"model.mph"), (folder/"independent.log").open("xb") as log:
        proc=subprocess.Popen([tools(native.root)/"java.exe","-cp",cp,"IndependentRead"],
            cwd=folder,stdin=subprocess.PIPE,stdout=log,stderr=subprocess.STDOUT,
            env=java_environment(native.root),creationflags=subprocess.CREATE_NO_WINDOW)
        try:
            files.publish(Path("reader-ready.json"),dict(pid=proc.pid))
            grant=files.wait_for(Path("reader-member.json"))
            require(grant==dict(pid=proc.pid) and proc.poll() is None,"READER_NOT_BOUND")
            proc.communicate(input=b"READ\n")
            require(proc.returncode==0,"READER_FAILED")
        finally:
            if proc.poll() is None:
                proc.kill()
                proc.wait()


def admit_reader(row,folder,job,guard):
    pid=files._read_receipt(folder/"reader-ready.json")["pid"]
    guard.verify()
    require(type(pid) is int and pid not in (job.pid,row["ready"]["java_pid"])
            and pid in job.member_pids() and time.time_ns()<row["deadline_ns"],"READER_OUTSIDE_JOB")
    row["independent_pid"]=pid
    files.publish(folder/"reader-member.json",dict(pid=pid))


def verify_reader(row):
    folder=Path(row["ready"]["folder"])
    require(folder.resolve(strict=True).parent==Path(row["folder"]).resolve(strict=True),"READER_FOLDER")
    data=folder/"independent.tsv"
    pid,*lines=data.read_text("utf8").splitlines()
    require(int(pid)==row["independent_pid"] and int(pid) not in
            (row["ready"]["java_pid"],row["job_root_pid"]),"READER_ID")
    values=row["readback"]["quantities"]
    seen=set()
    for line in lines:
        key,value=line.split("\t")
        require(key in values and key not in seen and math.isclose(float(value),values[key]["computed"],
                rel_tol=1e-10,abs_tol=1e-10),"INDEPENDENT_MISMATCH")
        seen.add(key)
    require(seen and seen==set(values),"INCOMPLETE_REOPEN")
    return files._hash(data)

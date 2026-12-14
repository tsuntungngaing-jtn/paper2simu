"""Independent Windows heat smoke test. No case import, queue, enrollment or MCP."""
import hashlib
import math
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import time
from contextlib import contextmanager

from scripts.check_comsol_java import compile_worker, java_environment, sources, tools
from .java_local import Job

GIB = 1024**3


def sha(path):
    h = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1048576), b""):
            h.update(chunk)
    return h.hexdigest()


def discover(root=None):
    if root or os.getenv("COMSOL_ROOT"):
        path = Path(root or os.environ["COMSOL_ROOT"]).resolve(strict=True)
        tools(path)
        return path
    import win32api
    import win32file
    candidates = []
    for drive in win32api.GetLogicalDriveStrings().split("\0"):
        if drive and win32file.GetDriveType(drive) == 3:
            for path in Path(drive, "Program Files", "COMSOL").glob("COMSOL*/Multiphysics"):
                try:
                    tools(path)
                except FileNotFoundError:
                    continue
                candidates.append(path)
    if not candidates:
        raise FileNotFoundError("use --root for a custom COMSOL installation")
    return max(candidates, key=version).resolve(strict=True)


def version(root):
    import win32api
    info = win32api.GetFileVersionInfo(str(root/"bin/win64/comsol.exe"), "\\")
    return tuple(x for field in ("FileVersionMS", "FileVersionLS")
                 for x in divmod(info[field], 65536))


def license_source(root):
    # File discovery and negative screening cannot establish legal entitlement.
    setting = os.getenv("LMCOMSOL_LICENSE_FILE") or os.getenv("LM_LICENSE_FILE")
    default = root/"license/license.dat"
    if setting and default.is_file() and re.search(rb"solidsquad",default.read_bytes(),re.I):
        return "SUSPECT", sha(default)
    path = Path(setting) if setting else default
    if setting and re.fullmatch(r"\d{0,5}@[\w.-]+", setting):
        return "SERVER", hashlib.sha256(setting.encode()).hexdigest()
    if not path.is_absolute() or not path.is_file():
        return "UNKNOWN", None
    raw = path.read_bytes()
    digest = hashlib.sha256(raw).hexdigest()
    if re.search(rb"solidsquad|academic|classkit|trial|evaluation|noncommercial",raw,re.I):
        return "SUSPECT", digest
    if not re.search(rb"(?im)^\s*(?:SERVER\s+\S+|(?:FEATURE|INCREMENT)\s+\S+\s+LMCOMSOL\b)",raw):
        return "UNKNOWN", digest
    return "FILE", digest


def holder_confirmation(root, report):
    if report["source"] not in ("FILE", "SERVER") or not sys.stdin.isatty():
        return False
    print("Check the active license source for",root,report["version"],file=sys.stderr)
    print(os.getenv("LMCOMSOL_LICENSE_FILE") or os.getenv("LM_LICENSE_FILE")
          or root/"license/license.dat", file=sys.stderr)
    answer = input("License holder only. After checking current commercial coverage for this "
                   "source, machine, user, version and heat physics, and an independently "
                   "available seat, enter the record you checked (COMSOL_ACCOUNT or "
                   "COMMERCIAL_CONTRACT). Otherwise press Enter. No keys: ")
    if answer not in ("COMSOL_ACCOUNT","COMMERCIAL_CONTRACT"):
        return False
    report["holder_record"] = answer
    return True


def observe():
    ps = Path(os.environ["SystemRoot"])/"System32/WindowsPowerShell/v1.0/powershell.exe"
    script = r"""$ErrorActionPreference='Stop'
    $os=Get-CimInstance Win32_OperatingSystem
    $p=@(Get-CimInstance Win32_Process | Where-Object {
      $_.Name -match '^(comsol|fluent|ansys[0-9]|cfx|abaqus|mphserver)' -or
      ($_.Name -match '^javaw?\.exe$' -and
       (!$_.CommandLine -or $_.CommandLine -match 'comsol|NativeRecipe|EditableMph'))
    } | Select-Object ProcessId,Name)
    [pscustomobject]@{processes=$p;freeKiB=$os.FreePhysicalMemory;
      load=(Get-CimInstance Win32_Processor | Measure-Object LoadPercentage -Average).Average
    } | ConvertTo-Json -Compress"""
    return json.loads(subprocess.run([ps,"-NoProfile","-NonInteractive","-Command",script],
                      capture_output=True,check=True,timeout=20).stdout)


def managed(env):
    # Ignore legacy MCP transport settings. Never consume a managed operation.
    return any(env.get(key) for key in (
        "PAPER2SIMU_COORDINATION_DB", "PAPER2SIMU_RESOURCE_ID", "PAPER2SIMU_EXECUTOR_ID",
        "PAPER2SIMU_OPERATION_ID", "PAPER2SIMU_CASE_ID", "PAPER2SIMU_EXECUTION_PROFILE",
        "COMSOL_TOOL_ROLE")) or any(env.get(key) == "1" for key in (
        "PAPER2SIMU_REQUIRE_CASE_CLOCK", "PAPER2SIMU_REQUIRE_A04_GATE"))


def resources(snapshot, own=None):
    if any(p["ProcessId"] != own for p in snapshot["processes"]):
        return "SIMULATION_BUSY"
    if snapshot["freeKiB"] < 5*1024**2 or snapshot["load"] is None or snapshot["load"] > 85:
        return "RESOURCE_HEADROOM"
    return None


@contextmanager
def exclusive():
    import win32event
    handle = win32event.CreateMutex(None,False,r"Global\Paper2SimuIndependentHeat")
    try:
        if win32event.WaitForSingleObject(handle,0) != 0:
            raise PermissionError("standalone allocation occupied or abandoned")
        try:
            yield
        finally:
            win32event.ReleaseMutex(handle)
    finally:
        handle.Close()


def wait_empty(job, grace=5):
    # Windows may signal the process handle before updating job accounting.
    deadline = time.monotonic()+grace
    while job.active():
        if time.monotonic() >= deadline:
            raise RuntimeError("owned process tree did not drain")
        time.sleep(.025)


def owned(cmd, folder, env, log, timeout, release=None):
    """Hold the child on stdin until attached. Never open another job by name."""
    import win32job as jobs
    with log.open("xb") as stream:
        child = subprocess.Popen(cmd,cwd=folder,env=env,stdin=subprocess.PIPE,
                stdout=stream,stderr=subprocess.STDOUT,creationflags=subprocess.CREATE_NO_WINDOW)
        job = None
        try:
            job = Job(child)
            level = jobs.JobObjectExtendedLimitInformation
            info = jobs.QueryInformationJobObject(job.handle, level)
            info["BasicLimitInformation"]["LimitFlags"] |= jobs.JOB_OBJECT_LIMIT_JOB_MEMORY
            info["JobMemoryLimit"] = 3*GIB
            jobs.SetInformationJobObject(job.handle,level,info)
            if release is None:
                job.terminate()
            else:
                release(child.pid)
                child.stdin.write(b"START\n")
                child.stdin.close()
            code = child.wait(timeout=timeout)
            wait_empty(job)
            if code != (1 if release is None else 0):
                raise RuntimeError(f"child exit {code}, see {log.name}")
            return child.pid
        finally:
            if job:
                try:
                    if job.active():
                        job.terminate()
                        wait_empty(job)
                finally:
                    job.handle.Close()
            if not job and child.poll() is None:
                child.kill()
            child.wait(timeout=10)
            child.stdin.close()


def integrity(folder, hashes):
    for name, digest in hashes.items():
        path = folder/name
        if path.resolve(strict=True) != path or sha(path) != digest:
            raise ValueError("saved MPH changed: "+name)


def lifecycle(folder, report, launch, save):
    hashes = report["mph_sha256"] = {}
    for stage, output, receipts in (("build","Original.mph",["T01"]),
                                     ("edit","Modified.mph",["T02","T04"]),
                                     ("verify",None,["T05"])):
        report["phase"] = stage
        save()
        integrity(folder,hashes)
        start = time.monotonic()
        try:
            launch(stage)
        finally:
            report.setdefault("seconds",{})[stage] = time.monotonic()-start
            integrity(folder,hashes)
        if output:
            path = folder/output
            if path.resolve(strict=True) != path or not path.stat().st_size:
                raise ValueError("invalid MPH")
            digest = sha(path)
            if digest in hashes.values():
                raise ValueError("unchanged copy")
            hashes[output] = digest
        for test in receipts:
            values = dict(line.split(",") for line in (folder/(test+".csv")).read_text().splitlines())
            data = {k:float(v) for k,v in values.items()}
            if set(data) != {"mean_K","min_K","max_K","center_K","flux_W_m2"} or not all(
                    math.isfinite(v) for v in data.values()):
                raise ValueError("invalid heat readback")
            report[test] = data
        save()
    for a,b in (("T01","T02"),("T04","T05")):
        if not report[a] or report[a].keys()!=report[b].keys() or any(
                abs(v-report[b][k]) > 1e-7*max(1,abs(v)) for k,v in report[a].items()):
            raise ValueError("reopened results changed")


def run_heat(root=None, check_only=False):
    base = Path(os.environ.get("LOCALAPPDATA",tempfile.gettempdir()))/"Paper2Simu"/"heat"
    base.mkdir(parents=True,exist_ok=True)
    folder = Path(tempfile.mkdtemp(dir=base)).resolve()
    report = dict(job_id=folder.name,folder=str(folder),state="PREFLIGHT",T03="NOT_RUN",
                  license="LICENSE_UNVERIFIED",solver="SOLVER_NOT_STARTED",started=time.time())

    def save():
        tmp = folder/"status.tmp"
        tmp.write_text(json.dumps(report,indent=2,allow_nan=False),encoding="utf8")
        tmp.replace(folder/"status.json")

    try:
        save()
        if os.name != "nt":
            raise OSError("Windows required")
        root = discover(root)
        java = tools(root)
        source, digest = license_source(root)
        report.update(root=str(root),version=".".join(map(str,version(root))),
                      source=source,source_sha256=digest,cpu=os.cpu_count(),threads=1,
                      java_sha256=sha(java/"java.exe"),javac_sha256=sha(java/"javac.exe"),
                      inventory=observe())
        if source=="SUSPECT":
            report["license"]="LICENSE_CONFIGURATION_SUSPECT"
        reason = resources(report["inventory"])
        if reason or check_only:
            report["state"] = reason or "CHECK_ONLY"
            return report
        if managed(os.environ):
            raise PermissionError("separate managed context required")
        if not holder_confirmation(root,report):
            report["state"]="LICENSE_BLOCKED"
            return report
        report["license"]="HOLDER_ATTESTED"
        with exclusive():
            env = java_environment(root)
            report["stop_probe_pid"] = owned([sys.executable,"-I","-S","-c","input()"],
                                             folder,env,folder/"stop.log",10)
            files = sources()
            files["StandaloneComsol.java"] = Path(__file__).parents[1].joinpath(
                "scripts/StandaloneComsol.java").read_bytes()
            report["sources"] = {k:hashlib.sha256(v).hexdigest() for k,v in files.items()}
            classes = folder/"classes"
            classes.mkdir()
            cmd = compile_worker(root,classes,files,standalone=True)
            cmd[1:1] = ["-XX:ActiveProcessorCount=1","-Xmx1024m"]

            def launch(stage):
                def release(pid):
                    snapshot = observe()
                    reason = resources(snapshot,pid)
                    if reason or license_source(root)!=(source,digest):
                        raise PermissionError(reason or "license source changed")
                    report.setdefault("workers",{})[stage]=pid
                    report["state"]="RUNNING"
                    save()
                owned(cmd+["StandaloneComsol",stage],folder,env,folder/(stage+".log"),300,release)

            lifecycle(folder,report,launch,save)
            events = (folder/"events.log").read_text()
            if any(events.count(stage+" "+event+"\n") != 1 for stage in ("build","edit")
                   for event in ("SOLVE_CALL","SOLVE_RETURN")):
                raise ValueError("missing solve record")
            report["state"]="API_PASS"
    except (Exception,KeyboardInterrupt) as exc:
        report.update(state="ERROR",error=f"{type(exc).__name__}: {exc}")
    finally:
        events = folder/"events.log"
        if events.exists():
            lines = events.read_text()
            report["solve_calls"] = lines.count(" SOLVE_CALL")
            report["solve_returns"] = lines.count(" SOLVE_RETURN")
            if " CHECKOUT_REFUSED" in lines:
                report["vendor_checkout"]="REFUSED"
            if report["solve_calls"]:
                report["solver"]="SOLVE_RETURNED" if report["solve_calls"]==report["solve_returns"] else "RETURN_UNCONFIRMED"
        report["finished"]=time.time()
        save()
    return report

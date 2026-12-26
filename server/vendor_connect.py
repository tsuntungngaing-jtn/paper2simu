"""Connection-only vendor calls. No model input, provider discovery or solve."""
from contextlib import redirect_stdout, redirect_stderr
import json
import os
from pathlib import Path
import re
import socket
import subprocess
import sys
import time

def _assigned(digest):
    import hashlib
    name = socket.gethostname().upper()
    return name if hashlib.sha256(name.encode()).hexdigest() == digest else None

PC7 = _assigned("a2b5b52444a576ed4c81bd5a945bf495b914db05c1618d9ba33c2f7b1e020a9e")
PC8 = _assigned("c5e9aec41fe8828f2cd9c9f1a6e14591d65e39df8f83d22eb2a110eea34e3e7a")
PC9 = _assigned("a915f298fe7342b2eb46178aea04061224ecaf744a4118dfdf47d12e6f772b10")
V231 = r"C:\ANSYS2023\ANSYS Inc\v231\fluent\ntbin\win64\fluent.exe"


def isolated_api():
    """Inspect the actual worker interpreter without loading a solver or user site."""
    probe = ("from importlib.metadata import version; "
             "print(version('ansys-fluent-core'))")
    try:
        result = subprocess.run([sys.executable,"-I","-B","-c",probe],
                                capture_output=True,text=True,timeout=15)
    except (OSError,subprocess.TimeoutExpired) as exc:
        return dict(api=None,error=[str(exc)])
    if result.returncode:
        return dict(api=None, error=result.stderr.strip().splitlines()[-1:] or ["probe failed"])
    return dict(api=result.stdout.strip())


def inventory(root=None):
    # Installation discovery is never a site assignment, registration or grant.
    from . import standalone
    data = dict(enrollment="NOT_CHECKED",license="NOT_CHECKED",candidates=[])
    if sys.platform!="win32":
        return data
    try:
        install=standalone.discover(root)
        data["candidates"].append(dict(solver="comsol",route="java",root=str(install),
            version=".".join(map(str,standalone.version(install)))))
    except (OSError,ValueError,ImportError) as exc:
        data["java_error"]=str(exc)
    for code,version in (("252","25.2"),("242","24.2"),("231","23.1.0")):
        folder=os.getenv("AWP_ROOT"+code)
        if folder and Path(folder).is_absolute() and (Path(folder)/"fluent/ntbin/win64/fluent.exe").is_file():
            from .clinic_urf import PROFILES
            data["candidates"].append(dict(solver="fluent",root=folder,version=version,
                                            required_api=PROFILES[version][1]))
    if any(c["solver"]=="fluent" for c in data["candidates"]):
        data["isolated_worker"]=isolated_api()
    return data


def describe(root=None):
    host = socket.gethostname().upper()
    detail = dict(host=host, python=sys.executable, project=str(Path(__file__).resolve().parents[1]),
                  solve_requested=False, production="NOT_RUN", connection="NOT_RUN")
    if host == PC7:
        detail.update(route="pyfluent", version="24.2", api="0.43.0", build=10192,
                      ui="no_gui", cores=1)
    elif host == PC8:
        detail.update(route="journal", version="23.1.0", build=10208, cores=1,
                      command=[V231,"3ddp","-g","-t1","-wait","-i","connect.jou"])
    elif host == PC9:
        from .standalone import discover
        detail.update(route="java", version="6.3.0.290", root=None, cores=1)
        selected = root or os.getenv("COMSOL_ROOT")
        try:
            # The worker receives the absolute path selected by the supervisor.
            path = Path(selected).resolve() if selected else discover()
        except FileNotFoundError as error:
            detail.update(selection="NOT_FOUND", reason=str(error))
        else:
            detail.update(root=str(path), java=str(path/"java/win64/jre/bin/java.exe"),
                          classpath=["<classes>",str(path/"plugins/*")],
                          selection="EXPLICIT_ROOT" if root else
                                    "COMSOL_ROOT" if selected else "AUTO_DISCOVERED")
    else:
        detail.update(inventory(root))
        detail["route"] = "DISCOVERED" if detail["candidates"] else "UNMAPPED"
        detail["next_action"]="verify host enrollment and use managed_stdio workflow_run"
    return detail


def _journal_exit(text, vendor_closed=False):
    """Match one connection journal and its exit in the same ordered stream."""
    reading = short = stopped = False
    for line in map(str.strip, text.splitlines()):
        if line.startswith("Reading journal file "):
            if reading or not re.fullmatch(r"Reading journal file connect\.jou(?:\.\.\.)?", line):
                return False
            reading = True
        elif not reading:
            continue
        elif not short and re.fullmatch(r"(?:>\s*)?/exit\s+yes", line):
            return True
        elif line.startswith(">"):
            echo = re.fullmatch(r">\s*/exit(?:\s+(Auto-Transcript Stop Time:\s*\S.*))?", line)
            if short or not echo:
                return False
            short = True
            stopped = bool(echo[1])
        elif line.startswith("Auto-Transcript Stop Time"):
            if not short or not re.fullmatch(r"Auto-Transcript Stop Time:\s*\S.*", line):
                return False
            stopped = True
        elif line == "Automatic transcript closed.":
            return stopped
    return stopped and vendor_closed


def batch_version(log, *transcripts):
    """All observed headers must agree. Never assemble a version from separate runs."""
    parts = (log, *transcripts)
    headers = [(set(re.findall(r"\bFluent\s+(\d{4}\s+R\d+)\b", part, re.I)),
                set(re.findall(r"\bBuild Id:\s*(\d+)\b", part, re.I))) for part in parts]
    versions = {" ".join(v.upper().split()) for vs, _ in headers for v in vs}
    builds = {b for _, ids in headers for b in ids}
    closed = any(line.strip() == "Automatic transcript closed." for line in log.splitlines())
    # stdout can supply a header or final close only for its unique fresh transcript.
    def confirmed(i, part):
        own_version, own_build = headers[i]
        linked = i == 1 and len(transcripts) == 1
        if not ((own_version and own_build) or (linked and all(headers[0]))):
            return False
        return _journal_exit(part, linked and closed)

    if (versions != {"2023 R1"} or builds != {"10208"}
            or not any(confirmed(i, part) for i, part in enumerate(parts))):
        raise ValueError("unconfirmed v231 readback or journal exit")
    return "23.1.0 build 10208"


def entry():
    import traceback
    try:
        worker()
    except BaseException:
        with open("failure.log","w",encoding="utf8") as log:
            traceback.print_exc(file=log)
        raise


def worker():
    # Started by the local supervisor inside its own kill-on-close Job.
    from .channel import write
    folder = Path.cwd()
    route = describe(json.loads(Path("request.json").read_bytes()).get("root"))
    with (open("vendor.log","w",encoding="utf8",buffering=1) as log,
          redirect_stdout(log), redirect_stderr(log)):
        if route["route"] == "journal":
            Path("connect.jou").write_bytes(b"/exit yes\r\n")
            subprocess.run(route["command"], stdout=log, stderr=subprocess.STDOUT, check=True)
            # Fluent may echo the Journal only in its fresh native transcript.
            logs = [Path("vendor.log"), *folder.glob("*.trn")]
            version = batch_version(*(p.read_text(encoding="utf8", errors="replace") for p in logs))
        elif route["route"] == "pyfluent":
            import ansys.fluent.core as pf
            session = pf.launch_fluent(product_version="24.2", mode="solver", dimension=3,
                precision="double", processor_count=1, ui_mode="no_gui", cwd=str(folder),
                start_timeout=90, start_watchdog=False)
            try:
                version = str(session.get_fluent_version())
                route["observed_api"] = pf.__version__
            finally:
                session.exit()
            if not ("2024 R2" in version or "24.2" in version):
                raise ValueError("unexpected Fluent version")
        elif route["route"] == "java" and route["root"]:
            from scripts.check_comsol_java import compile_worker, java_environment, sources
            root = Path(route["root"]).resolve(strict=True)
            classes = folder/"classes"
            classes.mkdir()
            cmd = compile_worker(root, classes, sources())
            subprocess.run(cmd+["NativeComsol","connect"], env=java_environment(root,1),
                           stdout=log, stderr=subprocess.STDOUT, check=True)
            text = Path("vendor.log").read_text(encoding="utf8",errors="replace")
            match = re.search(r"(?m)^P2S_BUILD (.+)$",text)
            if not match:
                raise ValueError("no ModelUtil build readback")
            version = match[1]
        else:
            raise ValueError("no local vendor route")
    write("readback.json",dict(observed_version=version, observed_api=route.get("observed_api")))


def main(args):
    route = describe(args.root)
    if not args.open:
        print(json.dumps(route,indent=2))
        return 0
    if route["route"] in ("UNMAPPED","DISCOVERED") or (route["route"] == "java" and not route["root"]):
        print(json.dumps(route),file=sys.stderr)
        return 2
    from .windows_job import OwnedJob
    from .channel import write
    folder = Path(args.open).resolve()
    folder.mkdir(parents=True,exist_ok=False)
    if route["route"] != "java":
        route["root"] = str(Path(args.root).resolve()) if args.root else None
    write(folder/"request.json",route)
    flags = ["-I","-X","utf8"] if route["route"] == "java" else []
    cmd = [sys.executable,"-B",*flags,"-c",
           "import sys;sys.path[:]=[sys.argv[1]]+[p for p in sys.path if p];"
           "from server.vendor_connect import entry;entry()",
           route["project"]]
    job = OwnedJob(cmd,str(folder),before_create=lambda:None)
    try:
        deadline = time.monotonic()+180
        job.resume()
        while job.active() and time.monotonic()<deadline:
            time.sleep(.05)
        expired = bool(job.active())
        if expired:
            job.terminate()
            until = time.monotonic()+5
            while job.active() and time.monotonic()<until:
                time.sleep(.02)
        code = 124 if expired else job.exit_code()
        route.update(pid=job.pid,created_at=job.created_at,active_at_close=job.active(),exit_code=code,
                     connection="FAILED",clock="CONNECTION_ONLY")
    finally:
        job.close()
    if not code and not route["active_at_close"] and (folder/"readback.json").exists():
        route.update(json.loads((folder/"readback.json").read_bytes()),connection="READBACK_AND_EXIT")
    write(folder/"connection.json",route)
    print(json.dumps(route,indent=2))
    return 0 if route["connection"] == "READBACK_AND_EXIT" else (code or 1)

"""Single-machine research. Trusted case code only. No discovery of host plugins."""
import json
import os
from pathlib import Path
import sqlite3
import sys
import tempfile
import time
from contextlib import closing

from scripts.check_comsol_java import compile_worker, fingerprint, sources, tools
from .comsol_java import JavaWorker
from .standalone import (Job, discover, exclusive, managed, observe, owned, resources,
                         sha, version, wait_empty)


def recipe_files(path):
    files = sources()
    data = Path(path).read_bytes()
    if not data.strip() or data.split() == files["NativeRecipe.java"].split():
        raise ValueError("supply the actual reviewed case recipe, not the packaged example")
    files["NativeRecipe.java"] = data
    return files


class Budget:
    """One local, persistent count per paper. An uncertain release stays reserved."""
    def __init__(self, db, args):
        self.db = db
        self.paper = args.paper.strip().casefold()
        self.case = args.case.strip().casefold()
        self.initial = (args.limit,args.prior)
        if not self.paper or not self.case or not 0 <= args.prior < args.limit:
            raise ValueError("invalid identity or no remaining submissions")
        db.execute("CREATE TABLE IF NOT EXISTS budgets(paper TEXT PRIMARY KEY, cap INTEGER, prior INTEGER)")
        db.execute("""CREATE TABLE IF NOT EXISTS attempts(
                   paper TEXT, op TEXT, folder TEXT, digest TEXT, status TEXT,
                   PRIMARY KEY(paper,op))""")

    def check(self, folder=None, digest=None):
        with self.db as db:
            db.execute("BEGIN IMMEDIATE")
            row = db.execute("SELECT cap,prior FROM budgets WHERE paper=?", (self.paper,)).fetchone()
            if row and row != self.initial:
                raise ValueError("original paper budget or prior count changed")
            attempts = db.execute("SELECT op,status FROM attempts WHERE paper=?", (self.paper,)).fetchall()
            if any(status=="RESERVED" for _,status in attempts):
                raise ValueError("unresolved solve release, reconcile the original logs before retry")
            if any(op==self.case for op,_ in attempts):
                raise ValueError("duplicate operation")
            if self.initial[1]+len(attempts) >= self.initial[0]:
                raise ValueError("submission budget exhausted")
            if folder is not None:
                db.execute("INSERT OR IGNORE INTO budgets VALUES(?,?,?)",(self.paper,*self.initial))
                db.execute("INSERT INTO attempts VALUES(?,?,?,?,?)",
                           (self.paper,self.case,str(folder),digest,"RESERVED"))

    def returned(self):
        with self.db as db:
            if db.execute("UPDATE attempts SET status='RETURNED' WHERE paper=? AND op=? AND status='RESERVED'",
                          (self.paper,self.case)).rowcount != 1:
                raise RuntimeError("lost solve reservation")


class ResearchWorker(JavaWorker):
    """Reuse the official worker protocol with local ownership and deadline."""
    job = None
    stopped = False

    def prepare_held(self):
        self.recheck()
        super().prepare_held()

    def claim(self, phase):
        self.record(phase.upper())

    def now_ns(self):
        return time.monotonic_ns()

    def bind_child(self):
        import win32job as jobs
        self.job = Job(self.process)
        level = jobs.JobObjectExtendedLimitInformation
        info = jobs.QueryInformationJobObject(self.job.handle,level)
        info["BasicLimitInformation"]["LimitFlags"] |= jobs.JOB_OBJECT_LIMIT_JOB_MEMORY
        info["JobMemoryLimit"] = self.memory_limit
        jobs.SetInformationJobObject(self.job.handle,level,info)
        return True

    def stop(self):
        self.stopped = True
        if self.job and self.job.active():
            self.job.terminate()

    def recheck(self):
        if self.stopped or self.now_ns() >= self.scope["expires_ns"]:
            raise TimeoutError("local execution deadline reached")
        if self.phase != "returned":
            busy = resources(observe(),self.process.pid if self.process else None)
            if busy:
                raise PermissionError(busy)
        if self.stopped or self.now_ns() >= self.scope["expires_ns"]:
            raise TimeoutError("local execution deadline reached")

    def send(self, command):
        if command == "SOLVE":
            self.budget.check(self.folder, fingerprint(self.files))
            self.report["solver"] = "RELEASE_UNCONFIRMED"
            self.record("RESERVED")
        super().send(command)

    def finish(self):
        if self.deadline:
            self.deadline.cancel()
            self.deadline.join()
        try:
            if self.job:
                try:
                    if self.job.active():
                        self.job.terminate()
                    wait_empty(self.job)
                finally:
                    self.job.handle.Close()
            elif self.process and self.process.poll() is None:
                self.process.kill()
            if self.process:
                self.process.wait(timeout=10)
        finally:
            self.close_pipes()


def execute(args, root, files, folder, db, report, deadline):
    budget = Budget(db,args)
    budget.check()
    report["probe_pid"] = owned([sys.executable,"-I","-S","-c","input()"],folder,
                                os.environ,folder/"stop.log",10)
    scope = dict(operation_id=args.case,output_root=str(folder),expires_ns=deadline)
    worker = ResearchWorker(None,scope,folder.name,root,1,files,None)
    snapshot = observe()
    busy = resources(snapshot)
    if busy:
        raise PermissionError(busy)
    worker.memory_limit = snapshot["freeKiB"]*1024 - 2*1024**3
    report["job_memory_bytes"] = worker.memory_limit
    worker.report = report
    worker.budget = budget
    try:
        worker.prepare_held()
        worker.solve_once()
        report["solver"] = "SOLVE_RETURNED"
        budget.returned()
        worker.save_and_close()
        if worker.stopped or worker.now_ns() >= deadline:
            raise TimeoutError("local execution deadline reached")
        report["native_outputs"] = worker.result
    finally:
        report.update(phase=worker.phase,worker_folder=str(worker.folder) if worker.folder else None)
        worker.finish()


def run(args):
    if os.name != "nt" or not os.getenv("LOCALAPPDATA"):
        return dict(state="ERROR",solver="SOLVER_NOT_STARTED",error="Windows local application data required")
    base = Path(os.environ["LOCALAPPDATA"])/"Paper2Simu"/"research"
    base.mkdir(parents=True,exist_ok=True)
    folder = Path(tempfile.mkdtemp(dir=base)).resolve()
    report = dict(state="PREFLIGHT",solver="SOLVER_NOT_STARTED",scientific_status="NOT_RUN",
                  desktop_edit="NOT_RUN",paper=args.paper,operation=args.case,limit=args.limit,
                  prior=args.prior,seconds=args.seconds,folder=str(folder),started=time.time())

    def save():
        tmp = folder/"status.tmp"
        tmp.write_text(json.dumps(report,indent=2,allow_nan=False),encoding="utf8")
        tmp.replace(folder/"status.json")

    try:
        save()
        if args.seconds <= 0:
            raise ValueError("Windows and positive remaining time required")
        deadline = time.monotonic_ns()+args.seconds*10**9
        root = discover(args.root)
        files = recipe_files(args.recipe)
        report.update(root=str(root),version=version(root),source_sha256=fingerprint(files),
                      java_sha256=sha(tools(root)/"java.exe"),inventory=observe())
        if args.check_only:
            compile_worker(root,folder,files)
            report["state"]="CHECK_ONLY"
            return report
        if managed(os.environ):
            raise PermissionError("existing managed operation must retain its original route")
        busy = resources(report["inventory"])
        if busy:
            report["state"]=busy
            return report
        with exclusive(), closing(sqlite3.connect(base/"submissions.sqlite3")) as db:
            report["state"]="PREPARING"
            save()
            execute(args,root,files,folder,db,report,deadline)
            report["state"]="API_COMPLETE"
    except (Exception,KeyboardInterrupt) as exc:
        report.update(state="ERROR",error=f"{type(exc).__name__}: {exc}")
    finally:
        report["finished"]=time.time()
        save()
    return report

"""Ordinary local reproduction. One durable release per task/paper/case.

The CLI process owns the Windows Job. The external-to-solver watchdog never
needs a database handle, an Agent, a network service, or the worker's event loop.
"""
from contextlib import closing
import json
import os
from pathlib import Path
import shutil
import sqlite3
import tempfile
import threading
import time

from . import fluent_round as fr
from .local_workers import command
from .execution_continuity import BASELINE, STRICT

FOUR_HOURS_NS = 14400 * 10**9


def identity(row):
    def key(value):
        if not isinstance(value, str) or not value.strip():
            raise ValueError("missing case identity in selected task")
        return value.strip().casefold()

    paper = key(row.get("paper", "task"))
    case = key(row.get("case_id") or row.get("operation_id"))
    return paper, case, key(row.get("operation_id") or case)


def selected(path):
    """Use task data in the given order. Never enumerate models or infer a sweep."""
    doc = json.loads(path.read_text(encoding="utf-8-sig"))
    if not isinstance(doc, dict):
        raise ValueError("expected task or current_round handoff")
    rows = doc.get("cases", [doc])
    if not isinstance(rows, list) or not rows:
        raise ValueError("no selected cases")
    plans = []
    for entry in rows:
        if not isinstance(entry,dict) or not isinstance(entry.get("current_round",{}),dict):
            raise ValueError("expected case object")
        plan = {}
        for part in (doc, entry, entry.get("current_round", {})):
            if (part.get("mode", "ordinary") not in ("ordinary",BASELINE)
                    or part.get("execution_profile",BASELINE) != BASELINE
                    or part.get("strict") or part.get("managed") or part.get("resource_host")
                    or part.get("human_hold") or part.get("independent_veto")
                    or part.get("require_a04_gate")):
                raise ValueError("managed tasks retain their original route")
            if part.get("first_submit_ns") or part.get("submissions"):
                raise ValueError("previous submission supplied; use its existing record")
        if "paper" in doc:
            plan["paper"] = doc["paper"]
        plan.update(entry)
        current = plan.pop("current_round", {})
        if ("operation_id" in current and "operation_id" in plan
                and current["operation_id"] != plan["operation_id"]):
            raise ValueError("handoff operation mismatch")
        plan.update(current)
        plan.setdefault("paper", "task")
        _, case, _ = identity(plan)
        plan.setdefault("operation_id", case)
        plan.setdefault("solver", "comsol" if "recipe" in plan else "fluent")
        plans.append(plan)
    return plans


def stage(parent, folder, plan):
    from .windows_job import lock_input
    if "urf" in plan:
        from .clinic_urf import validate
        validate(dict(version=plan.get("version"),solver=plan["solver"],solve=False,urf=plan["urf"]))
    if plan["solver"] == "comsol":
        from .local_research import recipe_files
        source = parent / plan["recipe"]
        target = folder / "NativeRecipe.java"
        target.write_bytes(recipe_files(source)["NativeRecipe.java"])
    elif plan["solver"] == "fluent":
        from . import duct231
        from .vendor_connect import PC7, PC8
        import socket
        version = plan.get("version") or {PC7:"24.2", PC8:"23.1.0"}.get(socket.gethostname().upper())
        if version not in ("25.2", "24.2", "23.1", "23.1.0"):
            raise ValueError("expected a prepared Fluent 25.2, 24.2 or 23.1 case")
        plan["version"] = version
        if (plan.get("duct") is not None or plan.get("profile") is not None):
            if version in ("24.2","25.2") or plan.get("profile") != duct231.PROFILE:
                raise ValueError("duct profile mismatch")
            plan.setdefault("reports", duct231.REPORTS)
        source = (parent / plan["case"]).resolve(strict=True)
        plan["case"] = str(source)
        # The structural validator uses a round-one marker. Do not assert provenance
        # in the persisted receipt when a plain prepared case supplied none.
        plan.setdefault("round", 1)
        target = folder / "current.cas.h5"
        with lock_input(source):
            if "case_sha256" not in plan:
                plan["case_sha256"] = fr._hash(source)
            fr.validate_input({"origin":"NEW_FROM_PAPER", **plan})
            shutil.copyfile(source, target)
    else:
        raise ValueError("unknown local solver")
    digest = fr._hash(target)
    if digest != plan.get("case_sha256", digest):
        raise ValueError("staged input changed")
    plan["case_sha256"] = digest
    fr.publish(folder/"plan.json", plan)
    return digest


def snapshot(db, plan):
    paper, case, op = identity(plan)
    found = db.execute("SELECT data FROM cases WHERE paper=? AND (id=? OR op=?)",
                       (paper, case, op)).fetchall()
    if len(found) > 1:
        raise ValueError("case and operation identify different local records")
    if not found:
        return None
    previous = json.loads(found[0][0])
    if identity(previous) != (paper,case,op) or previous["solver"] != plan["solver"]:
        raise ValueError("case/operation mapping changed; retain original local identity")
    return previous


def replay_receipt(parent, plan, row):
    """Never launch twice or apply a completed result to changed inputs."""
    result = dict(row, reused=True, execution_performed=False)
    if row["state"]!="CLOSED":
        result.update(reconciliation="HOLD_RECONCILE",retry_authorized=False,
                      deadline_elapsed=time.time_ns()>=row["deadline_ns"] if row.get("deadline_ns") else None)
    if row["plan_sha256"] != fr.content_digest(plan):
        return dict(result, state="INPUT_CHANGED", previous_state=row["state"])
    if row["state"] == "CLOSED":
        path = parent / plan["recipe" if plan["solver"] == "comsol" else "case"]
        if not path.is_file() or fr._hash(path) != row["input_sha256"]:
            return dict(result, state="INPUT_CHANGED", previous_state=row["state"])
    return result


def store(db, plan, row):
    with db:
        db.execute("INSERT INTO cases VALUES(?,?,?,?) ON CONFLICT(paper,id) "
                   "DO UPDATE SET data=excluded.data", (*identity(plan), json.dumps(row, allow_nan=False)))


def claim(db, plan):
    from .windows_job import process_identity
    db.execute("BEGIN IMMEDIATE")
    previous = snapshot(db, plan)
    if previous:
        if (previous.get("first_submit_ns") or previous.get("submissions")!=0
            or previous.get("job_root_pid") or previous["state"] not in ("FAILED","PREPARING")):
            db.commit()
            return previous, False
        if (previous["state"]=="PREPARING" or previous.get("guard")
                or (previous.get("workflow_owner") and previous.get("launch_attempted") is not False)):
            db.commit()
            return previous, False
    pid = os.getpid()
    row = dict(operation_id=plan["operation_id"], case_id=plan.get("case_id",plan["operation_id"]),
               paper=plan["paper"], solver=plan["solver"], state="PREPARING",
               plan_sha256=fr.content_digest(plan),
               supervisor_pid=pid, supervisor_birth=process_identity(pid),
               submissions=0, scientific_status="NOT_RUN")
    store(db, plan, row)
    return row, True


class Watch:
    """An absolute deadline plus a monotonic ceiling, including save/reopen/exit."""
    def __init__(self, job, row):
        self.job, self.row = job, row
        self.done = threading.Event()
        self.thread = threading.Thread(target=self.watch, daemon=True)
        self.stopped = None

    def arm(self):
        now = time.time_ns()
        self.end = time.perf_counter_ns() + FOUR_HOURS_NS
        self.row.update(watch_end_tick=self.end,first_submit_ns=now, deadline_ns=now+FOUR_HOURS_NS,
                        state="SUBMITTED", submissions=1)
        self.thread.start()

    def remaining(self):
        return min(self.end-time.perf_counter_ns(), self.row["deadline_ns"]-time.time_ns())

    def watch(self):
        while not self.done.is_set():
            left = self.remaining()
            if left <= 0:
                elapsed_at_request = time.perf_counter_ns()
                self.stopped = time.time_ns()
                self.job.terminate()
                self.stop_observation = (elapsed_at_request, time.time_ns())
                return
            self.done.wait(min(.05,left/1e9))

    def close(self):
        self.done.set()
        if self.thread.ident is not None:
            self.thread.join()


def _receipt(path, row):
    """Retry a transient Windows share violation only on the same read."""
    return fr._read_receipt(path, row)


def phase(row,name):
    if row.get("workflow_owner") and row["solver"]=="comsol":
        row.setdefault("native_phases",[]).append(dict(stage=name,at_ns=time.time_ns()))


def build_observations(folder,row):
    """Progress log is diagnostic only. It never authorizes release or a retry."""
    try:
        for path in folder.glob("comsol-*/progress.log"):
            if path.resolve()!=path:
                continue
            with path.open("rb") as stream:
                stream.seek(max(0,path.stat().st_size-8192))
                tail=stream.read(8192).decode("utf8","ignore").lower()
            for stage,words in (("GEOMETRY_OBSERVED",("geometry","几何")),("MESH_OBSERVED",("mesh","网格"))):
                if any(word in tail for word in words) and not any(
                        e["stage"]==stage for e in row.get("native_phases",())):
                    phase(row,stage)
                    return True
    except OSError:
        pass
    return False


def supervise(job, folder, row, persist, *, watch_factory=Watch):
    from .clinic_guard import Guard
    from . import managed_job
    independent = row.get("workflow_owner") and row["solver"] == "comsol"
    watch = watch_factory(job, row)
    guard = None
    fresh = None
    try:
        if "revision_of" in row:
            guard=Guard(job,row,watch.end)
            phase(row,"GUARD_BOUND")
            persist()
        managed_job.check_open()
        job.resume()
        next_observation=0
        while True:
            managed_job.check_open()
            active = job.active()
            if not active:
                break
            if independent and row["state"]=="PREPARING" and time.monotonic()>=next_observation:
                next_observation=time.monotonic()+1
                if build_observations(folder,row):
                    persist()
            if guard and guard.p.poll() is not None:
                raise RuntimeError("independent guard stopped")
            if watch.stopped is not None:
                raise TimeoutError("local case deadline")
            if not row["submissions"] and (folder/"ready.json").exists():
                ready = _receipt(folder/"ready.json", row)
                members = job.member_pids()
                if ready["pid"] not in members or ready.get("java_pid",ready["pid"]) not in members:
                    raise ValueError("solver worker outside its local Job")
                from .clinic_approval import gate
                proof=gate()
                if proof:row["authorization_sha256"]=proof
                row["ready"] = ready
                phase(row,"WORKER_HELD")
                watch.arm()
                if guard is None:
                    guard=Guard(job,row,watch.end)
                    phase(row,"GUARD_BOUND")
                guard.verify()
                phase(row,"RELEASE_INTENT")
                persist()  # durable before SOLVE/iterate, never repeat an uncertain release
                if watch.remaining() <= 0:
                    raise TimeoutError("local case deadline")
                if proof:gate()
                guard.verify()
                if independent:
                    managed_job.arm(row, job, guard)
                if watch.remaining()<=0:raise TimeoutError("late release")
                managed_job.check_open()
                fr.publish(folder/"release.json", dict(operation_id=row["operation_id"],
                                                       deadline_ns=row["deadline_ns"]))
                row["release_published_ns"]=time.time_ns()
                if independent:
                    phase(row,"RELEASE_PUBLISHED")
                    persist()
            if row["submissions"] and "returned" not in row and (folder/"returned.json").exists():
                returned = _receipt(folder/"returned.json", row)
                row.update(returned=returned, state="SAVING")
                if returned.get("iteration_source") == "session-v1":
                    from .fluent_trace import bind
                    row["stream_binding"] = bind(row)
                phase(row,"SOLVE_RETURNED")
                persist()
                fr.publish(folder/"settled.json", {"recorded":True})
            if (independent and "returned" in row and "independent_pid" not in row
                    and (folder/"reader-ready.json").exists()):
                managed_job.admit_reader(row, folder, job, guard)
                phase(row,"READER_BOUND")
                persist()
            if (row["solver"] == "fluent" and "returned" in row and fresh is None
                    and (folder/"readback.json").exists()):
                fresh = fr.observe_reopen(job,folder,row["ready"]["pid"])
                fr.publish(folder/"observed.json", {"pid":fresh["pid"]})
            time.sleep(.01)
        row["exit_code"] = job.exit_code()
        if watch.stopped is not None or (row["submissions"] and watch.remaining() <= 0):
            raise TimeoutError("local case deadline")
        if row["exit_code"] or "returned" not in row:
            raise RuntimeError("worker incomplete; see the case folder")
        if row["solver"] == "fluent":
            saved = _receipt(folder/"saved.json", row)
            if fresh is None or saved != {n:fr._hash(folder/n) for n in ("result.cas.h5","result.dat.h5")}:
                raise ValueError("missing or changed native checkpoint")
            row.update(saved=saved, readback=fresh)
            if row.get("authorization_sha256"):
                count=row["returned"].get("iteration_delta")
                if (fresh.get("iteration_evidence")!="MEASURED_ZERO" or type(count) is not int
                        or count<=0 or fresh["iterations_before"]<count):
                    raise ValueError("HOLD_RECONCILE native iteration counter unavailable or inconsistent")
        else:
            from .comsol_java import read_results
            row["readback"] = read_results(Path(row["ready"]["folder"]))
            if "time_contract" in row or "transient" in row["returned"]:
                from .transient import check_final
                check_final(row,folder)
            if independent:
                row["independent_sha256"] = managed_job.verify_reader(row)
                phase(row,"INDEPENDENT_READBACK")
        if watch.remaining() <= 0:
            raise TimeoutError("local case deadline")
        row["state"] = "CLOSED"
    finally:
        watch.close()
        if watch.stopped is not None:
            row["stop_requested_ns"] = watch.stopped
            if hasattr(watch,"stop_observation"):
                tick, returned = watch.stop_observation
                row.update(stop_elapsed_delta_ns=tick-watch.end, terminate_returned_ns=returned,
                           stop_clock="UTC_DUE" if watch.stopped>=row["deadline_ns"] else "CLOCK_CONFLICT")
        if job.active():
            if guard and watch.remaining()<=guard.margin:
                row.setdefault("stop_requested_ns",time.time_ns())
            row["cleanup_reason"] = "deadline" if watch.stopped else "worker protocol cleanup"
            job.terminate()
        from .standalone import wait_empty
        wait_empty(job)
        if job.active()==0:
            row['empty_observed_ns'] = time.time_ns()
        row.update(active_at_close=job.active(), exit_code=job.exit_code())
        if row["active_at_close"]==0:
            phase(row,"JOB_EMPTY")
        if guard:
            try:guard.close()
            finally:
                if row.get("stop_requested_ns") and not job.active():
                    row["empty_observed_ns"]=time.time_ns()


def execute(db, parent, storage, plan):
    from .windows_job import OwnedJob
    if "transient" in plan:
        from .transient import contract
        contract(plan)
    row, new = claim(db, plan)
    if not new:
        return replay_receipt(parent,plan,row)
    try:
        folder = Path(tempfile.mkdtemp(dir=storage, prefix="run-")).resolve()
        row["folder"] = str(folder)
        if "transient" in plan:
            from .science_workflow import digest
            row["time_contract"]=digest(plan["transient"])
        row["input_sha256"] = stage(parent,folder,plan)
        from .science_workflow import digest
        pin = parent / ".paper2simu-science" / digest(list(identity(plan)[:2]))[:24] / "submitted.json"
        if pin.is_file():
            if "approval_key" in json.loads(pin.read_bytes()) and os.getenv("P2S_R4")!="1":
                raise ValueError("HOLD_APPROVAL R4 required")
            row["science_snapshot_sha256"] = fr._hash(pin)
        from .managed_job import binding
        scope = binding.get()
        if scope:
            scope.claim(row, plan, parent)
            row["launch_attempted"] = False
            if row["solver"]=="comsol":
                phase(row,"SUPERVISOR_BOUND")
                store(db,plan,row)
        mode = "independent" if scope and row["solver"] == "comsol" else "solve"
        cmd = command(mode)
        if scope:
            # A constructor failure need not mean CreateProcess never ran.
            row["launch_attempted"] = True
            if row["solver"]=="comsol":
                phase(row,"CREATE_INTENT")
                store(db,plan,row)
        job = OwnedJob(cmd, str(folder), before_create=lambda:None)
        try:
            row.update(job_root_pid=job.pid, job_created=job.created_at)
            phase(row,"JOB_CREATED")
            store(db,plan,row)
            supervise(job,folder,row,lambda:store(db,plan,row))
        finally:
            job.close()
    except Exception as exc:
        row["state"] = ("TIMEOUT" if row.get("stop_requested_ns") or
                        (row.get("deadline_ns") and time.time_ns() >= row["deadline_ns"])
                        else "FAILED")
        row["error"] = str(exc)
        if row.get("folder"):
            directory = Path(row["folder"])
            row["save_receipt_present"] = (directory/"saved.json").is_file()
            row["worker_logs"] = [str(p) for p in directory.glob("*-error.log")]
            if row.get("workflow_owner"):
                from .case_revision import _failure_evidence
                row["failure"] = _failure_evidence(row,exc)
            if (row["state"] == "FAILED" and row.get("active_at_close") == 0
                    and row.get("returned") and row.get("submissions") == 1):
                from .corrective import terminal_checkpoint
                try:
                    row["failed_checkpoint"] = terminal_checkpoint(directory, row)
                except (KeyError, TypeError, ValueError, OSError, RuntimeError) as error:
                    row["checkpoint_error"] = str(error)
    row["finished_ns"] = time.time_ns()
    from .clinic_reconcile import seal
    seal(row)
    store(db,plan,row)
    return row


def run(path, status=False):
    from .managed_job import binding
    owner = None if status else binding.get()
    if owner:
        owner.in_preflight = True
    env = os.environ
    # An inherited operator name alone does not assign this work to a site.
    if not status and (env.get("PAPER2SIMU_EXECUTION_PROFILE") == STRICT
                       or env.get("PAPER2SIMU_REQUIRE_A04_GATE") == "1"
                       or (env.get("PAPER2SIMU_COORDINATION_DB") and env.get("PAPER2SIMU_OPERATION_ID"))):
        raise ValueError("managed tasks retain their original route")
    path = Path(path).resolve(strict=True)
    if not status:
        from .fyp_managed import protect
        protect(path.parent)
    plans = selected(path)
    if not status:
        from .clinic_approval import gate
        gate(path)
        from .version_comparison import check_launch
        for item in plans:
            check_launch(path.parent, item)
    storage = path.parent / ".paper2simu-local"
    ledger = storage/"cases.sqlite3"
    if status and not ledger.exists():
        return [{"operation_id":p["operation_id"],"state":"NOT_STARTED"} for p in plans]
    if not status:
        storage.mkdir(exist_ok=True)
    with closing(sqlite3.connect(ledger.as_uri()+"?mode=ro" if status else str(ledger),
                                 uri=status,timeout=10)) as db:
        if status:
            rows = []
            for plan in plans:
                previous = snapshot(db,plan)
                if previous is None:
                    rows.append(dict(operation_id=plan["operation_id"],state="NOT_STARTED"))
                elif previous.get("first_submit_ns") or previous.get("job_root_pid") or previous["state"]=="PREPARING":
                    rows.append(replay_receipt(path.parent,plan,previous))
                else:
                    rows.append(previous)
            return rows
        db.execute("CREATE TABLE IF NOT EXISTS cases(paper TEXT,id TEXT,op TEXT,data TEXT,"
                   "PRIMARY KEY(paper,id), UNIQUE(paper,op))")
        if owner:
            owner.in_preflight = False
        return [execute(db,path.parent,storage,p) for p in plans]

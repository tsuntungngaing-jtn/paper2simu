"""Exercise the same Fluent worker in a distinct, disposable, supervised Job."""
import os
from pathlib import Path
import re
import socket
import time

from . import local_cases as lc
from .case_revision import RemainingWatch
from .improve_case import history
from .science_workflow import read
from .version_comparison import revision_owner


def iteration(text):
    body = text.partition("Hybrid initialization is done.")[2]
    rows = body.partition("continuity")[2]
    steps = re.findall(
        r"(?m)^[ \t]*(\d+)(?:[ \t]+\d+\.\d+e[+-]\d+){5,7}[ \t]+[0-9:]+[ \t]+\d+", rows)
    if steps[:2] == ["1", "2"]:
        return int(steps[-1])
    return None


def supported_route(route):
    from .vendor_connect import PC8
    if socket.gethostname().upper()==PC8:
        return route in ("23.1","23.1.0")
    return route in ("24.2","25.2")


def supervise(job, folder, fixture, base, limit, verify=None):
    clock={"deadline_ns":limit}
    if base.get("watch_end_tick") is not None:clock["watch_end_tick"]=base["watch_end_tick"]
    watch = RemainingWatch(job,clock)

    def check():
        from .managed_job import check_open
        check_open()
        if watch.stopped or watch.remaining() <= 0:
            raise TimeoutError("stop drill expired before confirmed stop")
        if not job.active() or (folder / "returned.json").exists():
            raise ValueError("fixture ended before the supervised stop")

    from .clinic_guard import Guard
    guard=None
    try:
        clock["folder"]=str(folder)
        guard=Guard(job,clock,watch.end)
        guard.verify()
        job.resume()
        while not (folder / "ready.json").exists():
            check()
            time.sleep(.05)
        ready = lc.fr._read_receipt(folder / "ready.json")
        route=read(Path(base["folder"])/"plan.json")["version"]
        from .clinic_urf import ALIASES, PROFILES
        labels=ALIASES.get(PROFILES.get(route,(None,))[0],set())
        if not supported_route(route) or ready["version"] not in labels | {"Ansys Fluent "+v for v in labels if " R" in v}:
            raise ValueError("stop worker version differs from original route")
        # A Windows venv launcher may have a different PID from its Python child.
        if ready["pid"] not in job.member_pids():
            raise ValueError("unexpected fixture worker")
        check()
        if verify:verify()
        guard.verify()
        lc.fr.publish(folder / "release.json", dict(operation_id=fixture, deadline_ns=limit))
        step = None
        while step is None:
            check()
            for path in folder.glob("*.trn"):
                try:
                    step = iteration(path.read_text(errors="replace"))
                except PermissionError:
                    continue
                if step:
                    break
            if not step:
                time.sleep(.05)
        members = list(job.member_pids())
        check()
        job.terminate()
        while job.active() and watch.remaining() > 0:
            time.sleep(.02)
        code, left = job.exit_code(), job.active()
        if (code != 124 or left != 0 or watch.stopped or watch.remaining() <= 0
                or (folder / "returned.json").exists()):
            raise ValueError("unconfirmed fixture stop")
        audit = {k: base[k] for k in (
            "paper", "case_id", "operation_id", "input_sha256", "deadline_ns",
            "first_submit_ns", "job_root_pid", "job_created")}
        audit.update(transport="pyfluent-ownedjob", route=route, solver="fluent",
                     host=socket.gethostname(), job_id=str(job.pid), exit_code=code,
                     active_at_close=left, independent=True, phase="iteration", iteration=step,
                     fixture_plan=fixture, fixture_created=job.created_at, fixture_limit_ns=limit,
                     members=members, transcript=path.name, transcript_sha=lc.fr._hash(path),
                     version=ready["version"], stopped_ns=time.time_ns())
        log = folder / "observed-stop.json"
        lc.fr.publish(log, audit)
        lc.fr.publish(folder / "stop.json", dict(audit, log=log.name, log_sha256=lc.fr._hash(log)))
    finally:
        watch.close()
        if job.active():job.terminate()
        if guard:guard.close()


def ensure(path):
    """Once per authorized local study. Revision admission independently validates the receipt."""
    path = Path(path).resolve(strict=True)
    doc = read(path)
    root = path.parent
    req = doc["revision"]
    env = os.environ
    if (req.get("authorized") is not True or req.get("stop_receipt") != "stop-drill/stop.json"
            or env.get("PAPER2SIMU_EXECUTION_PROFILE") == lc.STRICT
            or env.get("PAPER2SIMU_REQUIRE_A04_GATE") == "1"
            or (env.get("PAPER2SIMU_COORDINATION_DB") and env.get("PAPER2SIMU_OPERATION_ID"))):
        raise ValueError("expected an authorized ordinary study")
    plan_path = (root / doc["plan"]).resolve(strict=True)
    plan, = lc.selected(plan_path)
    if (plan_path.parent != root or lc.identity(plan) != lc.identity(doc)
            or plan["solver"] != "fluent" or not supported_route(plan.get("version"))):
        raise ValueError("expected matching local Fluent study")
    with revision_owner(root, plan, True):
        folder = root / "stop-drill"
        if (folder / "stop.json").is_file():
            return
        base, children = history(root, plan)
        from .managed_job import check_drill
        check_drill(path, base)
        if (not base or base["state"] != "CLOSED" or base["submissions"] != 1
                or base["active_at_close"] != 0 or base["exit_code"] != 0 or children
                or base["plan_sha256"] != lc.fr.content_digest(plan)
                or base["deadline_ns"] - base["first_submit_ns"] != lc.FOUR_HOURS_NS):
            raise ValueError("no matching clean study baseline")
        limit = min(time.time_ns() + 120 * 10**9, base["deadline_ns"])
        if time.time_ns() >= limit:
            raise TimeoutError("original study expired")
        from . import uncertainty_plan as r4,clinic_approval as approvals
        verify=None
        if r4.enabled() or base.get("authorization_sha256"):
            from .science_workflow import digest
            approval_dir=root/".paper2simu-science"/digest(list(lc.identity(plan)[:2]))[:24]
            pin=approval_dir/"submitted.json"
            original=read(pin)
            if not r4.enabled() or not original.get("approval_key") or approvals.sha(path)!=original.get("approved_task_sha256"):
                raise ValueError("HOLD_APPROVAL signed baseline needed")
            research=read(approval_dir/("r4-"+original["approval_key"]+".json"))
            def signed():
                return approvals.authorize(path,approval_dir,research,"STOP_DRILL",root/plan["case"],plan_path,
                    dict(input=base["input_sha256"],deadline=base["deadline_ns"],snapshot=approvals.sha(pin)))
            proof=signed()
            def verify():
                if signed()!=proof:raise ValueError("HOLD_APPROVAL stop drill changed")
        folder.mkdir()
        fixture = "fixture-stop-" + str(time.time_ns())
        if lc.stage(root, folder, dict(plan, operation_id=fixture)) != base["input_sha256"]:
            raise ValueError("fixture does not match parent input")
        from .windows_job import OwnedJob
        job = OwnedJob(lc.command("solve"), str(folder), before_create=lambda: None)
        try:
            supervise(job, folder, fixture, base, limit, verify)
        finally:
            job.close()

"""Ordinary COMSOL study: observe a disposable transient Job on the parent route."""
import hashlib
import os
from pathlib import Path
import re
import socket
import time
import uuid

from . import managed_job
from . import local_cases as lc
from .case_revision import RemainingWatch
from .improve_case import history
from .science_workflow import read
from .version_comparison import revision_owner

KEYS = ("paper", "case_id", "operation_id", "input_sha256", "deadline_ns",
        "first_submit_ns", "job_root_pid", "job_created")


def _fixture():
    # Reuse only the packaged, non-paper rectangle. No input from the task recipe.
    src = (Path(__file__).parents[1]/"scripts/NativeRecipe.java").read_text(encoding="utf8")
    return src[:src.index("        c.physics().create")] + """
        c.physics().create("c","CoefficientFormPDE","geom1");
        var eq=c.physics("c").feature("cfeq1");
        eq.set("da","1"); eq.set("f","sin(1000*t)+u*u/(1+u*u)");
        eq.set("c","0.01");
        c.mesh().create("mesh1");var mesh=c.mesh("mesh1");
        mesh.create("tri","FreeTri");mesh.autoMeshSize(2);mesh.run();
        m.study().create(STUDY);
        m.study(STUDY).create("stat","Transient");
        m.study(STUDY).feature("stat").set("tlist","range(0,0.001,10)");
    }
    static void verifyTree(Model m) {m.component("comp1").physics("c").feature("cfeq1");}
    """ + src[src.index("    static void results"):]


class _FixtureWatch(RemainingWatch):
    """The outer clock covers preparation too. Shorten this test clock only."""
    def arm(self):
        row = self.row
        members = list(self.job.member_pids())
        if (not row["operation_id"].startswith("test-only-")
                or row["ready"]["java_pid"] not in members or self.remaining() <= 14*10**9):
            raise ValueError("insufficient time or unowned test")
        row["members"] = members
        row["deadline_ns"] = min(row["deadline_ns"], time.time_ns()+14*10**9)
        self.end = min(self.end, time.perf_counter_ns()+14*10**9)
        super().arm()


def _observe(folder, row):
    ready = row["ready"]
    directory = Path(ready["folder"]).resolve(strict=True)
    guard=row.get("guard",{})
    receipt=guard.get("receipt",{})
    cutoff=row["deadline_ns"]
    if guard.get("state")=="DEADLINE":
        if (receipt.get("reason")!="DEADLINE" or receipt.get("terminated") is not True
                or guard["job_root_pid"]!=row["job_root_pid"]
                or receipt["request_ns"]!=row["stop_requested_ns"]
                or guard["deadline_ns"]!=cutoff or not 0<=guard["margin_ns"]<=2*10**9
                or any(receipt[k]!=guard[k] for k in ("token","pid","deadline_ns","end_tick","margin_ns"))
                or read(folder/("guard-"+guard["token"]+".json"))!=receipt):
            raise ValueError("unverified guard stop")
        cutoff-=guard["margin_ns"]
    elif guard and guard.get("state")!="DISARMED":
        raise ValueError("unexpected stop cause")
    if (directory.parent != folder or row["submissions"] != 1
            or row.get("exit_code") != 124 or row.get("active_at_close") != 0
            or row.get("stop_requested_ns", 0) < cutoff
            or ready["java_pid"] not in row["members"] or ready["pid"] not in row["members"]
            or (folder/"returned.json").exists() or "returned" in row):
        raise ValueError("unconfirmed Java stop")
    path = directory/"progress.log"
    if path.is_symlink():
        raise ValueError("indirect progress")
    data = path.read_bytes()
    steps = re.findall(rb"(?m)^[ \t]*(\d+)[ \t]+[.\dEe+-]+[ \t]+[.\dEe+-]+[ \t]+\d+", data)
    if len(steps)<2 or not 0 < int(steps[0]) < int(steps[-1]):
        raise ValueError("no advancing native transient steps")
    return int(steps[-1]), hashlib.sha256(data).hexdigest()


def _approval(path,source,plan,base,recovery):
    from . import clinic_approval as approvals, uncertainty_plan as r4
    fixture = _fixture()
    root=path.parent
    if r4.enabled() or base.get("authorization_sha256"):
        from .science_workflow import digest
        directory = root/".paper2simu-science"/digest(list(lc.identity(plan)[:2]))[:24]
        pin = directory/"submitted.json"
        original = read(pin)
        if (not r4.enabled() or not original.get("approval_key")
                or approvals.sha(path) != original.get("approved_task_sha256")
                or approvals.sha(pin) != base.get("science_snapshot_sha256")):
            raise ValueError("HOLD_APPROVAL signed baseline needed")
        research = read(directory/("r4-"+original["approval_key"]+".json"))
        def signed():
            return approvals.authorize(path,directory,research,"STOP_DRILL",root/plan["recipe"],source,
                dict(input=base["input_sha256"],deadline=base["deadline_ns"],snapshot=approvals.sha(pin),
                     fixture_sha256=hashlib.sha256(fixture.encode()).hexdigest(),
                     **({"recovery_clock":recovery} if recovery else {})))
        return signed
    return None


def ensure(path):
    path = Path(path).resolve(strict=True)
    root = path.parent
    doc = read(path)
    req = doc["revision"]
    env = os.environ
    if (req.get("authorized") is not True or req.get("stop_receipt") != "stop-drill/stop.json"
            or env.get("PAPER2SIMU_EXECUTION_PROFILE") == lc.STRICT
            or env.get("PAPER2SIMU_REQUIRE_A04_GATE") == "1"
            or (env.get("PAPER2SIMU_COORDINATION_DB") and env.get("PAPER2SIMU_OPERATION_ID"))):
        raise ValueError("expected an authorized ordinary study")
    source = (root/doc["plan"]).resolve(strict=True)
    plan, = lc.selected(source)
    if source.parent != root or lc.identity(plan) != lc.identity(doc) or plan["solver"] != "comsol":
        raise ValueError("expected matching COMSOL study")
    with revision_owner(root, plan, True):
        if managed_job.stop_path(root,req["stop_receipt"]).is_file():
            return  # case_revision.request independently validates at each submission
        base, children = history(root, plan)
        from .managed_job import check_drill
        check_drill(path, base)
        recovery=managed_job.recovery()
        if recovery:
            for child in children:
                managed_job.binding.get().check(child,base)
        if (not base or base["state"]!="CLOSED" or base["submissions"] != 1 or (children and not recovery)
                or base["active_at_close"] != 0 or base["exit_code"] != 0
                or base["plan_sha256"] != lc.fr.content_digest(plan)
                or base["input_sha256"] != lc.fr._hash(root/plan["recipe"])
                or base["deadline_ns"]-base["first_submit_ns"] != lc.FOUR_HOURS_NS):
            raise ValueError("no matching clean Java baseline")
        limit = min(time.time_ns()+120*10**9, base["deadline_ns"])
        if limit-time.time_ns() <= 14*10**9:
            raise TimeoutError("insufficient remaining study time")
        from .windows_job import OwnedJob
        parent = {k:base[k] for k in KEYS}
        folder = managed_job.stop_path(root,req["stop_receipt"]).parent
        if recovery:
            parent["recovery_clock"]=recovery
        from contextlib import nullcontext
        permit=nullcontext()
        fixture = _fixture()
        signed=_approval(path,source,plan,base,recovery)
        if signed:
            from . import clinic_approval as approvals
            permit=approvals.permit(source,signed(),signed)
        folder.mkdir()
        tag = "test-only-"+uuid.uuid4().hex
        lc.fr.publish(folder/"parent.json", dict(parent, fixture=tag, started=time.time_ns()))
        (folder/"fixture.java").write_text(fixture,newline="", encoding="utf8")
        test = dict(solver="comsol", paper="fixture-only", case_id=tag, operation_id=tag,
                    recipe="fixture.java", root=plan.get("root"))
        stamp = lc.stage(folder, folder, test)
        if stamp != hashlib.sha256(fixture.encode()).hexdigest():
            raise ValueError("changed Java stop fixture")
        row = dict(operation_id=tag, solver="comsol", case_sha256=stamp, folder=str(folder),
                   submissions=0, deadline_ns=limit)
        if "watch_end_tick" in base:
            row["watch_end_tick"] = managed_job.ceiling(base)
        job = OwnedJob(lc.command("solve"), str(folder), before_create=lambda:None)
        try:
            row.update(job_root_pid=job.pid, job_created=job.created_at)
            try:
                with permit:
                    lc.supervise(job, folder, row, lambda:None, watch_factory=_FixtureWatch)
            except TimeoutError as exc:
                if not row.get("stop_requested_ns") or not row.get("submissions"):
                    raise ValueError("no independent iteration stop") from exc
        finally:
            job.close()
            lc.fr.publish(folder/"capability.json",row)
        step, digest = _observe(folder,row)
        if time.time_ns() >= parent["deadline_ns"]:
            raise TimeoutError("original study expired")
        audit = dict(parent, solver="comsol", transport="java-ownedjob", host=socket.gethostname(),
                     route=plan.get("version") or plan.get("root") or "comsol-standalone-default",
                     job_id=tag, iteration=step, phase="iteration", independent=True,
                     progress_sha256=digest, exit_code=row["exit_code"],
                     active_at_close=row["active_at_close"], fixture=row)
        log = folder/"observed-stop.json"
        lc.fr.publish(log,audit)
        lc.fr.publish(folder/"stop.json",dict(audit,log=log.name,log_sha256=lc.fr._hash(log)))

def verify_recovery_stop(ref,proof,base):
    """Only an observed, current-boot drill can precede a recovered revision."""
    clock=managed_job.recovery()
    folder=ref.parent
    row=read(folder/"capability.json")
    start=read(folder/"parent.json")
    owner=managed_job.binding.get()
    source=owner.root/read(owner.task)["plan"]
    signed=_approval(owner.task,source,owner.plan,base,clock)
    if signed and signed()!=row.get("authorization_sha256"):
        raise ValueError("changed stop authorization")
    stamp=hashlib.sha256(_fixture().encode()).hexdigest()
    if (row["case_sha256"]!=stamp or not all(lc.fr._hash(folder/name)==stamp
            for name in ("fixture.java","NativeRecipe.java"))
            or read(folder/"ready.json")!=row["ready"]
            or read(folder/"release.json")!=dict(operation_id=row["operation_id"],deadline_ns=row["deadline_ns"])):
        raise ValueError("changed drill evidence")
    expected=dict({key:base[key] for key in KEYS},recovery_clock=clock)
    if (not clock or ref.resolve()!=ref or proof.get("recovery_clock")!=clock
            or start!=dict(expected,fixture=proof["job_id"],started=start["started"])
            or not clock["utc_ns"]<=start["started"]<=row["release_published_ns"]<=row["stop_requested_ns"]<clock["deadline_ns"]
            or row["operation_id"]!=proof["job_id"] or row["folder"]!=str(folder)
            or row["watch_end_tick"]!=clock["end_tick"] or row!=proof["fixture"]
            or row["guard"]["state"]!="DEADLINE" or row["guard"]["end_tick"]>clock["end_tick"]
            or read(folder/"observed-stop.json")!={k:v for k,v in proof.items() if k not in ("log","log_sha256")}
            or _observe(folder,row)!=(proof["iteration"],proof["progress_sha256"])):
        raise ValueError("unverified reboot stop")

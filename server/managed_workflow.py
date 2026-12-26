"""Opt-in stdio host for one enrolled ordinary workflow. No caller-supplied files or commands."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack, contextmanager
import os
from pathlib import Path
import socket
import threading
import time

from . import campaign, clinic_reconcile, local_cases as lc, managed_job, standalone
from . import science_workflow as wf, trial_policy, uncertainty_plan
from . import workflow_progress as progress
from .clinic_approval import sha
from .managed_job import require
from .windows_job import lock_input


def account():
    import win32api, win32con, win32security as sec
    token = sec.OpenProcessToken(win32api.GetCurrentProcess(), win32con.TOKEN_QUERY)
    try:
        return sec.ConvertSidToStringSid(sec.GetTokenInformation(token, sec.TokenUser)[0])
    finally:
        token.Close()


def boot_marker():
    """Local kernel startup event only. Do not persist raw event XML or host names."""
    import xml.etree.ElementTree as ET
    try:
        from .historical_evidence import _boot_time
        import win32evtlog as events
        query=events.EvtQuery("System",events.EvtQueryChannelPath | events.EvtQueryReverseDirection,
            "*[System[Provider[@Name='Microsoft-Windows-Kernel-General'] and EventID=12]]")
        event,=events.EvtNext(query,1)
        system=ET.fromstring(events.EvtRender(event,events.EvtRenderEventXml)).find("{*}System")
        stamp=system.find("{*}TimeCreated").attrib["SystemTime"]
        record=int(system.findtext("{*}EventRecordID"))
        started=int(_boot_time(stamp)*10**9)
        require(record>0 and 0<started<=time.time_ns(),"INVALID_BOOT_EVENT")
        return dict(record=record,started_ns=started)
    except Exception as exc:
        raise ValueError("BOOT_EVIDENCE_UNAVAILABLE") from exc


def check_generation(row, marker):
    # Older sealed records have only a clock pair. A later boot or an impossible
    # first monotonic sample vetoes them without rewriting historical evidence.
    first=row["first_submit_ns"]
    require(marker["started_ns"]<=first and row.get("workflow_boot",marker)==marker,
            "BOOT_CHANGED")
    require(time.time_ns()>=first and
            time.perf_counter_ns()>=row["watch_end_tick"]-lc.FOUR_HOURS_NS,
            "CLOCK_DISCONTINUITY")


def uptime_ns():
    import ctypes
    read=ctypes.WinDLL("kernel32").GetTickCount64
    read.restype=ctypes.c_ulonglong
    return read()*1_000_000


def reconcile_boot(owner, rows):
    """Called under exclusive ownership after every parent/child receipt has passed audit."""
    base=rows[0]
    boot=owner.boot
    start=boot["started_ns"]
    if start<=base["first_submit_ns"]:
        for row in rows:
            check_generation(row,boot)
        return
    require(base["solver"]=="comsol","BOOT_CHANGED")
    require(base["finished_ns"]<start and start<=time.time_ns(),"BOOT_OVERLAPS_JOB")
    require(not base.get("workflow_boot") or base["workflow_boot"]["started_ns"]<=base["first_submit_ns"],
            "INVALID_PARENT_BOOT")
    path=owner.folder/("clock-"+wf.digest(boot)+".json")
    require(path.resolve()==path,"UNSAFE_CLOCK_PATH")
    scope=dict(boot=boot,parent=base["terminal_sha256"],owner=owner.key,
               deadline_ns=base["deadline_ns"])
    tick=time.perf_counter_ns()
    now=time.time_ns()
    # Startup is logged after kernel start. This conservative bound can only shorten a trial.
    elapsed=uptime_ns()
    require(start<=now and elapsed>=0,"CLOCK_DISCONTINUITY")
    if max(now,start+elapsed)>=scope["deadline_ns"]:
        raise TimeoutError("EXPIRED")
    if path.exists():
        record=wf.read(path)
    else:
        from .revision_assets import immutable
        record=dict(scope,utc_ns=now,tick=tick,uptime=elapsed,end_tick=tick+scope["deadline_ns"]-max(now,start+elapsed))
        immutable(path,wf.encode(record).encode())
    require(record==dict(scope,utc_ns=record["utc_ns"],tick=record["tick"],
                         uptime=record["uptime"],end_tick=record["tick"]+scope["deadline_ns"]-max(record["utc_ns"],start+record["uptime"]))
            and start<=record["utc_ns"]<=now and 0<record["tick"]<=tick and 0<=record["uptime"]<=elapsed,
            "CHANGED_RECOVERY_CLOCK")
    for row in rows[1:]:
        if row["finished_ns"]<start:
            require(row.get("workflow_boot")!=boot,"CLOCK_DISCONTINUITY")
        else:
            require(row["revision_submit_ns"]>=start and row.get("workflow_boot")==boot
                    and row.get("recovery_clock")==record,"UNBOUND_RECOVERED_JOB")
    owner.recovery=record


def audit(row, root):
    folder = Path(row["folder"]).resolve(strict=True)
    require(folder.parent == root / ".paper2simu-local" and row.get("terminal_sha256")
            and row["state"] == "CLOSED" and row["exit_code"] == row["active_at_close"] == 0,
            "RECONCILE_ONLY")
    sealed = wf.read(folder / "terminal-c2.json")
    require(sha(folder / "terminal-c2.json") == row["terminal_sha256"] and
            row.get("workflow_boot")==sealed.get("workflow_boot") and
            row.get("recovery_clock")==sealed.get("recovery_clock") and
            sealed == {k:v for k,v in row.items() if k != "terminal_sha256"}, "CHANGED_TERMINAL")
    result = clinic_reconcile.inspect_pair_member(row, folder)
    if row["solver"] == "comsol":
        require(result["classification"] == "JAVA_PAIR_REVIEW"
                and managed_job.verify_reader(row) == row["independent_sha256"]
                and wf.read(folder/"reader-member.json") == wf.read(folder/"reader-ready.json")
                == dict(pid=row["independent_pid"]), "UNVERIFIED_JAVA_REOPEN")
    else:
        require(result["classification"] == "MATCHED_RECEIPTS",
                result.get("reason", "UNVERIFIED_FLUENT"))


class Enrollment:
    def __init__(self, cfg, key, root, task, plan):
        self.cfg, self.key, self.root = cfg, key, root
        self.task, self.plan = task, plan
        self.identity = lc.identity(plan)
        self.folder = root/".paper2simu-science"/wf.digest(list(self.identity[:2]))[:24]
        self.parent = None
        self.boot = None
        self.recovery = None

    def check(self, row, base):
        self.check_binding(row,base)
        audit(row,self.root)

    def check_binding(self, row, base):
        require(lc.identity(row) == self.identity and row["solver"] == self.plan["solver"]
                and row["first_submit_ns"] == base["first_submit_ns"]
                and row["deadline_ns"] == base["deadline_ns"]
                and row["watch_end_tick"] == (row["recovery_clock"]["end_tick"]
                    if row is not base and row.get("recovery_clock") else base["watch_end_tick"])
                and row["deadline_ns"]-row["first_submit_ns"] == lc.FOUR_HOURS_NS,
                "CHANGED_IDENTITY_OR_CLOCK")
        if row is base:
            require(row["plan_sha256"] == lc.fr.content_digest(self.plan)
                    and row["input_sha256"] == self.asset_hash
                    and row["science_snapshot_sha256"] == sha(self.folder/"submitted.json"),
                    "CHANGED_PARENT")
            if self.cfg["action"] == "RESUME_ONLY":
                require(row["terminal_sha256"] == self.cfg["parent_terminal_sha256"]
                        and row.get("s09_profile") == self.legacy, "WRONG_ORIGINAL_OWNER")
            else:
                require(row.get("workflow_owner") == self.key, "WRONG_ORIGINAL_OWNER")
        else:
            require(row["workflow_owner"] == self.key and row["revision_of"] == base["input_sha256"]
                    and row["evidence"]["parent_job"] == [base["job_root_pid"],base["job_created"]],
                    "WRONG_REVISION_PARENT")

    def claim(self, row, plan, parent, *, base=None, history=()):
        # Called again inside the original revision transaction before any worker launch.
        require(parent == self.root and lc.identity(plan) == self.identity
                and self.cfg["sid"] == account() and plan["solver"] == self.plan["solver"],
                "WRONG_EXECUTOR_OR_CASE")
        if base is None:
            require(self.cfg["action"] == "RUN_AND_REVIEW" and self.parent is None
                    and row["input_sha256"] == self.asset_hash
                    and row["plan_sha256"] == lc.fr.content_digest(self.plan)
                    and row.get("science_snapshot_sha256"), "NOT_A_NEW_BASELINE")
        else:
            require(self.parent == base["terminal_sha256"] and not expired(base), "EXPIRED_OR_CHANGED")
            self.check(base,base)
            for child in history:
                self.check(child,base)
        if base is not None:
            require(self.boot is not None,"BOOT_EVIDENCE_UNAVAILABLE")
            if self.recovery:
                require(row["watch_end_tick"]==managed_job.ceiling(base),"CHANGED_RECOVERY_CLOCK")
                row["recovery_clock"]=self.recovery
            else:
                check_generation(base,self.boot)
        if self.boot is not None:
            row["workflow_boot"]=self.boot
        row["workflow_owner"] = self.key
        self.current_row=row


def expired(row):
    return time.time_ns() >= row["deadline_ns"] or time.perf_counter_ns() >= managed_job.ceiling(row)


@contextmanager
def enrolled(file, key, operation):
    with ExitStack() as locks:
        def pin(path, expected):
            require(path.resolve(strict=True)==path and path.is_file(), "UNSAFE_PATH")
            locks.enter_context(lock_input(path))
            require(sha(path)==expected, "CHANGED_INPUT")

        require(not standalone.managed(os.environ), "ORIGINAL_ROUTE_REQUIRED")
        pin(file,key)
        cfg=wf.read(file)
        require(cfg["host"].casefold()==socket.gethostname().casefold() and cfg["sid"]==account()
                and cfg["operation_id"]==operation and cfg["action"] in ("RUN_AND_REVIEW","RESUME_ONLY")
                and cfg["r4"] is uncertainty_plan.enabled(), "WRONG_SCOPE")
        root=Path(cfg["root"])
        require(root.is_absolute() and root.resolve(strict=True)==root and root.drive.endswith(":")
                and not file.is_relative_to(root), "WRONG_ROOT")
        from .fyp_managed import register
        if "fyp_sha256" in cfg or register(root).exists():
            pin(register(root),cfg["fyp_sha256"])
        files={}
        for name, stamp in cfg["artifacts"].items():
            path=root/name
            require(not Path(name).anchor and ".." not in Path(name).parts
                    and path not in files and path.is_relative_to(root), "ARTIFACT_PATH")
            pin(path,stamp)
            files[path]=stamp
        task=root/cfg["task"]
        require(task in files and task.parent==root, "UNBOUND_TASK")
        if "comparison_fyp_sha256" in cfg:
            require("fyp_sha256" not in cfg and cfg["action"]=="RUN_AND_REVIEW"
                    and files[root/"fyp.json"]==cfg["comparison_fyp_sha256"], "UNBOUND_COMPARISON")
        doc=wf.read(task)
        plan_path=root/doc["plan"]
        require(plan_path in files and plan_path.parent==root and not doc.get("environment_block")
                and not doc.get("tasks") and not doc.get("revision",{}).get("input_sha256"),
                "UNBOUND_PLAN")
        if doc.get("revision",{}).get("stop_receipt"):
            proof=root/doc["revision"]["stop_receipt"]
            require(proof.resolve().is_relative_to(root), "UNSAFE_STOP_PATH")
        lc.selected(task)
        plan,=lc.selected(plan_path)
        require(("experiment_id" in plan)==("comparison_fyp_sha256" in cfg), "WRONG_COMPARISON_ROUTE")
        owner=Enrollment(cfg,key,root,task,plan)
        owner.profile=file
        require(owner.identity==lc.identity(doc)==lc.identity(cfg) and plan["solver"] in ("comsol","fluent"),
                "IDENTITY")
        asset=root/plan["recipe" if plan["solver"]=="comsol" else "case"]
        owner.asset_hash=files[asset]
        for field in ("paper_file","template","calibration_plan"):
            if doc.get(field):
                require(root/doc[field] in files, "UNBOUND_SOURCE")
        build=owner.folder/"build.json"
        require(build in files, "BUILD_REQUIRED")
        record=wf.read(build)
        require(record["asset_sha256"]==owner.asset_hash and record["operation"]==owner.identity[2]
                and record["plan"]==str(plan_path) and owner.folder/record["artifact"] in files,
                "CHANGED_BUILD")
        if trial_policy.enabled(doc):
            require(record["trial_policy_sha256"]==wf.digest(doc["improvement"]),"CHANGED_POLICY")
        if "paired_nu" in doc:
            require(root/"nu-setup.json" in files, "UNBOUND_SETUP")
        if plan["solver"]=="comsol":
            install=standalone.discover(plan.get("root"))
            require(str(install)==cfg["solver_root"] and list(standalone.version(install))==cfg["version"],
                    "CHANGED_INSTALLATION")
        else:
            require(plan["version"]==cfg["version"], "CHANGED_ROUTE")
        if cfg["action"]=="RESUME_ONLY":
            prior=Path(cfg["original_enrollment"])
            owner.legacy=cfg["original_sha256"]
            pin(prior,owner.legacy)
            original=wf.read(prior)
            require(all(original[k]==cfg[k] for k in ("sid","host","root","operation_id","task"))
                    and lc.identity(original)==owner.identity and original["approved_action"]=="S09_ONLY"
                    and original["comsol_root"]==cfg["solver_root"], "CHANGED_ORIGINAL_SCOPE")
            for name,stamp in {**original["artifacts"],**original.get("additional_pins",{})}.items():
                require(files.get(root/name)==stamp,"CHANGED_ORIGINAL_INPUT")
            for name,stamp in original["base_artifacts"].items():
                require(not Path(name).anchor and ".." not in Path(name).parts, "BASE_PATH")
                pin(Path(original["base_root"])/name,stamp)
        yield owner


def settle_deadline(row):
    """The existing Guard drains the Job just before UTC expiry. Never advance the clock."""
    guard=row.get("guard") or {}
    proof=guard.get("receipt") or {}
    margin=guard.get("margin_ns")
    if (row.get("state")=="TIMEOUT" and row.get("exit_code")==124 and row.get("active_at_close")==0
            and proof.get("reason")==guard.get("state")=="DEADLINE" and proof.get("terminated") is True
            and guard.get("deadline_ns")==proof.get("deadline_ns")==row["deadline_ns"]
            and type(margin) is int and 0<margin<=2_000_000_000 and proof.get("margin_ns")==margin):
        left=row["deadline_ns"]-time.time_ns()
        if 0<left<=margin:
            # Only wait out the Guard's own cleanup margin. The original
            # terminal verifier still checks the real UTC clock and receipts.
            time.sleep(left/1e9)


def run(owner):
    owner.in_preflight=True
    task=owner.task
    doc=wf.read(task)
    rows=campaign.ledger_rows(task)
    if len(rows)==1 and progress.unreleased(owner,rows[0]):
        rows=[]
    if rows:
        for row in rows:
            if row is rows[-1] and row["state"] in ("FAILED","TIMEOUT"):
                if not row.get("submissions"):
                    return dict(state="HOLD_RECONCILE",reason=row.get("error") or "UNCONFIRMED_RELEASE")
                owner.check_binding(row,rows[0])
                settle_deadline(row)
                if time.time_ns()>=rows[0]["deadline_ns"]:
                    from .fyp_legacy import terminal
                    terminal(row,owner.root/".paper2simu-local",None,time.time_ns(),managed_failure=True)
                    if len(rows)>1 and row["state"]=="TIMEOUT":
                        from .next_review import expired_revision
                        return dict(state="EXPIRED_UNMET",deadline_ns=row["deadline_ns"],
                                    correction=expired_revision(task,rows))
                    return dict(state="EXPIRED_UNMET",deadline_ns=row["deadline_ns"])
                return dict(state="HOLD_RECONCILE",reason=row.get("error") or row["state"])
            owner.check(row,rows[0])
        if time.time_ns()>=rows[0]["deadline_ns"]:
            return dict(state="EXPIRED",deadline_ns=rows[0]["deadline_ns"])
    else:
        require(owner.cfg["action"]=="RUN_AND_REVIEW","ORIGINAL_LEDGER_REQUIRED")
        if owner.plan["solver"]=="fluent" and owner.plan["version"]=="25.2":
            from .vendor_connect import isolated_api
            from .clinic_urf import PROFILES
            probe=isolated_api()
            if probe["api"]!=PROFILES["25.2"][1]:
                return dict(state="HOLD_PREPARATION",
                            reason=f"isolated worker needs ansys-fluent-core 0.40.1: {probe}")
    try:
        owner.boot=boot_marker()
    except ValueError:
        if rows:
            raise
        # No additional baseline admission gate. Hold continuation if unavailable.
        owner.boot=None
    if rows:
        try:
            reconcile_boot(owner,rows)
        except TimeoutError as exc:
            if str(exc)!="EXPIRED":
                raise
            return dict(state="EXPIRED",deadline_ns=rows[0]["deadline_ns"])
    token=managed_job.binding.set(owner)
    try:
        if rows and expired(rows[0]):
            return dict(state="EXPIRED",deadline_ns=rows[0]["deadline_ns"])
        managed_job.check_open()
        if "comparison_fyp_sha256" in owner.cfg and not rows:
            from .version_comparison import compare
            receipt=compare(task,doc,owner.plan,True)
            require(receipt["new_submissions"]==1, "COMPARISON_NOT_RELEASED")
            report,_=wf.run(task,False)
        else:
            report, _=wf.run(task,execute=not rows,built=False)
        current=campaign.ledger_rows(task)
        result=dict(state=report["verdict"],native_state=report["native_state"],
                    baseline_verdict=report["verdict"],deadline_ns=report.get("deadline_ns"))
        if report.get("verification"):
            result["verification"]=report["verification"]
        if not current or report["native_state"]!="CLOSED":
            return dict(result,reason=(current[-1].get("error") if current else None)
                        or report.get("native_error") or report["native_state"],missing=report["next"])
        base=current[0]
        owner.check(base,base)
        result.update(parent_terminal_sha256=base["terminal_sha256"],parent_job=base["job_root_pid"],
                      termination=report["native_events"]["termination"])
        if (result["termination"] in ("UNKNOWN","LIMIT_UNCONFIRMED")
                or (base["solver"]=="fluent" and result["termination"]!="CONVERGED")):
            from .next_review import attach
            result.update(state="DIAGNOSE_CONVERGENCE")
            attach(owner.folder,doc,report,result,True)
            return result
        owner.parent=base["terminal_sha256"]
        if expired(base):
            return dict(result,state="EXPIRED")
        if report["verdict"]=="PAIR_PENDING" and owner.cfg.get("peer_task"):
            from .paired_nu import compare
            tasks=[task, Path(owner.cfg["peer_task"])]
            if owner.plan["nu_role"]=="smooth":
                tasks.reverse()
            try:
                score=compare(*tasks)
            except (ValueError,OSError,KeyError,TypeError) as exc:
                return dict(result,reason=str(exc)[:180])
            return dict(result,state="PAIR_SCORED",comparison=score)
        entry=trial_policy.continuation(doc,report,True)
        if entry!="ENTER_CORRECTION":
            return dict(result,correction_entry=entry)
        if not trial_policy.enabled(doc):
            return dict(result,state="RESPONSE_POLICY_REQUIRED")
        from .review_handoff import review
        if owner.recovery:
            result.update(clock="RECONCILED_AFTER_BOOT",end_tick=managed_job.ceiling(base))
        handoff=review(doc,report,dict(base,watch_end_tick=managed_job.ceiling(base)),True)
        if handoff["action"]!="REVIEW_TRIAL":
            from .next_review import attach
            result.update(state=handoff["action"])
            attach(owner.folder,doc,report,result,True)
            return result
        require(owner.boot is not None,"BOOT_EVIDENCE_UNAVAILABLE")
        if not owner.recovery:
            check_generation(base,owner.boot)
        ref=doc["revision"].get("stop_receipt")
        if not ref:
            return dict(result,state="STOP_RECEIPT_UNBOUND")
        if owner.recovery or not managed_job.stop_path(owner.root,ref).is_file():
            from .improve_case import run as preview
            proposal=preview(task,False)
            if proposal["state"] not in ("PROPOSED","CORRECTION_PROPOSED","RESEARCH_PENDING"):
                from .next_review import attach
                proposal.pop("next_review",None)
                attach(owner.folder,doc,report,proposal,True)
                return dict(result,state=proposal["state"],correction=proposal)
        if owner.recovery:
            require(ref=="stop-drill/stop.json","UNBOUND_REBOOT_DRILL")
            require(owner.cfg.get("allow_stop_drill") is True,"STOP_DRILL_NOT_ENROLLED")
        if not managed_job.stop_path(owner.root,ref).is_file():
            if not owner.cfg.get("allow_stop_drill") is True:
                return dict(result,state="STOP_DRILL_NOT_ENROLLED")
            if ref!="stop-drill/stop.json":
                return dict(result,state="STOP_RECEIPT_UNAVAILABLE")
            if not doc.get("ordinary_recovery"):
                # The host explicitly enrolled this standard drill. Never alter the task.
                from . import java_study_stop, study_stop
                drill=java_study_stop if owner.plan["solver"]=="comsol" else study_stop
                drill.ensure(task)
        managed_job.check_open()
        follow=wf.continue_authorized(task,report,True)
        completed=campaign.ledger_rows(task)
        for row in completed:
            if row["terminal_sha256"]!=owner.parent:
                if row is completed[-1] and row["state"]=="TIMEOUT" and len(completed)>1:
                    from .next_review import expired_revision
                    owner.check_binding(row,base)
                    settle_deadline(row)
                    follow=expired_revision(task,completed,follow)
                else:
                    owner.check(row,base)
        if follow.get("verification"):
            result["verification"]=follow["verification"]
        return dict(result,state=follow["state"],correction=follow)
    finally:
        managed_job.binding.reset(token)


class Service:
    def __init__(self,file,key,*,enable_stop=False):
        self.file=Path(file)
        self.key=key
        self.pool=ThreadPoolExecutor(max_workers=1)
        self.lock=threading.Lock()
        self.future=None
        self.closed=threading.Event()
        self.cancel=threading.Event()
        self.enable_stop=enable_stop
        self.token=None
        self.entry="service.workflow_run"

    def stop(self,operation,key,token):
        import secrets
        with self.lock:
            if (not self.token or key!=self.key or operation!=self.operation
                    or not token.isascii() or not secrets.compare_digest(token,self.token)):
                return dict(state="WRONG_IDENTITY")
            if self.future.done():
                return self.future.result() if self.cancel.is_set() else dict(state="ALREADY_FINISHED")
            self.cancel.set()
            return dict(state="STOP_REQUESTED")

    def stopped(self,owner):
        # Only report a witnessed interruption in this enrollment and request.
        if owner is not None:
            rows=campaign.ledger_rows(owner.task)
            if rows:
                row=rows[-1]
                current=getattr(owner,"current_row",{})
                if (row.get("workflow_owner")==self.key and row.get("state")=="FAILED"
                        and row.get("job_root_pid")==current.get("job_root_pid")
                        and row.get("job_created")==current.get("job_created")
                        and row.get("folder")==current.get("folder")
                        and row.get("error")=="OPERATION_STOP" and row.get("active_at_close")==0
                        and row.get("terminal_sha256") and row.get("job_root_pid")):
                    terminal=Path(row["folder"])/"terminal-c2.json"
                    require(sha(terminal)==row["terminal_sha256"],"CHANGED_TERMINAL")
                    return dict(state="OPERATION_STOPPED",active_at_close=0,
                                terminal_sha256=row["terminal_sha256"],deadline_ns=row.get("deadline_ns"))
        return dict(state="HOLD_RECONCILE",reason="STOP_WITHOUT_CONFIRMED_JOB_TERMINAL")

    def disconnect(self):
        # The stdio observer may disappear while an enrolled Job is running.
        # Keep the supervisor, guard and deadline alive until work has settled.
        self.pool.shutdown(wait=True,cancel_futures=False)
        self.close()

    def close(self):
        self.closed.set()
        with self.lock:
            self.pool.shutdown(wait=False,cancel_futures=True)

    def observe(self,operation):
        try:
            with enrolled(self.file,self.key,operation) as owner:
                return progress.status(owner)
        except Exception as exc:
            return dict(state="HOLD_RECONCILE",reason=str(exc),case_complete=False,
                        failure=progress.failure(exc,"workflow_status"),next_action="RECONCILE_ORIGINAL")

    def dispatch(self,owner):
        if "comparison_fyp_sha256" in owner.cfg:
            from .fyp import dispatch
            return dispatch(run,"compare",owner.task,True,None,owner=owner)
        if "fyp_sha256" in owner.cfg:
            from .fyp import dispatch
            return dispatch(run,"new",owner.task,True,None,owner=owner)
        return run(owner)

    def drive(self,owner):
        owner.entry=self.entry
        prior=progress.receipt(owner)
        rows=campaign.ledger_rows(owner.task)
        if rows:
            if rows[-1]["state"] not in ("CLOSED","FAILED","TIMEOUT"):
                observed=progress.status(owner)
                if (observed["case_complete"] or
                        observed["observation"]["phase"]!="PREPARATION_INTERRUPTED"):
                    return observed
            progress.observe(owner,rows)
        # An identical read-only diagnosis has no new action. An elapsed clock
        # or changed ledger must always re-enter the original reconciliation.
        if prior and prior.get("ledger")==wf.digest(rows) and rows:
            control=prior["control"]
            if control["case_complete"]:
                return progress.status(owner)
            if (control["step"] in ("HOLD_EVIDENCE","HOLD_BUDGET")
                    and control["deadline_ns"] and time.time_ns()<control["deadline_ns"]):
                return progress.status(owner)
        progress.checkpoint(owner,"DISPATCH",prior_submissions=sum(r.get("submissions",0) for r in rows))
        try:
            result=self.dispatch(owner)
        except Exception as exc:
            pending=str(exc).startswith(("HOLD_APPROVAL pending ", "R4 REVIEW: missing "))
            result=dict(state="HOLD_APPROVAL" if pending else "HOLD_RECONCILE",reason=str(exc),
                        failure=progress.failure(exc,"workflow_run"))
        try:
            rows=campaign.ledger_rows(owner.task)
            native=progress.observe(owner,rows)
        except Exception as exc:
            native=dict(phase="UNVERIFIED")
            result=dict(state="HOLD_RECONCILE",reason=str(exc),failure=progress.failure(exc,"verify_native"),
                        original_error=result.get("reason"),original_failure=result.get("failure"))
        control=progress.action(result,native)
        record=progress.checkpoint(owner,control["step"],state=result["state"],control=control,
                                   verification=(result.get("case") or {}).get("verification") or result.get("native",result).get("verification"),
                                   ledger=wf.digest(rows),observation=native,failure=result.get("failure"),
                                   remaining=result.get("remaining"),workflow_complete=result.get("workflow_complete"),
                                   conditional_cases=result.get("conditional_cases"),
                                   direct_reproduction_pass=result.get("direct_reproduction_pass"),
                                   scientific_pass=result.get("scientific_pass"),
                                   correction=result.get("native",result).get("correction"))
        return dict(result,control=control,observation=native,request=record,
                    case_complete=control["case_complete"],next_action=control["step"])

    def work(self,operation):
        owner=None
        try:
            with enrolled(self.file,self.key,operation) as owner, standalone.exclusive():
                owner.closed=self.closed
                owner.cancel=self.cancel
                if self.cancel.is_set():
                    return dict(state="STOPPED_BEFORE_RUN")
                if self.closed.is_set():
                    return dict(state="HOST_CLOSED")
                result=self.drive(owner) if hasattr(self,"operation") else self.dispatch(owner)
                if self.cancel.is_set():
                    return self.stopped(owner)
                return dict(state="HOST_CLOSED") if self.closed.is_set() else result
        except Exception as exc:
            if self.closed.is_set():
                return dict(state="HOST_CLOSED")
            if self.cancel.is_set():
                try:
                    return self.stopped(owner)
                except Exception:
                    return dict(state="HOLD_RECONCILE",reason="STOP_EVIDENCE_UNAVAILABLE")
            pending=str(exc).startswith(("HOLD_APPROVAL pending ", "R4 REVIEW: missing "))
            if hasattr(self,"operation"):
                return dict(state="HOLD_APPROVAL" if pending else "HOLD_RECONCILE",
                            reason=str(exc),failure=progress.failure(exc,"workflow_run"),case_complete=False,
                            next_action="HOLD_APPROVAL" if pending else "RECONCILE_ORIGINAL")
            return dict(state="HOLD_APPROVAL" if pending else "HOLD_RECONCILE",reason=str(exc)[:240])

    def call(self,operation,key,start,*,entry="service.workflow_run"):
        if key!=self.key or wf.read(self.file)["operation_id"]!=operation:
            return dict(state="WRONG_IDENTITY")
        with self.lock:
            if self.closed.is_set():
                return dict(state="HOST_CLOSED")
            if self.cancel.is_set():
                return self.future.result() if self.future.done() else dict(state="STOP_REQUESTED")
            if not start and self.future is None:
                return self.observe(operation)
            if self.future is not None and not self.future.done():
                if start:
                    return dict(state="IN_PROGRESS")
                observed=self.observe(operation)
                return observed if observed["state"] in ("RUNNING","PREPARING") else dict(state="IN_PROGRESS")
            previous=self.future.result() if self.future else {}
            if not start:
                if previous.get("state") in ("RUNNING","PREPARING","RECONCILE_ORIGINAL") or (
                        previous.get("state")=="HOLD_RECONCILE" and previous.get("observation")):
                    return self.observe(operation)
                if previous.get("request"):
                    live=self.observe(operation)
                    if live["state"]!=previous["state"] or live.get("request")!=previous["request"]:
                        return live
                return previous
            # Every explicit request re-enters the durable owner. The ledger
            # decides whether there is a legal action, never a cached verdict.
            import secrets
            self.operation=operation
            self.entry=entry
            self.token=secrets.token_hex(32) if self.enable_stop else None
            self.future=self.pool.submit(self.work,operation)
            return dict(state="QUEUED_ONLY",**({"stop_token":self.token} if self.token else {}))


def create(service,*,incident=None,personal=None):
    from mcp.server.fastmcp import FastMCP
    api=FastMCP("Paper2Simu ordinary workflow")
    require((incident=="personal")==(personal is not None),"missing or misplaced host decision")
    if incident is not None:
        require(incident in ("review","accept","personal"),"invalid incident action")

        @api.tool()
        def workflow_reconcile(operation_id:str,enrollment_sha256:str)->dict:
            """Review or archive an original-host incident without a launch tool."""
            from . import fyp_incident
            try:
                require(enrollment_sha256==service.key,"WRONG_IDENTITY")
                with enrolled(service.file,service.key,operation_id) as owner, standalone.exclusive():
                    result=fyp_incident.review(owner,incident!="review",personal=personal)
                    if incident=="review":
                        from .comsol_native_observe import license_sources
                        result["license_sources"]=license_sources(owner.cfg["solver_root"])
                    return result
            except Exception as exc:
                return dict(state="HOLD_RECONCILE",reason=str(exc),retry_authorized=False,
                            execution_performed=False)
        return api

    @api.tool()
    def workflow_status(operation_id:str,enrollment_sha256:str)->dict:
        """Read the enrolled request and original native ledger without launching work."""
        return service.call(operation_id,enrollment_sha256,False)

    @api.tool()
    def workflow_run(operation_id:str,enrollment_sha256:str)->dict:
        """Run or resume the enrolled ordinary case and its authorized follow-up."""
        return service.call(operation_id,enrollment_sha256,True,entry="mcp.workflow_run")

    if getattr(service,"enable_stop",False):
        @api.tool()
        def workflow_stop(operation_id:str,enrollment_sha256:str,stop_token:str)->dict:
            """Explicitly cancel only this accepted request. Poll status for the terminal."""
            return service.stop(operation_id,enrollment_sha256,stop_token)

    return api


def prepare(task, output, *, peer=None, original=None, drill=False, personal=False):
    """Create a proposed enrollment only. Host approval and registration remain separate."""
    from .score_binding import prepare_task
    task=prepare_task(task)
    root=task.parent
    doc=wf.read(task)
    source=root/doc["plan"]
    plan,=lc.selected(source)
    paper,case,op=lc.identity(plan)
    folder=root/".paper2simu-science"/wf.digest([paper,case])[:24]
    build=folder/"build.json"
    paths=[task,source,build,folder/wf.read(build)["artifact"]]
    paths.extend(root/doc[k] for k in ("paper_file","template","calibration_plan") if doc.get(k))
    cfg=dict(host=socket.gethostname(),sid=account(),operation_id=doc.get("operation_id",op),paper=paper,case_id=case,
             action="RUN_AND_REVIEW",task=task.name,root=str(root),r4=uncertainty_plan.enabled(),
             allow_stop_drill=drill)
    from .fyp_managed import register
    if "experiment_id" in plan:
        from .version_comparison import compare
        require(not original and not register(root).exists(), "MIXED_COMPARISON_SCOPE")
        compare(task,doc,plan,False)
        paths.append(root/"fyp.json")
        cfg["comparison_fyp_sha256"]=sha(root/"fyp.json")
    elif register(root).exists():
        cfg["fyp_sha256"]=sha(register(root))
    if personal:
        require("fyp_sha256" in cfg and not original and not cfg["r4"] and
                wf.read(register(root)).get("governance")=="personal-v1","personal FYP selection required")
        cfg["governance"]="personal-v1"
    if "paired_nu" in doc:
        paths.append(root/"nu-setup.json")
    if peer:
        cfg["peer_task"]=str(Path(peer).resolve(strict=True))
    if plan["solver"]=="comsol":
        install=standalone.discover(plan.get("root"))
        cfg.update(version=list(standalone.version(install)),solver_root=str(install))
        paths.append(root/plan["recipe"])
    else:
        cfg.update(version=plan["version"])
        paths.append(root/plan["case"])
    if original:
        prior=Path(original).resolve(strict=True)
        old=wf.read(prior)
        base=campaign.ledger_rows(task)[0]
        require(base.get("s09_profile")==sha(prior),"WRONG_ORIGINAL_OWNER")
        cfg.update(action="RESUME_ONLY",original_enrollment=str(prior),original_sha256=sha(prior),
                   parent_terminal_sha256=base["terminal_sha256"],operation_id=old["operation_id"])
        paths.extend(root/k for k in {**old["artifacts"],**old.get("additional_pins",{})})
    cfg["artifacts"]={str(p.resolve(strict=True).relative_to(root)):sha(p) for p in paths}
    file=Path(output).resolve()
    require(not file.is_relative_to(root),"WRONG_ROOT")
    import json
    with file.open("x",encoding="utf8") as out:
        json.dump(cfg,out,indent=2)
    key=sha(file)
    with enrolled(file,key,cfg["operation_id"]):
        return key


if __name__=="__main__":
    import argparse
    cli=argparse.ArgumentParser(description=prepare.__doc__)
    cli.add_argument("task")
    cli.add_argument("output")
    cli.add_argument("--peer")
    cli.add_argument("--original")
    cli.add_argument("--drill",action="store_true")
    cli.add_argument("--personal",action="store_true",help="Bind a reviewed personal-v1 FYP selection")
    print(prepare(**vars(cli.parse_args())))

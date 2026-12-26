"""Durable managed request projection. Never a permit, clock or submission ledger."""
from pathlib import Path
import time

from . import campaign, local_cases, science_workflow as wf, windows_job
from .clinic_approval import sha
from .managed_job import require
from .science_report import replace


def path(owner):
    file = owner.folder / ("workflow-" + owner.key[:24] + ".json")
    require(file.resolve() == file, "INDIRECT_WORKFLOW_RECORD")
    return file


def receipt(owner):
    file = path(owner)
    if not file.exists():
        return None
    record = wf.read(file)
    require(record["enrollment"] == owner.key and record["identity"] == list(owner.identity),
            "FOREIGN_WORKFLOW_RECORD")
    return record


def checkpoint(owner, step, **fields):
    # Only called under the enrolled host mutex. Do not store stop capabilities.
    from . import managed_workflow
    from importlib.metadata import version
    record = dict(mcp_sdk=version("mcp") if owner.entry=="mcp.workflow_run" else None,
                  enrollment=owner.key, identity=list(owner.identity),
                  entry=owner.entry, module=str(Path(managed_workflow.__file__).resolve()),
                  module_sha256=sha(Path(managed_workflow.__file__)),
                  step=step, observed_ns=time.time_ns(), **fields)
    replace(path(owner), wf.encode(record))
    return record


def failure(exc, tool):
    chain = []
    while exc is not None and len(chain) < 8:
        trace = exc.__traceback__
        while trace and trace.tb_next:
            trace = trace.tb_next
        origin = trace.tb_frame.f_code.co_name if trace else None
        chain.append(dict(kind=type(exc).__name__, message=str(exc), function=origin))
        exc = exc.__cause__ or (None if exc.__suppress_context__ else exc.__context__)
    return dict(tool=tool, errors=chain)


def unreleased(owner, row):
    # Same narrow pre-worker retry as local_cases.claim, after the host
    # explicitly re-enters workflow_run. Never retry an ambiguous launch.
    return (owner.cfg.get("action")=="RUN_AND_REVIEW" and row["state"]=="FAILED"
            and row.get("submissions")==0 and not row.get("first_submit_ns")
            and row.get("launch_attempted") is False
            and not row.get("job_root_pid") and not row.get("guard")
            and row.get("workflow_owner")==owner.key and local_cases.identity(row)==owner.identity
            and row.get("input_sha256")==owner.asset_hash
            and row.get("plan_sha256")==local_cases.fr.content_digest(owner.plan)
            and not (owner.folder/"submitted.json").exists())


def precreate(row,base,key):
    """Only new managed COMSOL revisions have a committed before-create barrier."""
    return (row.get("launch_phase")=="NOT_STARTED" and row["state"]=="PREPARING"
            and type(row["submissions"]) is int and row["submissions"]==0
            and row.get("solver")==base.get("solver")=="comsol"
            and row.get("revision_of")==base["input_sha256"] and row.get("input_sha256")!=base["input_sha256"]
            and row.get("workflow_owner")==base.get("workflow_owner")==key
            and local_cases.identity(row)==local_cases.identity(base)
            and row["first_submit_ns"]==base["first_submit_ns"]<=row["started_ns"]<row["deadline_ns"]
            and row["deadline_ns"]==base["deadline_ns"]==base["first_submit_ns"]+local_cases.FOUR_HOURS_NS
            and time.time_ns()>=row["deadline_ns"]
            and not any(k in row for k in ("folder","job_root_pid","job_created","guard","ready",
                "revision_submit_ns","release_published_ns","returned","terminal_sha256","exit_code")))


def preparation(owner,row,base):
    from . import clinic_reconcile, managed_workflow
    folder=None
    if row.get("folder"):
        folder=Path(row["folder"])
        require(folder.parent==owner.root/".paper2simu-local" and folder.resolve()==folder,
                "UNBOUND_PREPARATION_DIRECTORY")
    detail=clinic_reconcile.preparation(row,folder)
    if row is not base:
        owner.check_binding(row,base)
    def identity(pid,birth):
        if not pid or not birth:
            return "UNKNOWN"
        live=windows_job.process_identity(pid)
        return "ABSENT" if live is None else "MATCH" if live==birth else "REUSED_OR_MISMATCH"
    supervisor=identity(row.get("supervisor_pid"),row.get("supervisor_birth"))
    worker=identity(row.get("job_root_pid"),row.get("job_created"))
    detail.update(supervisor=supervisor,worker=worker)
    if detail["reason"]=="RELEASE_LEDGER_CONFLICT":
        return detail
    if row.get("workflow_boot") and row["workflow_boot"]!=managed_workflow.boot_marker():
        detail["reason"]="BOOT_CHANGED"
    elif (supervisor=="MATCH" and not detail["deadline_elapsed"]
          and (not row.get("job_root_pid") or worker=="MATCH")
          and not any(n.startswith("guard-") for n in detail["observed_files"])):
        detail.update(classification="PREPARING",reason="LIVE_SUPERVISOR",next_action="OBSERVE_ORIGINAL")
    elif (row is not base and "fyp_sha256" in owner.cfg and supervisor=="ABSENT"
          and precreate(row,base,owner.key)):
        detail.update(classification="PREPARATION_INTERRUPTED",reason="EXPIRED_BEFORE_CREATE",
                      required_evidence=[],next_action="workflow_run")
    return detail


def observe(owner, rows):
    """Project actual releases only. A child in preparation inherits no new clock."""
    if not rows:
        return dict(phase="NO_SUBMISSION", submissions=0)
    base, last = rows[0], rows[-1]
    jobs = set()
    for i, row in enumerate(rows):
        require(local_cases.identity(row) == owner.identity, "FOREIGN_OPERATION")
        legacy = i == 0 and owner.cfg["action"] == "RESUME_ONLY"
        if not legacy:
            require(row.get("workflow_owner") == owner.key, "FOREIGN_WORKFLOW_OWNER")
        if row.get("submissions") == 0 and row is last:
            require(row["state"] in ("PREPARING","FAILED","TIMEOUT") and
                    (i or not row.get("first_submit_ns")), "INCONSISTENT_UNRELEASED_JOB")
            if row["state"]=="PREPARING":
                detail=preparation(owner,row,base)
                return dict(phase=detail["classification"],reconciliation=detail,submissions=len(jobs),
                            first_submit_ns=base.get("first_submit_ns") if jobs else None,
                            deadline_ns=base.get("deadline_ns") if jobs else None)
            continue
        start = row.get("first_submit_ns")
        end = row.get("deadline_ns")
        require(row.get("submissions") == 1 and type(start) is int and type(end) is int
                and 0 < start <= time.time_ns() and end - start == local_cases.FOUR_HOURS_NS
                and start == base["first_submit_ns"] and end == base["deadline_ns"],
                "UNVERIFIED_RELEASE_CLOCK")
        job = row["job_root_pid"], row["job_created"]
        require(all(job) and job not in jobs, "AMBIGUOUS_NATIVE_JOB")
        jobs.add(job)
        owner.check_binding(row, base)
        live = windows_job.process_identity(job[0])
        if row["state"] in ("SUBMITTED","SAVING") and row is last:
            folder = Path(row["folder"])
            guard = row.get("guard") or {}
            release=folder/"release.json"
            require(folder.resolve(strict=True)==folder and folder.parent==owner.root/".paper2simu-local"
                    and release.resolve()==release,"UNBOUND_RELEASE_DIRECTORY")
            if row.get("workflow_boot"):
                from .managed_workflow import boot_marker
                same_boot=boot_marker()==row["workflow_boot"]
            else:
                same_boot=True
            released=release.is_file()
            if not same_boot or live!=job[1] or not released or time.time_ns()>=end:
                reason=("BOOT_CHANGED" if not same_boot else "RESERVATION_WITHOUT_RELEASE_RECEIPT"
                        if not released else "RELEASE_RECEIPT_CONFLICT"
                        if wf.read(release)!=dict(operation_id=row["operation_id"],deadline_ns=end)
                        else "PID_REUSED_OR_MISMATCH" if live is not None and live!=job[1]
                        else "RELEASE_WITHOUT_VERIFIED_TERMINAL")
                return dict(phase="HOLD_RECONCILE",submissions=len(jobs),first_submit_ns=start,deadline_ns=end,
                            reconciliation=dict(classification="HOLD_RECONCILE",reason=reason,
                                ledger_state=row["state"],release_receipt_present=released,
                                deadline_elapsed=time.time_ns()>=end,retry_authorized=False,
                                execution_performed=False,next_action="RECONCILE_ORIGINAL",
                                required_evidence=["bound release","verified terminal and empty Job"]))
            require(guard.get("state")=="ARMED" and guard.get("job_root_pid")==job[0]
                    and guard.get("deadline_ns")==end and 0 < guard["end_tick"] <= row["watch_end_tick"]
                    and live == job[1] and row.get("watch_end_tick")
                    and time.time_ns() < end and time.perf_counter_ns() < row["watch_end_tick"]
                    and wf.read(folder/"release.json") ==
                    dict(operation_id=row["operation_id"], deadline_ns=end), "UNCONFIRMED_ACTIVE_JOB")
            continue
        require(row["state"] in ("CLOSED","FAILED","TIMEOUT") and (live is None or live > job[1])
                and type(row.get("exit_code")) is int and type(row.get("active_at_close")) is int
                and row["active_at_close"] == 0 and start <= row["empty_observed_ns"] <= row["finished_ns"]
                and row["finished_ns"] <= time.time_ns(), "UNCONFIRMED_EXIT_OR_RESIDUE")
        if row["state"] == "CLOSED":
            from .managed_workflow import audit
            audit(row,owner.root)
        else:
            terminal = Path(row["folder"])/"terminal-c2.json"
            require(row is last and terminal.resolve(strict=True) == terminal
                    and terminal.parent.parent == owner.root/".paper2simu-local"
                    and sha(terminal) == row["terminal_sha256"]
                    and wf.read(terminal) == {k:v for k,v in row.items() if k != "terminal_sha256"},
                    "UNVERIFIED_FAILURE")
    state = last["state"]
    return dict(phase="RUNNING" if state in ("SUBMITTED","SAVING") else state,
                submissions=len(jobs), first_submit_ns=base.get("first_submit_ns") if jobs else None,
                deadline_ns=base.get("deadline_ns") if jobs else None,
                latest={k:last.get(k) for k in ("job_root_pid","job_created","submissions","exit_code",
                         "active_at_close","finished_ns","terminal_sha256","error","worker_logs","failure")})


def action(result, native):
    state = result["state"]
    case = result.get("case", {})
    body = result.get("native", result)
    follow = body.get("correction") or body
    review = follow.get("next_review") or {}
    reason = (native.get("latest",{}).get("error") or result.get("reason") or follow.get("reason")
              or case.get("missing") or review.get("reason") or body.get("correction_entry") or state)
    worker = native.get("latest",{}).get("failure") or {}
    step = "RECONCILE_ORIGINAL"
    closed = native["phase"] == "CLOSED"
    if native["phase"] in ("RUNNING","PREPARING"):
        step = "OBSERVE_ORIGINAL"
    elif state in ("PASS","CONDITIONAL_PASS") and closed:
        step = "CASE_SCORED"
    elif state in ("EXPIRED","EXPIRED_UNMET") and native.get("deadline_ns") and (
            time.time_ns() >= native["deadline_ns"] and native["phase"] in ("CLOSED","TIMEOUT","FAILED","PREPARATION_INTERRUPTED")):
        step = "EXPIRED_UNMET"
    elif state == "HOLD_APPROVAL" or "HOLD_APPROVAL" in str(reason):
        step = "HOLD_APPROVAL"
    elif "license" in str(reason).lower() or "license" in str(worker.get("worker_errors",{})).lower():
        step = "HOLD_LICENSE"
    elif state == "PAIR_PENDING":
        step = "WAIT_FOR_BOUND_PEER"
    elif state == "PAIR_SCORED":
        step = "REVIEW_PAIR"
    elif (review.get("research") or {}).get("state")=="PENDING":
        step = "RECOVER_RESEARCH_TOOL"
    elif follow.get("state") == "INSUFFICIENT_TIME":
        step = "HOLD_BUDGET"
    elif follow.get("state") in ("NO_BOUND_TRIAL","NO_FURTHER_SUPPORTED_CONTROL",
                             "CONTROL_ALREADY_TRIED","NO_RELEVANT_REFERENCE","SOURCE_CONFLICT"):
        step = "HOLD_EVIDENCE"
    elif review or state in ("BLOCKED_REDIAGNOSE","DIAGNOSE","REVIEW","EXHAUSTED"):
        step = "REDIAGNOSE"
    elif state == "HOLD_PREPARATION" or (native["phase"] == "NO_SUBMISSION" and state != "HOLD_RECONCILE"):
        step = "RESOLVE_PREPARATION"
    complete = step in ("CASE_SCORED","EXPIRED_UNMET")
    return dict(step=step, case_complete=complete, reason=reason,
                dependency=worker or follow.get("research_failure") or review.get("research")
                or follow.get("research_summary") or body.get("missing") or case.get("missing") or reason,
                control_review=follow.get("control_review"),
                attempts=review.get("attempts",[]), next_check=review.get("checks",[]),
                resume=None if complete else "workflow_run",
                deadline_ns=native.get("deadline_ns"))


def live_progress(row):
    """Read the released worker's own log. Silence alone cannot prove stagnation."""
    import hashlib
    import re
    info=dict(asset=row.get("input_sha256"),job=row["job_root_pid"],job_created=row.get("job_created"),
              operation=row.get("operation_id"),case=row.get("case_id"),state="NO_NATIVE_PROGRESS",
              elapsed_s=max(0,time.time_ns()-row.get("revision_submit_ns",row["first_submit_ns"]))/1e9,
              remaining_s=max(0,min(row["deadline_ns"]-time.time_ns(),
                                 row["watch_end_tick"]-time.perf_counter_ns()))/1e9,
              retry_authorized=False)
    if row.get("solver")!="comsol" or row["state"]!="SUBMITTED":
        return info
    try:
        directory=Path(row["ready"]["folder"])
        path=directory/"progress.log"
        if directory.parent!=Path(row["folder"]) or path.resolve(strict=True)!=path or not path.is_file():
            return info
        with path.open("rb") as stream:
            size=stream.seek(0,2)
            stream.seek(max(0,size-8192))
            tail=stream.read(8192)
        if not tail:
            return info
        # Expose a change token instead of raw solver text or a guessed ETA.
        message=tail.decode("utf8","ignore")
        issue=re.search(r"failed to find a solution|maximum number of .*iterations reached|"
                        r"did not converge|divergence detected|未能找到解|达到最大迭代次数|没有收敛",message,re.I)
        memory=re.search(r"out of memory|insufficient memory|内存不足",message,re.I)
        state="CHECK_MEMORY" if memory else "CHECK_NONCONVERGENCE" if issue else "LOG_OBSERVED"
        info.update(state=state,bytes=size,
                    tail_sha256=hashlib.sha256(tail).hexdigest(),last_write_ns=path.stat().st_mtime_ns)
    except (OSError,TypeError,KeyError,ValueError,RuntimeError):
        pass
    return info


def status(owner):
    rows = campaign.ledger_rows(owner.task)
    record = receipt(owner)
    native = observe(owner, rows)
    phase = native["phase"]
    data = dict(observation=native, request=record, case_complete=False,
                managed_invocation_observed=bool(record))
    if phase=="HOLD_RECONCILE":
        return dict(data,state=phase,reason=native["reconciliation"]["reason"],next_action="RECONCILE_ORIGINAL")
    if phase in ("RUNNING","PREPARING"):
        if phase=="RUNNING" and rows and rows[-1].get("submissions")==1:
            data["progress"]=live_progress(rows[-1])
        return dict(data, state=phase, next_action="OBSERVE_ORIGINAL")
    if not record:
        return dict(data, state="NO_MANAGED_REQUEST" if not rows else "RECONCILE_ORIGINAL",
                    next_action="workflow_run")
    if record.get("ledger") == wf.digest(rows):
        control = record["control"]
        if record.get("correction"):
            data["correction"]=dict(record["correction"],new_submissions=0)
        if control["case_complete"]:
            require(phase in ("CLOSED","TIMEOUT","FAILED","PREPARATION_INTERRUPTED") and record["observation"]==native,
                    "CHANGED_NATIVE_OUTCOME")
            return dict(data, state=record["state"], case_complete=True, next_action="READ_RESULT",
                        remaining=record["remaining"],workflow_complete=record["workflow_complete"],
                        conditional_cases=record.get("conditional_cases"),
                        direct_reproduction_pass=record.get("direct_reproduction_pass"),
                        scientific_pass=record.get("scientific_pass"))
        if native.get("deadline_ns") and time.time_ns() >= native["deadline_ns"]:
            return dict(data, state="RECONCILE_EXPIRY", next_action="workflow_run")
        return dict(data, state=record["state"], next_action=control["step"])
    return dict(data, state="RECONCILE_ORIGINAL", next_action="workflow_run")

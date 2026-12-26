"""Changed-input continuation only. The original case and clock are immutable."""

import json
import os
import socket
import sqlite3
import tempfile
import time
from contextlib import closing
from pathlib import Path

from . import managed_job
from . import local_cases as local
from .science_review import checked_scores
from .science_workflow import digest, read, undefined_metrics


class RemainingWatch(local.Watch):
    """The parent watchdog must already cover preparing the revision."""

    def __init__(self, job, row):
        super().__init__(job, row)
        left = row["deadline_ns"] - time.time_ns()
        if left <= 0:
            raise TimeoutError("original case expired")
        self.end = time.perf_counter_ns() + left
        if "watch_end_tick" in row:
            self.end=min(self.end,row["watch_end_tick"])
            if self.remaining()<=0:raise TimeoutError("original clock expired")
        self.thread.start()

    def arm(self):
        if self.remaining() <= 0:
            raise TimeoutError("original case expired")
        self.row.update(
            revision_submit_ns=time.time_ns(), state="SUBMITTED", submissions=1
        )


def save(db, key, row):
    with db:
        db.execute(
            "INSERT OR REPLACE INTO case_revisions VALUES(?,?,?,?)",
            (*key, row["input_sha256"], json.dumps(row, allow_nan=False)),
        )


def _failure_evidence(row, error):
    """Keep observations even if the isolated run directory is later removed."""
    evidence = {"exception": type(error).__name__, "message": str(error)[:1024],
                "exit_code": row.get("exit_code"), "active_at_close": row.get("active_at_close"),
                "last_receipt": None, "worker_errors": {}}
    if not row.get("folder"):
        return evidence
    folder = Path(row["folder"])
    for name in ("ready", "release", "returned", "saved", "readback", "observed"):
        if (folder / (name + ".json")).is_file():
            evidence["last_receipt"] = name
    for mode in ("solve", "reopen", "independent"):
        log = folder / (mode + "-error.log")
        if not log.is_file() or log.is_symlink():
            continue
        try:
            with log.open("rb") as f:
                f.seek(max(0, f.seek(0, 2) - 2048))
                tail = f.read(2048).decode("utf-8", errors="replace")
            evidence["worker_errors"][mode] = tail.strip()
        except OSError as exc:
            evidence["worker_errors"][mode] = "log unavailable: " + str(exc)
    return evidence


def perform(db, key, row, parent, storage, plan):
    from .windows_job import OwnedJob

    def persist():
        save(db, key, row)

    try:
        folder = Path(tempfile.mkdtemp(dir=storage, prefix="revision-")).resolve()
        row["folder"] = str(folder)
        if "transient" in plan:
            from .science_workflow import digest
            row["time_contract"]=digest(plan["transient"])
        if local.stage(parent, folder, plan) != row["input_sha256"]:
            raise ValueError("input changed while staging")
        if time.time_ns() >= row["deadline_ns"]:
            raise TimeoutError("original case expired")
        mode = "independent" if row.get("workflow_owner") and row["solver"] == "comsol" else "solve"
        if row.get("launch_phase")=="NOT_STARTED":
            # Commit before CreateProcess. A constructor exception is ambiguous.
            row["launch_phase"]="CREATE_INTENT"
            local.phase(row,"CREATE_INTENT")
            persist()
        job = OwnedJob(local.command(mode), str(folder), before_create=lambda: None)
        try:
            row.update(job_root_pid=job.pid, job_created=job.created_at)
            local.phase(row,"JOB_CREATED")
            persist()
            local.supervise(job, folder, row, persist, watch_factory=RemainingWatch)
        finally:
            job.close()
    except Exception as exc:  # noqa: BLE001 -- persist unexpected native failures before returning
        row.update(
            state="TIMEOUT"
            if time.time_ns() >= row["deadline_ns"] or row.get("stop_requested_ns")
            else "FAILED",
            error=str(exc),
            failure=_failure_evidence(row, exc),
        )
    row["finished_ns"] = time.time_ns()
    if row.get("folder"):
        row["save_receipt_present"] = (Path(row["folder"]) / "saved.json").is_file()
    from .clinic_reconcile import seal
    seal(row)
    persist()


def metrics_for(parent, key, task, plan, history):
    pin = parent / ".paper2simu-science" / digest(list(key))[:24] / "submitted.json"
    frozen = read(pin) if pin.is_file() else {}
    prior = frozen["metrics"] if pin.is_file() else {}
    if "score_context" in frozen:
        ctx = frozen["score_context"]
        if (list(local.identity(plan)) != ctx["identity"] or plan.get("reports") != ctx["reports"]
                or any(plan.get(k)!=ctx.get(k) for k in ("report_map","viscous","water_table","void_wall"))):
            raise ValueError("changed revision score scope")
    for item in history:
        if item.get("submissions") and item.get("metrics"):
            if prior and item["metrics"] != prior:
                raise ValueError("changed revision metric history")
            prior = item["metrics"]
    if task:
        doc = read(task)
        if local.identity(doc) != local.identity(plan):
            raise ValueError("wrong science task")
        metrics = doc["metrics"]
        from .score_binding import preflight
        preflight(metrics, plan)
        issues = undefined_metrics(metrics)
        if issues or (prior and metrics != prior):
            raise ValueError("changed or invalid metrics " + str(issues))
        return metrics
    from .score_binding import preflight
    preflight(prior, plan)
    return prior


def request(parent, task, plan, base, stamp):
    if not task:
        raise ValueError("explicit revision task required")
    req = read(task)["revision"]
    if (
        not req.get("reason", "").strip()
        or req.get("input_sha256") != stamp
        or req.get("parent_sha256") != base["input_sha256"]
    ):
        raise ValueError("revision reason or input binding mismatch")
    if req.get("authorized") is not True:
        raise ValueError("no authorized revision in task")
    ref = managed_job.stop_path(parent,req.get("stop_receipt", ""))
    if not ref.is_file():
        raise ValueError("missing matching independent stop evidence")
    proof = read(ref)
    proof_hash = local.fr._hash(ref)
    if managed_job.recovery():
        from .java_study_stop import verify_recovery_stop
        verify_recovery_stop(ref,proof,base)
    original = read(Path(base["folder"]) / "plan.json")
    expected = (
        original.get("version") or original.get("root") or "comsol-standalone-default"
    )
    if (
        not expected
        or proof.get("route") != expected
        or proof.get("transport")
        != ("pyfluent-ownedjob" if plan["solver"] == "fluent" else "java-ownedjob")
        or proof.get("solver") != plan["solver"]
        or proof.get("host", "").casefold() != socket.gethostname().casefold()
        or proof.get("exit_code") != 124
        or proof.get("active_at_close") != 0
        or proof.get("independent") is not True
        or proof.get("phase") != "iteration"
        or not isinstance(proof.get("job_id"), str) or not proof["job_id"].strip()
        or type(proof.get("active_at_close")) is not int
    ):
        raise ValueError("missing matching independent stop evidence")
    # The stopped test is a different process from the successfully CLOSED
    # parent. Check its supervisor observation and its exact parent scope.
    keys = ("paper", "case_id", "operation_id", "input_sha256", "deadline_ns",
            "first_submit_ns", "job_root_pid", "job_created")
    if any(not base.get(k) or proof.get(k) != base[k] for k in keys):
        raise ValueError("stop evidence differs from original Job, model or clock")
    log = ref.parent / proof.get("log", "")
    if (not log.is_file() or log.is_symlink() or log.resolve() == ref.resolve()
            or local.fr._hash(log) != proof.get("log_sha256")):
        raise ValueError("missing or changed stop log")
    observed = read(log)
    fields = keys + ("host", "transport", "route", "solver", "job_id",
                     "exit_code", "active_at_close", "independent", "phase")
    if (any(observed.get(k) != proof[k] for k in fields)
            or type(observed.get("iteration")) is not int or observed["iteration"] <= 0
            or local.fr._hash(log) != proof["log_sha256"] or local.fr._hash(ref) != proof_hash):
        raise ValueError("stop log does not identify the claimed test Job")
    if original.get("solver") == "fluent" and not plan.get("version"):
        plan["version"] = original["version"]
    for k in ("version", "root", "profile", "transient"):
        if original.get(k) != plan.get(k):
            raise ValueError("original route changed")
    return {
        "reason": req["reason"],
        "stop_sha256": proof_hash,
        "stop_log_sha256": proof["log_sha256"],
        "parent_job": [base["job_root_pid"], base["job_created"]],
        "stop_job": proof["job_id"],
    }


def run(path, execute=False, task=None, *, correction=None, contract=None):
    if execute and (
        os.getenv("PAPER2SIMU_EXECUTION_PROFILE") == local.STRICT
        or os.getenv("PAPER2SIMU_REQUIRE_A04_GATE") == "1"
        or (
            os.getenv("PAPER2SIMU_COORDINATION_DB")
            and os.getenv("PAPER2SIMU_OPERATION_ID")
        )
    ):
        raise ValueError("managed tasks retain their original route")
    path = Path(path).resolve(strict=True)
    parent = path.parent
    if execute:
        from .fyp_managed import protect
        protect(path.parent)
    plans = local.selected(path)
    if len(plans) != 1:
        raise ValueError("expected one revised plan in the original directory")
    plan = plans[0]
    paper, case, op = local.identity(plan)
    key = paper, case
    storage = parent / ".paper2simu-local"
    ledger = storage / "cases.sqlite3"
    asset = parent / plan["recipe" if plan["solver"] == "comsol" else "case"]
    stamp = local.fr._hash(asset)
    if not ledger.is_file():
        raise ValueError("original ledger not found")
    mode = "rw" if execute else "ro"
    from .version_comparison import revision_owner
    with revision_owner(parent, plan, execute), closing(
        sqlite3.connect(ledger.as_uri() + "?mode=" + mode, uri=True, timeout=10)
    ) as db:
        db.execute("BEGIN IMMEDIATE" if execute else "BEGIN")
        base = local.snapshot(db, plan)
        if correction is not None:
            if (not base or not task or not execute or not contract
                    or base["state"] not in ("FAILED","CLOSED")
                    or base.get("submissions") != 1 or base.get("active_at_close") != 0):
                raise ValueError("unverified correction parent")
        elif (
            not base
            or base["state"] != "CLOSED"
            or base.get("submissions") != 1
            or base.get("active_at_close") != 0
            or base.get("exit_code") != 0
        ):
            raise ValueError("original case not cleanly CLOSED")
        first, deadline = base["first_submit_ns"], base["deadline_ns"]
        if not 0 < first <= time.time_ns() or deadline - first != 14400 * 10**9:
            raise ValueError("original deadline inconsistent")
        exists = db.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name='case_revisions'"
        ).fetchone()
        history = (
            [
                json.loads(r[0])
                for r in db.execute(
                    "SELECT data FROM case_revisions WHERE paper=? AND case_id=? ORDER BY rowid",
                    key,
                )
            ]
            if exists
            else []
        )
        total = 1 + sum(row["submissions"] for row in history)
        same = next((r for r in history if r["input_sha256"] == stamp), None)
        active = next(
            (
                r
                for r in history
                if r["state"] not in ("CLOSED", "FAILED", "TIMEOUT")
                or (r.get("job_root_pid") and r.get("active_at_close") != 0)
            ),
            None,
        )

        def receipt(status, detail=None, added=0):
            result = {
                "state": status,
                "operation_id": op,
                "baseline_state": base["state"],
                "baseline_input_sha256": base["input_sha256"],
                "revision_input_sha256": stamp,
                "first_submit_ns": first,
                "deadline_ns": deadline,
                "remaining_s": max(0, deadline - time.time_ns()) / 1e9,
                "new_submissions": added,
                "total_submissions": total + added,
                "execution_performed": bool(added),
            }
            if detail:
                result["revision"] = detail
                from .round_events import describe
                result["events"] = describe(detail)
                scores, result["diagnosis"] = checked_scores(detail, detail, result["events"])
                result["scores"] = scores
                result["all_metrics_pass"] = (
                    all(v["status"] == "PASS" for v in scores.values())
                    if scores
                    else None
                )
                result["scientific_pass"] = bool(
                    result["all_metrics_pass"]
                    and result["events"]["termination"] != "LIMIT_UNCONFIRMED"
                    and (
                        detail["solver"] != "fluent"
                        or result["events"]["termination"] == "CONVERGED"
                    )
                )
                if result["scientific_pass"] and base.get("science_snapshot_sha256"):
                    pin=parent/".paper2simu-science"/digest(list(key))[:24]/"submitted.json"
                    if local.fr._hash(pin)!=base["science_snapshot_sha256"]:
                        raise ValueError("original science snapshot changed")
                    if "verification_sha256" in read(pin):
                        # This receipt has no verification series. Only the
                        # caller can evaluate this trial against its predecessors.
                        result.update(scientific_pass=False,numerical_status="PENDING_WORKFLOW_REVIEW")
            return result

        if stamp == base["input_sha256"]:
            return receipt("BASELINE_UNCHANGED")
        if same and same["submissions"] and not active:
            return receipt("REPLAY", same)
        if active:
            return receipt("REVISION_ACTIVE_OR_UNCERTAIN", active)
        if time.time_ns() >= deadline:
            return receipt("EXPIRED")
        source = parent / ".paper2simu-science" / digest(list(key))[:24] / "submitted.json"
        if base.get("science_snapshot_sha256") and (
            not source.is_file() or local.fr._hash(source) != base["science_snapshot_sha256"]
        ):
            raise ValueError("original science snapshot changed")
        metrics = metrics_for(parent, key, task, plan, history)
        if not execute and not task:
            return receipt("INPUT_CHANGED")
        if correction is not None:
            from .corrective import verify_release
            verify_release(parent,base,task,plan,stamp,correction,history)
        evidence = request(parent, task, plan, base, stamp)
        if not execute:
            return receipt("REVISION_READY")
        db.execute(
            "CREATE TABLE IF NOT EXISTS case_revisions(paper TEXT,case_id TEXT,input_sha256 TEXT,data TEXT,PRIMARY KEY(paper,case_id,input_sha256))"
        )
        from .windows_job import process_identity

        prior = read(source) if source.exists() else {}
        row = {
            "diagnostic_readbacks": {**read(task).get("diagnostic_readbacks", {}),
                                     **prior.get("diagnostic_readbacks", {})},
            "evidence": evidence,
            "supervisor_pid": os.getpid(),
            "supervisor_birth": process_identity(os.getpid()),
            "operation_id": plan["operation_id"],
            "paper": plan["paper"],
            "case_id": plan.get("case_id", case),
            "solver": plan["solver"],
            "input_sha256": stamp,
            "plan_sha256": local.fr.content_digest(plan),
            "first_submit_ns": first,
            "deadline_ns": deadline,
            "started_ns": time.time_ns(),
            "state": "PREPARING",
            "submissions": 0,
            "metrics": metrics,
            "revision_of": base["input_sha256"],
        }
        if "score_context" in prior:
            if prior["score_context"]["asset"] != base["input_sha256"]:
                raise ValueError("wrong score parent")
            row["score_context"] = prior["score_context"]
            evidence["approved_input_sha256"] = stamp
        if correction is not None:
            row["correction_contract"] = contract
            row["parent_state"] = base["state"]
            row["parent_binding"] = correction[2]
        if base.get("watch_end_tick") is not None:
            row["watch_end_tick"]=managed_job.ceiling(base)
            if time.perf_counter_ns()>=row["watch_end_tick"]:raise TimeoutError("original clock expired")
        from contextlib import nullcontext
        from . import clinic_approval as approvals, uncertainty_plan as r4
        scope=nullcontext()
        if r4.enabled() or "approval_key" in prior:
            if not r4.enabled() or not prior.get("approval_key") or not task:
                raise ValueError("HOLD_APPROVAL original R4 evidence required")
            original=parent/prior["approved_task"]
            research=read(source.parent/("r4-"+prior["approval_key"]+".json"))
            def check():
                if approvals.sha(original)!=prior["approved_task_sha256"] or approvals.sha(asset)!=stamp:
                    raise ValueError("HOLD_APPROVAL changed revision")
                return approvals.authorize(original,source.parent,research,"REVISION",asset,path,
                    dict(input=base["input_sha256"],deadline=deadline,revision_request=approvals.sha(Path(task)),
                         snapshot=approvals.sha(source),
                         **({"recovery_clock":managed_job.recovery(),"stop":evidence["stop_sha256"]}
                            if managed_job.recovery() else {})))
            from .c4_loop import wait_for
            proof=wait_for(check,source.parent,deadline,row.get("watch_end_tick"))
            scope=approvals.permit(path,proof,check)
        from .managed_job import binding
        owner = binding.get()
        if (base.get("workflow_owner") or base.get("s09_profile")) and not owner:
            raise ValueError("managed revision requires original workflow owner")
        if owner:
            owner.claim(row, plan, parent, base=base, history=history)
            if plan["solver"]=="comsol":
                local.phase(row,"SUPERVISOR_BOUND")
                row["launch_phase"]="NOT_STARTED"
        save(db, key, row)
        with scope:
            perform(db, key, row, parent, storage, plan)
        result = receipt(row["state"], row, row["submissions"])
        from .round_events import record

        record(parent, result["events"])
        return result

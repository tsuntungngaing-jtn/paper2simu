"""Read-only, original-host audit of sealed legacy Java jobs. No launch authority."""
from contextlib import closing
import math
from pathlib import Path
import re
import socket
import sqlite3
import time

from . import local_cases as local, science_workflow as wf, windows_job
from .clinic_approval import sha
from .comsol_java import read_results


def require(condition, reason):
    if not condition:
        raise ValueError(reason)


def direct(path):
    require(path.is_absolute() and path.resolve(strict=True) == path and path.is_file(),
            f"missing or indirect {path.name}")
    return path


def terminal(row, storage, timings, now, *, managed_failure=False):
    folder = Path(row["folder"])
    require(folder.resolve(strict=True) == folder and folder.is_relative_to(storage), "foreign job folder")
    receipt = direct(folder / "terminal-c2.json")
    require(sha(receipt) == row["terminal_sha256"] and
            wf.encode(wf.read(receipt)) == wf.encode({k:v for k,v in row.items() if k != "terminal_sha256"}),
            "terminal digest or row mismatch")
    start, end, finish = (row[k] for k in ("first_submit_ns", "deadline_ns", "finished_ns"))
    pid, birth = row["job_root_pid"], row["job_created"]
    require(all(type(n) is int and n > 0 for n in (start, end, finish, pid, row["submissions"]))
            and row["submissions"] == 1 and end-start == local.FOUR_HOURS_NS and start <= finish <= now
            and type(birth) in (int,float) and math.isfinite(birth) and birth > 0, "clock or identity")
    key = [socket.gethostname(), *(row[k] for k in ("paper","case_id","operation_id","solver",
                                                    "job_root_pid","job_created","input_sha256"))]
    managed_fluent = (managed_failure and row["state"] in ("FAILED","TIMEOUT")
                      and row.get("workflow_owner") and row["solver"]=="fluent")
    require((timings is None or timings.count(key) == 1) and
            (row["solver"] == "comsol" or managed_fluent), "foreign or ambiguous host/job")
    observed = windows_job.process_identity(pid)
    require(observed != birth, "OBSERVE_ORIGINAL: matching live Job root")
    require(observed is None or (type(observed) in (float,int) and math.isfinite(observed)
            and observed > birth), "live or unidentified original Job")
    guard = row["guard"]
    require(re.fullmatch("[a-f0-9]{32}",guard["token"]), "guard token")
    gr = wf.read(direct(folder / ("guard-"+guard["token"]+".json")))
    require(guard["receipt"] == gr and guard["job_root_pid"] == pid and
            all(gr[k] == guard[k] for k in ("token","deadline_ns","pid","end_tick"))
            and gr["deadline_ns"] == end and gr["reason"] == guard["state"]
            and start <= gr["request_ns"] <= gr["returned_ns"] <= finish, "guard binding")
    require(wf.read(direct(folder/"release.json")) == dict(operation_id=row["operation_id"],deadline_ns=end),
            "release mismatch")
    require(type(row["active_at_close"]) is int and row["active_at_close"] == 0
            and type(row["exit_code"]) is int, "no native exit or residual Job")
    empty = row.get("empty_observed_ns")
    if empty is not None:
        require(type(empty) is int and start <= empty <= finish, "invalid empty observation")
    if managed_failure and row["state"] == "FAILED":
        require(now >= end and empty is not None and row.get("error")
                and gr["reason"]=="DISARMED" and gr["terminated"] is None
                and not row.get("stop_requested_ns"), "unresolved failed job")
        state="FAILED_EXPIRED"
    elif row["state"] == "CLOSED":
        require(row["exit_code"] == 0 and finish <= end and gr["reason"] == "DISARMED"
                and gr["terminated"] is None and not row.get("stop_requested_ns"), "unverified close")
        for name in ("ready","returned"):
            require(wf.read(direct(folder/(name+".json"))) == row[name], "worker receipt")
        java = Path(row["ready"]["folder"])
        require(java.resolve(strict=True) == java and java.is_relative_to(folder)
                and sha(direct(folder/"NativeRecipe.java")) == row["input_sha256"]
                and read_results(java) == row["readback"], "saved Java readback mismatch")
        state = "LEGACY_CLOSED"
    else:
        require(row["state"] == "TIMEOUT" and row["exit_code"] == 124 and end <= now
                and gr["reason"] == "DEADLINE" and gr["terminated"] is True
                and empty is not None and empty >= gr["request_ns"]
                and row["stop_requested_ns"] == gr["request_ns"], "unconfirmed deadline termination")
        state = "LEGACY_EXPIRED"
    return dict(classification=state, job_key=key, terminal_sha256=row["terminal_sha256"],
                first_submit_ns=start, deadline_ns=end, empty_observed_ns=empty,
                exit_code=row["exit_code"], active_at_close=row["active_at_close"],
                guard_reason=gr["reason"], current_creation=observed,
                root_status="ABSENT" if observed is None else "REUSED_PID",
                clock_elapsed=now>=end, retry_authorized=False, independent_reader="NOT_VERIFIED")


def _ordinary_document(source):
    """Read-only projection of 55e98b9 campaign.compile_task. Never run the compiler."""
    from copy import deepcopy
    doc = deepcopy(source)
    require(doc.get("plan") and not doc.get("environment_block")
            and doc.get("revision",{}).get("authorized",True) is True
            and not doc.get("revision",{}).get("input_sha256"), "ineligible original task")
    revision = doc.setdefault("revision",{})
    revision["authorized"] = True
    revision.setdefault("stop_receipt","stop-drill/stop.json")
    revision.setdefault("reason","Original case: correct observed implementation discrepancies then evaluate supported assumptions")
    cfg = doc.setdefault("improvement",{})
    version = "response-v1"
    if (not doc.get("prepared_study") and not doc.get("calibration_plan")
            and version in (doc.get("autonomy",{}).get("trial_policy"), doc.get("trial_policy"),
                            cfg.get("trial_policy"))):
        cfg.setdefault("trial_policy",version)
    cfg.setdefault("max_revisions","until_deadline")
    cfg.setdefault("policy","adaptive-22")
    cfg.setdefault("parameter_learning","study-v3" if doc.get("construction") else "paired-v1")
    doc["ordinary_recovery"] = True
    return doc


def _report_task(task, doc, frozen, expected):
    """Bind the original, immutable compiled bytes and in-memory report task."""
    compiled_input = task.name.startswith("ordinary-")
    source = direct(task.with_name("task.json")) if compiled_input else task
    original = wf.read(source) if compiled_input else doc
    diagnostics = frozen.get("diagnostic_readbacks", {})
    require(isinstance(diagnostics,dict), "invalid frozen diagnostics")

    def effective(raw):
        if "diagnostic_readbacks" not in frozen:
            return raw
        values = raw.get("diagnostic_readbacks",{})
        require(isinstance(values,dict) and all(k not in diagnostics or
                wf.encode(v)==wf.encode(diagnostics[k]) for k,v in values.items()),
                "conflicting diagnostic definition")
        return dict(raw,diagnostic_readbacks={**values,**diagnostics})

    # First reports use the unmodified task. On replay only the frozen
    # diagnostics are merged, including a present but empty object.
    selected, raw = source, original
    if compiled_input or expected not in (wf.digest(original),wf.digest(effective(original))):
        raw = _ordinary_document(original)
        selected = source.with_name("ordinary-"+wf.digest(raw)[:20]+".json")
        require(not compiled_input or task==selected, "wrong compiled task path")
        require(direct(selected).read_bytes()==wf.encode(raw).encode("utf8"),
                "compiled task differs from historical projection")
        require(local.identity(original)==local.identity(raw) and raw["metrics"]==original["metrics"],
                "changed compilation identity")
    if "approved_task" in frozen or "approved_task_sha256" in frozen:
        require(frozen["approved_task"]==selected.name and frozen["approved_task_sha256"]==sha(selected),
                "frozen task approval mismatch")
    if "trial_policy_sha256" in frozen:
        require(wf.digest(raw["improvement"])==frozen["trial_policy_sha256"], "changed trial policy")
    merged = effective(raw)
    digest = wf.digest(raw)
    require(expected==digest or expected==wf.digest(merged),"unbound effective task digest")
    return dict(source_task=source.name,source_sha256=sha(source),selected_task=selected.name,
                selected_sha256=sha(selected),document_sha256=digest,report_task_sha256=expected,
                transformation="DIRECT" if expected==digest else "FROZEN_DIAGNOSTIC_READBACKS")


def audit(task, expected=None):
    """One standalone legacy database, including every revision. Never create WAL files."""
    task = direct(task)
    doc = wf.read(task)
    storage = task.parent / ".paper2simu-local"
    file = direct(storage/"cases.sqlite3")

    def fingerprint():
        require(not any(Path(str(file)+ext).exists() for ext in ("-wal","-shm","-journal")),
                "need quiescent standalone ledger")
        return sha(file)

    pin = fingerprint()
    if expected is not None:
        require(pin == expected, "ledger changed")
    with closing(sqlite3.connect(file.as_uri()+"?mode=ro&immutable=1",uri=True)) as db:
        db.execute("PRAGMA trusted_schema=OFF")
        (paper,case,op,data), = db.execute("SELECT paper,id,op,data FROM cases")
        base = wf.decode(data)
        identity = local.identity(base)
        require((paper,case,op) == identity == local.identity(doc), "ledger task mismatch")
        rows = [base]
        for p,c,asset,data in db.execute("SELECT paper,case_id,input_sha256,data FROM case_revisions ORDER BY rowid"):
            row = wf.decode(data)
            require((p,c)==identity[:2] and local.identity(row)==identity and asset==row["input_sha256"]
                    and row["revision_of"]==base["input_sha256"]
                    and row["first_submit_ns"]==base["first_submit_ns"], "revision mismatch")
            rows.append(row)
        timings = []
        for job,event in db.execute("SELECT job,events FROM case_timings"):
            key = wf.decode(job)
            require(key == wf.decode(event)["job_key"], "timing mismatch")
            timings.append(key)
    # Older ordinary workflows recorded only revisions in case_timings.
    # Only the baseline may be corroborated by its original scientific report.
    report_sha = None
    if len(timings) == len(rows)-1:
        science = task.parent/".paper2simu-science"/wf.digest([paper,case])[:24]
        report_file = direct(science/"report.json")
        report_sha = sha(report_file)
        report = wf.read(report_file)
        snapshot = direct(science/"submitted.json")
        require(base["state"] == "CLOSED" and len(rows)>1
                and sha(snapshot)==base["science_snapshot_sha256"]==wf.digest(report["binding"])
                and wf.read(snapshot)==report["binding"]
                and report["binding"]["metrics"]==doc["metrics"]
                and (report["paper"],report["case"],report["operation"])==identity
                and report["native_asset"]==base["input_sha256"]
                and report["native_state"]==base["state"] and report["submitted"]==1
                and report["deadline_ns"]==base["deadline_ns"]
                and sha(report_file)==report_sha, "unbound baseline report")
        task_proof = _report_task(task,doc,report["binding"],report["task_sha256"])
        key = report["native_events"]["job_key"]
        require(key not in timings and key[5:8]==[base["job_root_pid"],base["job_created"],base["input_sha256"]],
                "report cannot replace a missing or conflicting revision")
        timings.append(key)
    jobs = [terminal(r,storage,timings,time.time_ns()) for r in rows]
    if report_sha:
        jobs[0].update(host_evidence="report.json",report_sha256=report_sha,task_proof=task_proof)
    require(len(timings)==len(rows) and len({tuple(j["job_key"]) for j in jobs})==len(rows)
            and all(a["finished_ns"] <= b["started_ns"] for a,b in zip(rows,rows[1:]))
            and fingerprint()==pin, "overlap or inconsistent snapshot")
    return dict(ledger_sha256=pin, legacy_task_sha256=sha(task), jobs=jobs, identity=identity,
                paper_sha256=sha(direct(task.parent/doc["paper_file"])),
                metrics_sha256=wf.digest(doc["metrics"]))


def main(argv=None):
    import argparse
    import json
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("tasks", nargs="+", type=Path)
    args = parser.parse_args(argv)
    blocked = False
    for task in args.tasks:
        try:
            print(json.dumps(dict(task=str(task), **audit(task.absolute())),allow_nan=False))
        except (KeyError, TypeError, ValueError, OSError, sqlite3.Error, RuntimeError) as exc:
            state = "OBSERVE_ORIGINAL" if str(exc).startswith("OBSERVE_ORIGINAL:") else "HOLD_RECONCILE"
            print(json.dumps(dict(task=str(task), state=state, reason=str(exc))))
            blocked = True
    return 2 if blocked else 0


if __name__ == "__main__":
    raise SystemExit(main())

"""Pure evidence and version-specific save helpers. No launching or timing control."""

import os
import json
import re
import socket
import sqlite3
import time
from contextlib import closing
from pathlib import Path

from . import fluent_round as fr


def save231(session, case, duct=False):
    # Called only by the pinned 23.1 worker. Never replay a failed write.
    if not duct:
        method = getattr(session.settings.file, "write_case_data", None)
        if callable(method):
            method(file_name=Path(case).resolve().as_posix())
            return
    relative = Path(case).resolve().relative_to(Path.cwd().resolve()).as_posix()
    if not re.fullmatch(r"(?:checkpoints/pending-[0-9]{10}/point|result)[.]cas[.]h5", relative):
        raise ValueError("unsupported TUI target")
    session.tui.file.write_case_data(relative)


def iterate(session, plan, root):
    observation = []
    before = fr.iteration_count(session, observation)
    # Subscribe only to the already connected worker. Never search the working directory.
    from . import fluent_trace
    stream = fluent_trace.Stream(plan['iterations'],plan.get('checkpoint_interval'))
    lines = []
    def capture(text, *args, **kwargs):
        for line in str(text).splitlines():
            stream.feed(line)
            if _CONVERGED.fullmatch(line):
                lines[:] = [line]

    token = None
    try:
        token = session.transcript.register_callback(capture)
        subscription = "REGISTERED"
    except (AttributeError, RuntimeError, TypeError, OSError) as exc:
        subscription = type(exc).__name__
    start = time.monotonic_ns()
    if 'checkpoint_interval' in plan:
        from .recovery import chunks
        chunks(session,plan,root,stream)
    else:
        session.settings.solution.run_calculation.iterate(iter_count=plan["iterations"])
    elapsed = time.monotonic_ns() - start
    at = time.time_ns()
    after = fr.iteration_count(session, observation)
    count = (
        after - before
        if type(before) is int and type(after) is int and after >= before
        else None
    )
    if token is not None:
        try:
            session.transcript.unregister_callback(token)
        except (AttributeError, RuntimeError, TypeError, OSError):
            pass
    observation_detail = dict(counters=observation, subscription=subscription,
                              residual_rows=len(stream.lines)-int(stream.end and not stream.invalid),
                              last_step=stream.last or None, terminal_line=lines[-1] if lines else None)
    evidence = {}
    if count is None:
        try:
            evidence = fluent_trace.output(root, plan, stream, before, after, at)
            if not evidence:
                observation_detail["missing"] = (
                    "INCONSISTENT_STREAM" if stream.invalid else
                    "INSUFFICIENT_OR_CONFLICTING_STEPS" if not stream.result(before, after)
                    else "BINDING_REJECTED")
        except (OSError, KeyError, TypeError, ValueError) as exc:
            observation_detail["missing"] = type(exc).__name__
    elif lines and count and _matches(lines[-1], after):
        path = root / "iteration-output.json"
        try:
            fr.publish(path, dict(pid=os.getpid(), operation=plan["operation_id"],
                                  before=before, after=after, line=lines[-1]))
            evidence["output_sha256"] = fr._hash(path)
        except OSError:
            pass
    fr.publish(
        root / "returned.json",
        {
            "at_ns": at,
            "iterate_elapsed_ns": elapsed,
            "telemetry": observation_detail,
            **evidence,
            "iteration_delta": count,
            "iteration_limit": plan["iterations"],
        },
    )


_CONVERGED = re.compile(
    r"\s*(?:!\s*)?(?:(\d+)\s+)?solution (?:is )?converged[.!]*\s*", re.I
)


def _matches(line, after):
    match = _CONVERGED.fullmatch(line)
    return bool(match and (not match[1] or int(match[1]) == after))


def converged(row):
    """Only the output pinned by the supervised iteration is eligible."""
    try:
        ret = row["returned"]
        if ret.get("iteration_source") == "session-v1":
            from .fluent_trace import verified
            return bool((verified(row) or (None, False))[1])
        path = Path(row["folder"]) / "iteration-output.json"
        if not ret.get("output_sha256") or path.is_symlink():
            return False
        import hashlib
        data = path.read_bytes()
        if hashlib.sha256(data).hexdigest() != ret["output_sha256"]:
            return False
        event = json.loads(data)
        return (
            row["solver"] == "fluent"
            and event["operation"] == row["operation_id"]
            and event["pid"] == row["ready"]["pid"]
            and event["after"] - event["before"] == ret["iteration_delta"] > 0
            and _matches(event["line"], event["after"])
        )
    except (KeyError, OSError, TypeError, ValueError):
        return False


def checkpoint_changed(row):
    if row.get("state") != "CLOSED" or not row.get("folder"):
        return False
    try:
        if row["solver"] == "fluent":
            root = Path(row["folder"])
            expected = {n: row["saved"][n] for n in ("result.cas.h5", "result.dat.h5")}
        else:
            rb = row["readback"]
            root = Path(row["ready"]["folder"])
            expected = {"model.mph": rb["mph_sha256"], "results.csv": rb["csv_sha256"]}
        return any((root/n).is_symlink() or fr._hash(root/n) != h for n,h in expected.items())
    except (KeyError, OSError, TypeError, ValueError):
        return True


def describe(row):
    ret = row.get("returned", {})
    from . import fluent_trace
    count = ret.get("iteration_delta")
    stream = ret.get("iteration_source") == "session-v1"
    if stream:
        count = (fluent_trace.verified(row) or (None, False))[0]
    limit = ret.get("iteration_limit")
    closed = row.get("state") == "CLOSED"
    cap = type(count) is int and type(limit) is int and count >= limit > 0
    term = "UNKNOWN"
    if row.get("solver") == "fluent" and ret:
        term = (
            "CONVERGED" if converged(row) else "LIMIT_UNCONFIRMED" if cap else "UNKNOWN"
        )
    elif row.get("solver") == "comsol" and ret:
        term = "SOLVER_RETURNED"
    from .study_history import requested, corroborate
    audit=None
    if requested(ret):
        audit=corroborate(row)
        count=audit["count"] if audit else None
        term="CONVERGED" if audit else "UNKNOWN"
    damaged = checkpoint_changed(row)
    times = {"settings_s": None, "solve_s": None, "postprocess_s": None}
    if type(ret.get("iterate_elapsed_ns")) is int:
        times["solve_s"] = ret["iterate_elapsed_ns"] / 1e9
    if row.get("folder"):
        for key, filename in (
            ("settings_s", "setup-time.json"),
            ("postprocess_s", "post-time.json"),
        ):
            try:
                event = fr.read(Path(row["folder"]) / filename)
                if (
                    event["operation_id"] == row["operation_id"]
                    and event["elapsed_ns"] >= 0
                ):
                    times[key] = event["elapsed_ns"] / 1e9
            except (KeyError, ValueError, OSError, TypeError):
                pass
    job = [
        socket.gethostname(),
        row.get("paper"),
        row.get("case_id"),
        row.get("operation_id"),
        row.get("solver"),
        row.get("job_root_pid"),
        row.get("job_created"),
        row.get("input_sha256"),
    ]
    return {
        "checkpoint_diagnostic": fluent_trace.checkpoint(row)
            if row.get("solver") == "fluent" and row.get("state") == "FAILED" else None,
        **({"recovered":audit} if audit else {}),
        "iteration_source": "saved-residuals+session" if audit else ret.get("iteration_source"),
        "reopen_iterations": audit["reopen"] if audit else (row.get("readback") or {}).get("iteration_evidence", "UNKNOWN"),
        "job_key": job if all(job) else None,
        "iteration_started": True if type(count) is int and count > 0 else None,
        "actual_iterations": count,
        "termination": term,
        "save": "CHECKPOINT_CHANGED" if damaged else "VERIFIED"
        if closed
        else "RECEIPT_ONLY"
        if row.get("save_receipt_present")
        else "FAILED"
        if row.get("state") == "FAILED" and ret and row.get("solver") == "fluent"
        else "SAVE_UNCONFIRMED"
        if ret
        else "NOT_RUN",
        "reopen": "VERIFIED" if closed and not damaged else "NOT_VERIFIED",
        "timing": times,
    }


def elapsed(root, name, plan, start):
    fr.publish(
        root / name,
        {
            "operation_id": plan["operation_id"],
            "elapsed_ns": time.monotonic_ns() - start,
        },
    )


def record(root, events):
    """One local timing row per completely observed native Job, never by case label alone."""
    if not events["job_key"]:
        return
    path = root / ".paper2simu-local" / "cases.sqlite3"
    if not path.is_file():
        return
    with closing(sqlite3.connect(path.as_uri() + "?mode=rw", uri=True)) as db, db:
        db.execute(
            "CREATE TABLE IF NOT EXISTS case_timings(job TEXT PRIMARY KEY, events TEXT)"
        )
        db.execute(
            "INSERT OR IGNORE INTO case_timings VALUES(?,?)",
            (json.dumps(events["job_key"]), json.dumps(events, allow_nan=False)),
        )

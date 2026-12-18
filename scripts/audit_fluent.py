"""Read-only historical transcript review. No release, re-score or ledger write."""
import argparse
import json
import socket
import sqlite3
import sys
from contextlib import closing
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from server import fluent_trace as trace, local_cases


def require(condition):
    if not condition:
        raise ValueError("original Job, receipt, transcript or digest mismatch")


def audit(task_root, bundle, bundle_hash, transcript, transcript_hash):
    raw = bundle.read_bytes()
    require(trace.hashlib.sha256(raw).hexdigest() == bundle_hash)
    obj = json.loads(raw)
    require(obj["host"].casefold() == socket.gethostname().casefold())
    base = obj["ledger_status"]
    path = task_root.resolve() / ".paper2simu-local" / "cases.sqlite3"
    with closing(sqlite3.connect(path.as_uri()+"?mode=ro", uri=True)) as db:
        row = local_cases.snapshot(db, base)
    require(row and row["state"] == "CLOSED" and row["solver"] == "fluent"
            and row["active_at_close"] == row["exit_code"] == 0 and row["submissions"] == 1)
    for k in (*trace._KEYS, "returned", "ready", "saved", "state"):
        require(row[k] and row[k] == base[k])
    root = Path(row["folder"]).resolve(strict=True)
    require(root.is_relative_to(path.parent) and transcript.resolve(strict=True).parent == root
            and not transcript.is_symlink() and transcript.suffix.lower() == ".trn")
    for name in ("ready", "release", "returned", "plan", "saved"):
        file = root / (name+".json")
        digest, data = obj["receipts"][file.name]
        require(not file.is_symlink() and trace.fr._hash(file) == digest
                and trace.fr.read(file) == data)
        if name in ("ready","returned","saved"):
            require(data == row[name])
        else:
            require(data["operation_id"] == row["operation_id"])
            if name == "plan":
                require(data["case_sha256"] == row["input_sha256"]
                        and data["iterations"] == row["returned"]["iteration_limit"])
            else:
                require(data["deadline_ns"] == row["deadline_ns"])
    require(trace.checkpoint(row)["pair"] == "HASH_MATCHED")
    digest, excerpt = obj["transcripts"][str(transcript.resolve())]
    raw = transcript.read_bytes()
    require(trace.hashlib.sha256(raw).hexdigest() == digest == transcript_hash)
    stream = trace.Stream(row["returned"]["iteration_limit"])
    for line in raw.decode(errors="replace").splitlines():
        stream.feed(line)
    result = stream.result(None, None)
    require(result and excerpt and all(line in stream.lines for line in excerpt)
            and row["returned"].get("iteration_delta") in (None, result[0]))
    return dict(mode="HISTORICAL_AUDIT_ONLY", operation=row["operation_id"],
                job=row["job_root_pid"], last_step=result[0], convergence_line=result[1],
                transcript_sha256=digest, execution_performed=False,
                reopen_iterations=row["readback"].get("iteration_evidence", "UNKNOWN"),
                scoring=False, revision=False)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("task_root", "bundle", "bundle_hash", "transcript", "transcript_hash"):
        parser.add_argument(name, type=str if name.endswith("hash") else Path)
    try:
        print(json.dumps(audit(**vars(parser.parse_args()))))
    except (OSError, sqlite3.Error, KeyError, ValueError, TypeError, AttributeError) as exc:
        parser.error(str(exc))

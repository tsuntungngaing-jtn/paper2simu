"""Validate only the current iterate stream. Never search a transcript directory."""
import hashlib
import json
import math
import os
import re
from pathlib import Path

from . import fluent_round as fr

_STEP = re.compile(r"^\s*(\d+)\s+(.+?)\s+\d+:\d\d:\d\d\s+(\d+)\s*$")
_END = re.compile(r"\s*!?\s*(\d+)\s+solution (?:is )?converged[.!]*\s*", re.I)
_KEYS = ("paper", "case_id", "operation_id", "input_sha256", "job_root_pid",
         "job_created", "first_submit_ns", "deadline_ns", "folder")


class Stream:
    def __init__(self, limit, span=None):
        self.span=span
        self.limit = limit
        self.lines = []
        self.last = 0
        self.end = False
        self.invalid = False

    def feed(self, line):
        step = _STEP.fullmatch(line)
        end = _END.fullmatch(line)
        if not step and not end:
            if "solution is converged" in line.lower():
                self.invalid = True
            return
        try:
            n = int((step or end)[1])
            if self.end or not 1 <= n <= self.limit:
                self.invalid = True
            if step:
                residuals = step[2].split()
                if (self.span and n==self.last and n%self.span==0 and n<self.limit and
                    int(step[3])==min(self.span,self.limit-n) and self.lines and
                    getattr(self,"echo",None)!=n and _STEP.fullmatch(self.lines[-1])[2].split()==residuals):
                    self.echo=n
                    return
                if (len(residuals) < 3 or not all(math.isfinite(float(x)) for x in residuals)
                        or n + int(step[3]) != (min(self.limit, ((n-1)//self.span+1)*self.span) if self.span else self.limit) or n <= self.last
                        or (not self.last and n != 1)):
                    self.invalid = True
                self.last = n
            else:
                self.invalid |= n != self.last
                self.end = True
            if not self.invalid:
                self.lines.append(line)
        except (ValueError, OverflowError):
            self.invalid = True

    def result(self, before, after):
        if (self.invalid or self.last < 2 or before not in (None, 0)
                or after not in (None, self.last)):
            return None
        return self.last, self.end


def output(root, plan, stream, before, after, at):
    result = stream.result(before, after)
    if not result or (root / "iteration-output.json").exists():
        return {}
    ready = fr._read_receipt(root / "ready.json")
    release = fr._read_receipt(root / "release.json")
    if (ready["pid"] != os.getpid() or release["operation_id"] != plan["operation_id"]
            or at >= release["deadline_ns"]):
        return {}
    path = root / "iteration-output.json"
    fr.publish(path, dict(source="session-v1", pid=os.getpid(), operation=plan["operation_id"],
                          input_sha256=plan["case_sha256"], folder=str(root.resolve()),
                          deadline_ns=release["deadline_ns"], at_ns=at, before=before,
                          after=after, lines=stream.lines))
    return dict(output_sha256=fr._hash(path), iteration_source="session-v1")


def bind(row):
    """Called by the supervisor on receipt, after its existing Job membership check."""
    return {k: row.get(k) for k in _KEYS} | {
        "pid": row["ready"]["pid"], "output": row["returned"]["output_sha256"]}


def verified(row):
    try:
        ret = row["returned"]
        root = Path(row["folder"])
        path = root / "iteration-output.json"
        if (row["solver"] != "fluent" or ret.get("iteration_source") != "session-v1"
                or path.is_symlink() or not all(row.get(k) for k in _KEYS)
                or row["stream_binding"] != bind(row) or row["submissions"] != 1):
            return None
        raw = path.read_bytes()
        if hashlib.sha256(raw).hexdigest() != ret["output_sha256"]:
            return None
        e = json.loads(raw)
        plan = fr.read(root / "plan.json")
        limit = ret["iteration_limit"]
        if not (e["source"] == "session-v1" and e["pid"] == row["ready"]["pid"]
                and e["operation"] == row["operation_id"] == plan["operation_id"]
                and e["input_sha256"] == row["input_sha256"] == plan["case_sha256"]
                and e["folder"] == str(root.resolve()) and limit == plan["iterations"]
                and e["deadline_ns"] == row["deadline_ns"]
                and row.get("revision_submit_ns", row["first_submit_ns"]) <= e["at_ns"]
                == ret["at_ns"] < row["deadline_ns"] and ret["iteration_delta"] is None):
            return None
        stream = Stream(limit,plan.get("checkpoint_interval"))
        for line in e["lines"]:
            stream.feed(line)
        return stream.result(e["before"], e["after"])
    except (OSError, KeyError, ValueError, TypeError, AttributeError):
        return None


def extraction(root, plan, pair, values):
    """Record a completed load separately from invalid report values. Still fail closed."""
    try:
        json.dumps(values, allow_nan=False)
    except ValueError:
        invalid = []

        def scrub(item, path):
            if isinstance(item, dict):
                return {k: scrub(v, path+[k]) for k,v in item.items()}
            if isinstance(item, (list,tuple)):
                return [scrub(v, path+[i]) for i,v in enumerate(item)]
            if isinstance(item, float) and not math.isfinite(item):
                invalid.append(dict(path=path, status="INVALID", reason=str(item)))
                return None
            return item

        clean = scrub(values, [])
        fr.publish(root / "extraction-error.json", dict(pid=os.getpid(), saved=pair,
                   diagnostic_values=clean, invalid=invalid,
                   operation=plan["operation_id"], folder=str(root.resolve()),
                   reason="NONFINITE_OR_INVALID_JSON"))
        raise


def checkpoint(row):
    """Diagnostic only. A worker report cannot establish supervisor-verified zero steps."""
    status = dict(pair="UNKNOWN", load="UNKNOWN", extraction="UNKNOWN")
    try:
        root = Path(row["folder"])
        pair = fr.read(root / "saved.json")
        if not all(not (root/n).is_symlink() and pair[n] == fr._hash(root/n)
                   for n in ("result.cas.h5", "result.dat.h5")):
            return status
        status["pair"] = "HASH_MATCHED"
        event = fr.read(root / "extraction-error.json")
        if (event["operation"] == row["operation_id"] and event["saved"] == pair
                and event["folder"] == str(root.resolve()) and event["pid"] > 0
                and event["pid"] != row["ready"]["pid"]
                and event["reason"] == "NONFINITE_OR_INVALID_JSON"):
            status.update(load="WORKER_REPORTED", extraction="FAILED_NONFINITE_OR_INVALID_JSON",
                          invalid=event.get("invalid", []), source="extraction-error.json")
    except (OSError, KeyError, ValueError, TypeError):
        pass
    return status

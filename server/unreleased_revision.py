"""Preserve failed builds separately from released scientific trials."""
import os
from pathlib import Path
import re
import time

from . import fluent_round as files, windows_job


def seal(row):
    """Only the original writer can emit this receipt, after draining its Job."""
    if (row.get("workflow_owner") and row.get("revision_of") and row.get("folder")
            and row.get("submissions")==0 and row.get("state")=="FAILED"
            and row.get("active_at_close")==0 and row.get("empty_observed_ns")):
        path=Path(row["folder"])/"unreleased-revision.json"
        try:
            if os.path.lexists(path):
                raise FileExistsError(path)
            files.publish(path,row)
            row["unreleased_sha256"]=files._hash(path)
        except OSError:
            row["reconciliation"]="HOLD_WRITE"


def _verify(root,base,row):
    from . import science_workflow as wf
    folder=Path(row["folder"])
    guard=row["guard"]
    def check(ok):
        if not ok:
            raise ValueError("UNVERIFIED_UNRELEASED_REVISION")
    check(folder.parent==root/".paper2simu-local" and folder.resolve(strict=True)==folder
          and folder.name.startswith("revision-"))
    def direct(name):
        path=folder/name
        check(path.resolve(strict=True)==path and path.is_file())
        return path
    receipt=direct("unreleased-revision.json")
    check(files._hash(receipt)==row["unreleased_sha256"]
          and wf.read(receipt)=={k:v for k,v in row.items() if k!="unreleased_sha256"})
    check(base["state"]=="CLOSED" and base["submissions"]==1 and base.get("workflow_owner")
          and all(row[k]==base[k] for k in ("paper","case_id","operation_id","solver",
              "workflow_owner","first_submit_ns","deadline_ns","watch_end_tick","workflow_boot"))
          and row["revision_of"]==base["input_sha256"]!=row["input_sha256"]
          and row["evidence"]["parent_job"]==[base["job_root_pid"],base["job_created"]]
          and row["deadline_ns"]-row["first_submit_ns"]==14400*10**9
          and row["first_submit_ns"]<=row["started_ns"]<=row["empty_observed_ns"]
          <=row["finished_ns"]<=time.time_ns() and row["finished_ns"]<row["deadline_ns"])
    check(row["state"]=="FAILED" and type(row["submissions"]) is int and row["submissions"]==0
          and row["save_receipt_present"] is False and row["active_at_close"]==0
          and type(row["exit_code"]) is int and row["exit_code"]!=0
          and not any(k in row for k in ("stop_requested_ns","release_published_ns","revision_submit_ns",
              "ready","returned","saved","readback","terminal_sha256","recovery_clock","reconciliation"))
          and not any(os.path.lexists(folder/(k+".json")) for k in
                      ("ready","release","returned","saved","readback","observed","terminal-c2")))
    check(guard["state"]=="DISARMED" and guard["job_root_pid"]==row["job_root_pid"]
          and guard["deadline_ns"]==row["deadline_ns"] and 0<guard["end_tick"]<=row["watch_end_tick"]
          and re.fullmatch("[0-9a-f]{32}",guard["token"]))
    proof=wf.read(direct("guard-"+guard["token"]+".json"))
    check(proof==guard["receipt"] and proof["reason"]=="DISARMED"
          and all(proof[k]==guard[k] for k in ("pid","token","deadline_ns","end_tick")))
    source="NativeRecipe.java" if row["solver"]=="comsol" else "current.cas.h5"
    check(files._hash(direct(source))==row["input_sha256"]
          and wf.read(direct("plan.json"))["case_sha256"]==row["input_sha256"])
    live=windows_job.process_identity(row["job_root_pid"])
    check(row["job_created"]>0 and (live is None or live>row["job_created"]))


def submitted(root,rows):
    """No ledger writes. Retain ambiguous attempts for ordinary reconciliation."""
    result=[]
    for i,row in enumerate(rows):
        if i and "unreleased_sha256" in row:
            _verify(root,rows[0],row)
        else:
            result.append(row)
    return result


def excluded_points(verified_rows):
    """Call only after submitted verifies seals. Keep the original replay prefix."""
    result={}
    previous=None
    for row in verified_rows:
        if "unreleased_sha256" not in row:
            previous=row.get("input_sha256")
        elif row.get("attempted_point") and previous:
            result.setdefault(previous,[]).append(row["attempted_point"])
    return result

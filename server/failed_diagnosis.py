"""Offline Fluent diagnostics. Reads the original ledger row, never invokes a worker."""
import hashlib
import json
import math
import os
from pathlib import Path

from . import fluent_round as fr
from . import local_cases
from .round_events import describe
from .science_workflow import read
from .scientific_readback import balance, number


def require(condition, message):
    if not condition:
        raise ValueError(message)


def check_parent(root, row, *, returning_owner=False):
    from .windows_job import process_identity

    require(row["solver"] == "fluent" and row["state"] == "FAILED"
            and type(row["submissions"]) is int and row["submissions"] == 1
            and type(row["active_at_close"]) is int and row["active_at_close"] == 0
            and type(row["exit_code"]) is int and row["save_receipt_present"] is True,
            "expected one terminal FAILED Fluent submission with no active Job")
    for key in ("first_submit_ns", "finished_ns", "deadline_ns", "job_root_pid",
                "supervisor_pid"):
        require(type(row[key]) is int and row[key] > 0, "missing identity: "+key)
    require(row["first_submit_ns"] <= row["returned"]["at_ns"] <= row["finished_ns"]
            and row["deadline_ns"]-row["first_submit_ns"] == local_cases.FOUR_HOURS_NS,
            "inconsistent original timestamps")
    for pid, birth in (("job_root_pid", "job_created"), ("supervisor_pid", "supervisor_birth")):
        # Only the original supervisor may continue synchronously after wait_empty.
        same = returning_owner and pid == "supervisor_pid" and row[pid] == os.getpid()
        require(process_identity(row[pid]) != number(row[birth], True) or same,
                "original supervisor or job root still alive")
    folder = Path(row["folder"])
    require(folder.resolve(strict=True) == folder and folder.parent == root/".paper2simu-local"
            and folder.name.startswith("run-"), "wrong original job folder")

    def file(name):
        p = folder/name
        require(p.resolve(strict=True) == p and p.is_file() and p.stat().st_size > 0,
                "missing or redirected job artifact: "+name)
        return p

    def receipt(name):
        data = read(file(name+".json"))
        require(isinstance(data, dict), "invalid "+name)
        return data

    plan = receipt("plan")
    require(local_cases.identity(plan) == local_cases.identity(row)
            and plan["solver"] == "fluent" and plan["iterations"] == row["returned"]["iteration_limit"]
            and plan["case_sha256"] == row["input_sha256"] == fr._hash(file("current.cas.h5")),
            "staged input changed")
    require(receipt("ready") == row["ready"] and receipt("returned") == row["returned"]
            and type(row["ready"]["pid"]) is int and row["ready"]["pid"] > 0
            and receipt("release") == dict(operation_id=row["operation_id"],deadline_ns=row["deadline_ns"]),
            "worker or release mismatch")
    pair = receipt("saved")
    require(pair == {name: fr._hash(file(name)) for name in ("result.cas.h5", "result.dat.h5")}
            and row.get("saved", pair) == pair and row.get("failed_checkpoint", pair) == pair,
            "checkpoint pair mismatch")
    return folder, pair


def channel(data):
    """Single-inlet, single-outlet, steady fluid volume. Fluent convention positive in."""
    require(isinstance(data,dict) and all(isinstance(data[k],str) and data[k].strip()
            for k in ("domain","outlet","source")), "identify domain, outlet and source")
    require(set(data) <= {"domain","outlet","source","window","mass_kg_s","heat_W",
                          "directional","inlet_K","wall_K","reverse_area_pct"},
            "unexpected volume field or duplicate binding")
    if "window" in data:
        require(isinstance(data["window"],str) and data["window"].strip(), "empty window")
    m = data["mass_kg_s"]
    q = data["heat_W"]
    require(isinstance(m,dict) and isinstance(q,dict), "expected signed boundary maps")
    def residual(fields, names):
        return -balance(expected_faces=names, outward={k:-number(v) for k,v in fields.items()},
                        source=0, accumulation=0)["residual"]

    mass = residual(m, ["inlet","outlet"])
    heat = residual(q, ["inlet","wall","outlet"])
    require(m["outlet"] < 0, "expected net outflow")
    result = dict(domain=data["domain"], outlet=data["outlet"], source=data["source"],
                  mass_net_kg_s=mass, heat_net_W=heat,
                  mass_pct_inlet=100*abs(mass)/number(m["inlet"], True),
                  heat_pct_wall=100*abs(heat)/number(q["wall"], True),
                  weighting="UNKNOWN", provenance="REPORTED_ONLY")
    result["window"] = data.get("window", "UNKNOWN")
    if "reverse_area_pct" in data:
        area = number(data["reverse_area_pct"])
        require(0 <= area <= 100, "invalid reverse area percentage")
        result["reverse_area_pct"] = area
    if "directional" not in data:
        return result
    d = data["directional"]
    require(isinstance(d,dict) and d["outlet"] == data["outlet"]
            and d["domain"] == data["domain"], "directional selection differs")
    require(set(d) <= {"domain","outlet","forwardm","forwardmT","reversem","reversemT",
                       "source","window"} and all(
        k not in d or (k in data and d[k] == data[k]) for k in ("source","window")),
        "conflicting directional source, window or extra fields")
    f, r = number(d["forwardm"]), number(d["reversem"])
    ft, rt = number(d["forwardmT"]), number(d["reversemT"])
    require(f < 0 <= r and f+r < 0 and ft < 0 and (rt > 0 if r else rt == 0)
            and math.isclose(f+r,m["outlet"],rel_tol=1e-7,abs_tol=5e-10),
            "outlet flow and split disagree")
    signed = number((ft+rt)/(f+r), True)
    result.update(weighting="DIAGNOSTIC_ONLY", signed_K=signed, absolute_K=(rt-ft)/(r-f),
                  forward_K=ft/f, reverse_K=rt/r if r else None)
    if "wall_K" in data and "inlet_K" in data:
        wall = number(data["wall_K"], True)
        inlet = number(data["inlet_K"], True)
        result["log_domain"] = ("INVALID" if (wall-inlet)*(wall-signed) <= 0
                                else "POSITIVE_RATIO_ONLY")
    return result


def diagnose(root, row, observations=None):
    folder, pair = check_parent(root, row)
    events = describe(row)
    checkpoint = events["checkpoint_diagnostic"]
    require(checkpoint["pair"] == "HASH_MATCHED", "checkpoint changed during read")
    parent = {k: row[k] for k in ("paper","case_id","operation_id","input_sha256",
              "first_submit_ns","deadline_ns","job_root_pid","job_created")}
    parent.update(job=folder.name, saved=pair)
    binding = hashlib.sha256(json.dumps(parent,sort_keys=True,allow_nan=False).encode()).hexdigest()
    result = dict(mode="diagnose", state="FAILED", parent=parent, binding=binding,
                  new_submissions=0, execution_performed=False, auto_retry=False,
                  termination=events["termination"], checkpoint=checkpoint,
                  reopen=events["reopen"], reopen_iterations=events["reopen_iterations"],
                  conservation="UNKNOWN", metrics="UNSCORABLE", best=None,
                  can_fit=False, can_revise=False, reason="FAILED_PARENT")
    err = folder/"extraction-error.json"
    if err.exists():
        require(err.resolve(strict=True) == err and checkpoint["load"]=="WORKER_REPORTED",
                "unbound extraction diagnostic")
        record = read(err)
        require(type(record["pid"]) is int and record["pid"] > 0
                and record["pid"] not in (row["ready"]["pid"],row["job_root_pid"])
                and record["operation"] == row["operation_id"] and record["saved"] == pair
                and record["folder"] == str(folder), "wrong extraction identity")
        result["diagnostic_values"] = record.get("diagnostic_values")
    if observations is not None:
        path = Path(observations)
        digest = fr._hash(path)
        data = read(path)
        require(isinstance(data,dict) and set(data)=={"volume","binding"}
                and data["binding"]==binding and fr._hash(path)==digest,
                "observations do not match this Job")
        result.update(conservation=channel(data["volume"]), observations_sha256=digest)
    return result

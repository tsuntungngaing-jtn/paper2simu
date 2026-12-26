"""Build only a matching single-channel candidate, under the parent deadline."""

import math
import os
import socket
import sys
import time
from copy import deepcopy
from pathlib import Path

from . import case_revision, channel, local_cases, revision_assets
from .native_reports import compatible
from .channel_fit import UNITS
from .science_workflow import digest, encode, read, render

REPORTS = {
    "pout",
    "tmax",
    "tmin",
    "fluidvolume",
    "qinlet",
    "qoutlet",
    "qheater",
    "tin",
    "tout",
    "bulk",
    "tbase",
    "pin",
    "heatarea",
    "pairarea",
    "minput",
    "moutput",
}


def candidate(root, doc, report, plan, point, *, physical=None):
    """The template must reproduce the submitted build, changing only the named slots."""
    source = (root / plan["case"]).parent
    index = read(source / "manifest.json")
    hashes = index["sha256"]
    actual = report["binding"]["asset_sha256"]
    if (
        index["exit_code"] != 0
        or index["active_at_close"] != 0
        or hashes["prepared.cas.h5"] != actual
        or hashes["input.json"] != local_cases.fr._hash(source / "input.json")
        or hashes["status.json"] != local_cases.fr._hash(source / "status.json")
    ):
        raise ValueError("baseline is not the matched channel build")
    baseline = read(source / "input.json")
    status = read(source / "status.json")
    extra={}
    if "urf" in baseline:
        check_urf(baseline,status)
        extra["urf"]=baseline["urf"]
    model = baseline["model"]
    version = baseline["version"]
    if (
        version not in ("23.1", "23.1.0", "24.2", "25.2")
        or plan.get("version", version) != version
        or baseline["solver"] != "fluent"
        or baseline["solve"] is not False
        or status["phase"] != "COMPLETE"
        or status["solve_requested"] is not False
        or status["derived"] != channel.compile_case(model)
        or status["host"].casefold() != socket.gethostname().casefold()
        or plan.get("profile")
        or plan.get("duct")
        or not compatible(plan,model,REPORTS)
    ):
        raise ValueError("incompatible channel or report definition")
    values = {k: i["selected"]["value"] for k, i in report["inputs"].items()}
    if "construction" in doc:
        from .program_author import revised
        result=revised(doc,report,model,values,point)
        return dict(model=result,version=version,solver="fluent",solve=False,**extra)
    if render(root, doc, values) != model:
        raise ValueError("baseline does not reproduce the channel template")
    expected = deepcopy(model)
    from .array_geometry import SLOTS
    units = {**UNITS,**SLOTS} if "geometry" in model else UNITS
    from .physics_agent import active
    if active(root, doc.get("improvement", {})) and "geometry" not in model:
        units = {**units, "bottom_w_m2":"W/m2"}
    for name, value in point.items():
        variable = report["inputs"][name]["variable"]
        if name not in units or variable["unit"] != units[name]:
            raise ValueError("expected named SI geometry or material slot")
        parts = name.split(".")
        node = expected
        for part in parts[:-1]:
            node = node[part]
        if node[parts[-1]] != variable["value"]:
            raise ValueError("template baseline value mismatch")
        node[parts[-1]] = value
    if render(root, doc, {**values, **point}) != expected:
        raise ValueError("candidate changes unrelated fields")
    if physical:
        from .physical_models import VERSION, FLUENT, positive
        if doc["improvement"].get("pivot_strategy")!=VERSION or "geometry" in model:
            raise ValueError("unbound discovery route")
        for name,value in physical.items():
            if name not in FLUENT or name in doc["inputs"] or not positive(value):
                raise ValueError("invalid physical property")
            node=expected
            *parts,key=name.split(".")
            for part in parts:
                node=node[part]
            node[key]=value
    if expected == model:
        raise ValueError("candidate changes unrelated fields or no field")
    channel.compile_case(expected)
    return {"model": expected, "version": version, "solver": "fluent", "solve": False, **extra}


def command():
    root = Path(__file__).resolve().parents[1]
    return [
        sys.executable,
        "-I",
        "-B",
        "-c",
        "import sys;sys.path.insert(0,sys.argv[1]);from server.channel import entry;entry()",
        str(root),
    ]


def build(folder, deadline, tick=None):
    from .windows_job import OwnedJob

    if time.time_ns() >= deadline:
        raise TimeoutError("expired before build")
    job = OwnedJob(command(), str(folder), before_create=lambda: None)
    from .clinic_guard import Guard
    guard=None
    observed = {job.pid}
    receipt = {
        "deadline_ns": deadline,
        "pid": job.pid,
        "created": job.created_at,
        "started_ns": time.time_ns(),
    }
    try:
        if tick is not None:
            receipt["watch_end_tick"]=tick
        watch = case_revision.RemainingWatch(job, receipt)
        try:
            if watch.remaining() <= 0:
                raise TimeoutError("expired before worker release")
            context=dict(receipt,folder=str(folder))
            guard=Guard(job,context,watch.end)
            receipt["guard"]=context["guard"]
            guard.verify()
            job.resume()
            while job.active() and watch.remaining() > 0:
                if guard.p.poll() is not None:raise TimeoutError("channel build guard exited")
                observed.update(job.member_pids())
                time.sleep(0.02)
            if watch.stopped or watch.remaining() <= 0:
                raise TimeoutError("channel build reached parent deadline")
            if job.exit_code() != 0:
                raise ValueError(
                    "channel preparation failed, see " + str(folder / "worker.log")
                )
        finally:
            watch.close()
    finally:
        try:
            if job.active():
                from .standalone import wait_empty

                job.terminate()
                wait_empty(job)
            receipt.update(
                members=sorted(observed),
                exit_code=job.exit_code(),
                active_at_close=job.active(),
                closed_ns=time.time_ns(),
            )
            try:
                if guard:guard.close()
            finally:
                revision_assets.immutable(folder / "job.json", encode(receipt).encode())
        finally:
            job.close()
    return receipt


def check_urf(cfg,status):
    from .clinic_urf import check,require
    check(cfg,status["urf"])
    require(status["urf"]["state"]=="MEASURED_ZERO" and type(status["urf_save_iteration"]) is int
            and status["urf_save_iteration"]==0,"saved counter")

def check(folder, cfg, job):
    status = read(folder / "status.json")
    if "urf" in cfg:check_urf(cfg,status)
    model = channel.compile_case(cfg["model"])
    from .material_study import profile
    solid="copper" if profile(model)>=3 else "silicon"
    version = str(status["observed_version"])
    legacy = cfg["version"].startswith("23.1")
    from .clinic_urf import ALIASES
    versions = ALIASES["23.1.0" if legacy else cfg["version"]]
    from .cad_route import matched
    if (
        status["solver"] != "fluent"
        or status["route"] != "fluent_pyfluent"
        or status["precision"] != "double"
        or status["cores"] != 1
        or status["start_watchdog"] is not False
        or job["exit_code"] != 0
        or job["active_at_close"] != 0
        or job["closed_ns"] >= job["deadline_ns"]
        or status["worker_pid"] not in job["members"]
        or status["phase"] != "COMPLETE"
        or status["host"].casefold() != socket.gethostname().casefold()
        or ("program" in model and status.get("viscous")!=model["viscous"])
        or status.get("report_map")!=model.get("program",{}).get("spec",{}).get("report_map")
        or any(not math.isclose(status.get("inlet_kg_s",{}).get(k,0),v,rel_tol=1e-7)
               for k,v in model.get("layout",{}).get("inlet_kg_s",{}).items())
        or status["derived"] != model
        or status["solve_requested"] is not False
        or status["outputs"] != ["prepared.cas.h5"]
        or status.get("iterate_returned")
        or version not in versions
        or (cfg["version"]=="25.2" and status.get("api_version")!="0.40.1")
        or status["ui_mode"] != ("hidden_gui" if legacy else "no_gui")
        or status["coupled"] != ["Coupled", "Coupled"]
        or not matched(folder,status["mesh"],model)
        or not all(status["materials"].get(k) for k in ("water", solid))
        or not all(
            math.isclose(status[k], model[v], rel_tol=1e-7)
            for k, v in (
                ("heater", "bottom_w_m2"),
                ("inlet_k", "inlet_k"),
                ("velocity", "velocity_m_s"),
            )
        )
    ):
        raise ValueError("incomplete or mismatched channel build readback")
    case = folder / "prepared.cas.h5"
    if (
        case.is_symlink()
        or not case.stat().st_size
        or read(folder / "input.json") != cfg
    ):
        raise ValueError("missing or changed prepared input")
    return local_cases.fr._hash(case)


def prepare(root, folder, doc, plan, base, point, cfg, contract):
    env = os.environ
    if (
        env.get("PAPER2SIMU_EXECUTION_PROFILE") == local_cases.STRICT
        or env.get("PAPER2SIMU_REQUIRE_A04_GATE") == "1"
        or (
            env.get("PAPER2SIMU_COORDINATION_DB") and env.get("PAPER2SIMU_OPERATION_ID")
        )
    ):
        raise ValueError("managed tasks retain their original route")
    path = folder / ("build-" + digest([contract, point])[:24])
    path.mkdir(exist_ok=True)
    revision_assets.immutable(path / "input.json", encode(cfg).encode())
    fingerprint = local_cases.fr._hash(path / "input.json")
    # The build request binds the model JSON only. The formal revision binds the resulting Case separately.
    request = {
        "revision": dict(
            doc["revision"],
            parent_sha256=base["input_sha256"],
            input_sha256=fingerprint,
        )
    }
    req = path / ("build-request-" + digest(request)[:16] + ".json")
    revision_assets.immutable(req, encode(request).encode())
    route = plan.copy()
    case_revision.request(root, req, route, base, fingerprint)
    if route.get("version") != cfg["version"]:
        raise ValueError("original route changed")
    receipt = path / "prepared.json"
    if not receipt.exists() and not (path / "job.json").exists():
        with (path / "started.json").open("x", encoding="utf8") as f:
            f.write(
                encode(
                    {
                        "contract": contract,
                        "point": point,
                        "deadline_ns": base["deadline_ns"],
                    }
                )
            )
        if "after_prepared" in doc.get("improvement",{}):
            build(path,base["deadline_ns"],base["watch_end_tick"])
        else:
            build(path, base["deadline_ns"])
    if not receipt.exists():
        job = read(path / "job.json")
        stamp = check(path, cfg, job)
        if stamp == base["input_sha256"] or stamp in plan.get(
            "historical_case_hashes", []
        ):
            raise ValueError("unchanged or historical asset")
        item = {
            "point": point,
            "case": str(path / "prepared.cas.h5"),
            "sha256": stamp,
            "origin": "NEW_FROM_PAPER",
            "source": str(path / "status.json"),
            "parent_sha256": base["input_sha256"],
        }
        revision_assets.immutable(receipt, encode(item).encode())
    return recorded(folder, contract, point, base, cfg)


def recorded(folder, contract, point, base, cfg):
    path = folder / ("build-" + digest([contract, point])[:24])
    item = read(path / "prepared.json")
    job = read(path / "job.json")
    if (
        item["point"] != point
        or item["parent_sha256"] != base["input_sha256"]
        or item["case"] != str(path / "prepared.cas.h5")
        or ("watch_end_tick" in job and job["watch_end_tick"] != base["watch_end_tick"])
        or job["deadline_ns"] != base["deadline_ns"]
        or check(path, cfg, job) != item["sha256"]
    ):
        raise ValueError("changed prepared candidate")
    return item

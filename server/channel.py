"""Single rectangular water passage on a silicon base. SI, one local job."""
import argparse
import hashlib
import json
from pathlib import Path
import sys
import shutil
import os
import socket
import time

from .scientific_readback import number


def compile_case(p):
    if isinstance(p,dict) and "program" in p:
        from .geometry_program import compile_model
        return compile_model(p)
    if isinstance(p,dict) and "geometry" in p:
        from .array_geometry import summary
        data = compile_case({k:v for k,v in p.items() if k!="geometry"})
        return dict(data,geometry=p["geometry"],layout=summary(p))
    fields = "length_m width_m height_m base_m inlet_k re bottom_w_m2".split()
    if not isinstance(p,dict) or set(p)!=set(fields+["water","silicon","cells","iterations"]):
        raise ValueError("use the channel.json schema")
    for k in fields:
        number(p[k],True)
    for name,keys in (("water","rho mu cp k"),("silicon","rho cp k")):
        if not isinstance(p[name],dict) or set(p[name])!=set(keys.split()):
            raise ValueError("invalid material "+name)
        for v in p[name].values():
            number(v,True)
    cells = p["cells"]
    if not isinstance(cells,list) or len(cells)!=4 or any(type(n)!=int or n<1 for n in cells):
        raise ValueError("cells: nx,ny,fluid nz,solid nz")
    if type(p["iterations"])!=int or p["iterations"]<1:
        raise ValueError("positive iterations required")
    w,h = p["width_m"],p["height_m"]
    dh = number(2*w*h/(w+h),True)
    u = number(p["re"]*p["water"]["mu"]/(dh*p["water"]["rho"]),True)
    return dict(p,dh_m=dh,velocity_m_s=u,power_w=number(p["bottom_w_m2"]*w*p["length_m"],True),
                mass_kg_s=number(u*p["water"]["rho"]*w*h,True))


def heat_diagnostics(p, receipt):
    """Constant-property throughflow, relative to the upstream supply."""
    mass = receipt["outlet_kg_s"]
    supply = receipt["inlet_k"]
    rise = receipt["outlet_bulk_k"] - supply
    capacity = mass * p["water"]["cp"]
    return dict(
        bulk_rise_k=rise,
        advected_rise_w=capacity * rise,
        ideal_rise_at_target_flow_k=receipt["applied_w"] / (p["mass_kg_s"] * p["water"]["cp"]),
        mass_difference_kg_s=receipt["inlet_kg_s"] - mass,
    )


def write(name, data):
    path = Path(name)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(data,indent=2,allow_nan=False),encoding="utf8")
    tmp.replace(path)


METRICS = ("outlet_bulk_k","outlet_area_k","base_area_k","inlet_kg_s","outlet_kg_s","measured_re","applied_w")


def copy_solution(source, dest, cfg):
    manifest=json.loads((source/"manifest.json").read_bytes())

    def verified_json(name):
        data=(source/name).read_bytes()
        if hashlib.sha256(data).hexdigest()!=manifest["sha256"].get(name):
            raise ValueError("changed "+name)
        return json.loads(data)

    prior=verified_json("input.json")
    old=verified_json("status.json")
    if manifest["exit_code"]!=0 or prior["solve"] is not True or any(
            cfg[k]!=prior[k] for k in ("model","solver","version")):
        raise ValueError("expected matching completed solve")
    names=["result.mph"] if cfg["solver"]=="comsol" else ["result.cas.h5","result.dat.h5"]
    for name in names:
        path=dest/name
        shutil.copyfile(source/name,path)
        h=hashlib.sha256()
        with path.open("rb") as stream:
            for block in iter(lambda:stream.read(1048576),b""):
                h.update(block)
        if h.hexdigest()!=manifest["sha256"][name]:
            raise ValueError("changed "+name)
    return {k:old[k] for k in METRICS}


def worker():
    import traceback
    receipt = dict(phase="START",acceptance="NOT_EVALUATED")
    with open("worker.log","w",encoding="utf8",buffering=1) as log:
        sys.stdout = sys.stderr = log
        def update(phase,**details):
            receipt.update(phase=phase,**details)
            write("status.json",receipt)
            print(phase,flush=True)
        try:
            cfg=json.loads(Path("input.json").read_bytes())
            p=compile_case(cfg["model"])
            if ("geometry" in p or "program" in p) and cfg["solver"]!="fluent":
                raise ValueError("complex templates require Fluent, use bound Java for COMSOL")
            reload_only="compare" in cfg
            update("REOPENING" if reload_only else "BUILDING",solver=cfg["solver"],derived=p,
                   worker_pid=os.getpid(),host=socket.gethostname())
            if "program" in p and (cfg["solve"] or reload_only):
                raise ValueError("use ordinary workflow for program solves")
            if cfg["solver"]=="comsol":
                from .channel_comsol import build
            else:
                from .channel_fluent import build
            build(p,cfg,update)
            if reload_only:
                delta={k:number(receipt[k])-v for k,v in cfg["compare"].items()}
                update("FRESH_READ_RETURNED",delta=delta,additional_iterations=0,solve_requested=False)
                return
            expected=["prepared.mph"] if cfg["solver"]=="comsol" else ["prepared.cas.h5"]
            if cfg["solve"]:
                expected += ["result.mph"] if cfg["solver"]=="comsol" else ["result.cas.h5","result.dat.h5"]
            if any(not Path(n).stat().st_size for n in expected):
                raise ValueError("empty native checkpoint")
            if cfg["solve"]:
                receipt["thermal"] = heat_diagnostics(p, receipt)
            update("COMPLETE",outputs=expected,solve_requested=cfg["solve"])
        except BaseException as e:
            traceback.print_exc()
            update("FAILED",last_phase=receipt["phase"],error=str(e)[:1000])
            raise


def entry():
    # Dedicated worker only. Vendor sessions have been closed in finally.
    # JPype shutdown may otherwise wait forever for vendor threads.
    import os
    try:
        worker()
    except BaseException:
        os._exit(1)
    os._exit(0)


def main(argv):
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("solver",choices=["comsol","fluent"])
    parser.add_argument("model",type=Path)
    parser.add_argument("output",type=Path)
    mode=parser.add_mutually_exclusive_group()
    mode.add_argument("--solve",action="store_true")
    mode.add_argument("--reopen-from",type=Path,help="read a copy of this channel solve in a fresh process")
    parser.add_argument("--urf",type=Path,help="Explicit URF JSON for a fresh Fluent build only")
    parser.add_argument("--version")
    parser.add_argument("--timeout",type=int,default=600)
    parser.add_argument("--fixture-stop-after",type=int,help="shorten fixture deadline once solve starts (seconds)")
    args=parser.parse_args(argv)
    if os.environ.get("P2S_R4")=="1" and (args.solve or args.urf):
        parser.error("HOLD_APPROVAL use the signed R4 workflow")
    if args.solver == "fluent" and args.version is None:
        from .vendor_connect import PC7, PC8
        args.version = {PC7:"24.2",PC8:"23.1.0"}.get(socket.gethostname().upper())
    model=json.loads(args.model.read_text(encoding="utf-8-sig"))
    compile_case(model)
    if args.fixture_stop_after is not None and (not args.solve or args.fixture_stop_after<1):
        parser.error("fixture stop needs --solve and positive seconds")
    if args.timeout<1:
        parser.error("positive timeout required")
    from .windows_job import OwnedJob
    folder=args.output.resolve()
    folder.mkdir(parents=True,exist_ok=False)
    cfg=dict(model=model,solver=args.solver,version=args.version,solve=args.solve,timeout=args.timeout)
    if args.urf:
        from .clinic_urf import validate
        if args.reopen_from:parser.error("URF cannot modify a reopen")
        cfg["urf"]=json.loads(args.urf.read_text(encoding="utf-8-sig"))
        validate(cfg)
    if args.reopen_from:
        cfg["compare"]=copy_solution(args.reopen_from.resolve(),folder,cfg)
    (folder/"input.json").write_text(json.dumps(cfg,indent=2),encoding="utf8")
    root=Path(__file__).resolve().parents[1]
    cmd=[sys.executable,"-B",*(["-P"] if sys.version_info>=(3,11) else []),"-c",
         "import sys;sys.path.insert(0,sys.argv[1]);from server.channel import entry;entry()",str(root)]
    job=OwnedJob(cmd,str(folder),before_create=lambda:None)
    start=time.monotonic()
    started_ns=time.time_ns()
    deadline=start+args.timeout
    armed_ns=None
    pids=set()
    stop_ns=None
    stop_phase=None
    code=1
    try:
        job.resume()
        while job.active():
            if args.fixture_stop_after and armed_ns is None:
                try:
                    phase=json.loads((folder/"status.json").read_bytes()).get("phase")
                except (OSError,ValueError):
                    phase=None
                if phase in ("ITERATE_CALL_STARTED","STUDY_CALL_STARTED"):
                    armed_ns=time.time_ns()
                    deadline=min(deadline,time.monotonic()+args.fixture_stop_after)
            if time.monotonic()>=deadline:
                stop_ns=time.time_ns()
                job.terminate()
                until=time.monotonic()+5
                while job.active() and time.monotonic()<until:
                    time.sleep(.02)
                break_at=folder/"status.json"
                if break_at.is_file():
                    stop_phase=json.loads(break_at.read_bytes()).get("phase")
                code=124
                break
            pids.update(job.member_pids())
            time.sleep(min(.2,max(0,deadline-time.monotonic())))
        else:
            code=job.exit_code()
    finally:
        try:
            active_at_close=job.active()
            closed_ns=time.time_ns()
        finally:
            job.close()
    outputs={}
    for f in folder.iterdir():
        if f.is_file() and f.suffix in (".json",".mph",".h5",".msh"):
            h=hashlib.sha256()
            with f.open("rb") as stream:
                for block in iter(lambda:stream.read(1048576),b""):
                    h.update(block)
            outputs[f.name]=h.hexdigest()
    result=dict(exit_code=code,elapsed_s=time.monotonic()-start,sha256=outputs,
                supervisor_pid=os.getpid(),worker_pid=job.pid,worker_created=job.created_at,
                observed_job_pids=sorted(pids),started_ns=started_ns,
                armed_ns=armed_ns,fixture_deadline_ns=started_ns+round((deadline-start)*10**9),stop_requested_ns=stop_ns,
                last_worker_phase_at_timeout=stop_phase,active_at_close=active_at_close,
                job_checked_ns=closed_ns,clock="FIXTURE_ONLY")
    (folder/"manifest.json").write_text(json.dumps(result,indent=2))
    print(folder,code)
    return code

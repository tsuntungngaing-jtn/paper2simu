"""Single rectangular water passage on a silicon base. SI, one local job."""
import argparse
import hashlib
import json
from pathlib import Path
import sys
import time

from .scientific_readback import number


def compile_case(p):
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
            update("BUILDING",solver=cfg["solver"],derived=p)
            if cfg["solver"]=="comsol":
                from .channel_comsol import build
            else:
                from .channel_fluent import build
            build(p,cfg,update)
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
    parser.add_argument("--solve",action="store_true")
    parser.add_argument("--version")
    parser.add_argument("--timeout",type=int,default=600)
    args=parser.parse_args(argv)
    model=json.loads(args.model.read_text(encoding="utf-8-sig"))
    compile_case(model)
    if args.timeout<1:
        parser.error("positive timeout required")
    from .windows_job import OwnedJob
    folder=args.output.resolve()
    folder.mkdir(parents=True,exist_ok=False)
    cfg=dict(model=model,solver=args.solver,version=args.version,solve=args.solve,timeout=args.timeout)
    (folder/"input.json").write_text(json.dumps(cfg,indent=2),encoding="utf8")
    root=Path(__file__).resolve().parents[1]
    cmd=[sys.executable,"-B",*(["-P"] if sys.version_info>=(3,11) else []),"-c",
         "import sys;sys.path.insert(0,sys.argv[1]);from server.channel import entry;entry()",str(root)]
    job=OwnedJob(cmd,str(folder),before_create=lambda:None)
    start=time.monotonic()
    code=1
    try:
        job.resume()
        while job.active():
            if time.monotonic()-start>=args.timeout:
                job.terminate()
                code=124
                break
            time.sleep(.2)
        else:
            code=job.exit_code()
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
    result=dict(exit_code=code,elapsed_s=time.monotonic()-start,sha256=outputs)
    (folder/"manifest.json").write_text(json.dumps(result,indent=2))
    print(folder,code)
    return code

"""Choose CAD for measurable inlet error. No score or solver failure can select CAD."""
import hashlib
import math


def installed():
    # Check available tooling without starting any vendor software.
    try:
        import winreg
        from importlib.util import find_spec
        return bool(winreg.QueryValue(winreg.HKEY_CLASSES_ROOT,r"SldWorks.Application\CLSID")
                    and all(find_spec(x) for x in ("pythoncom","win32com","gmsh")))
    except (ImportError,OSError):
        return False


def facets(spec):
    n=20
    while n<=96:
        theta=math.tau/n
        if 1-math.sin(theta)/theta<spec.get("cad_area_tol",.02):
            return n
        n+=4
    raise ValueError("requested area accuracy exceeds supported circle resolution")


def choose(program,layout):
    s=program["spec"]
    policy=s.get("cad_backend","auto")
    if policy not in ("auto","structured","solidworks"):
        raise ValueError("unknown geometry backend")
    if policy=="structured":
        return None
    rules=[k for k,r in s.get("bindings",{}).items() if r.get("primitive")=="fluid_cylinder"
           and r.get("argument")==2 and type(r.get("count")) is int and r["count"]>0
           and r.get("end_z")==s["extent_mm"][2] and s["inlet_face"]=="z+"]
    if rules and sum(s["bindings"][k]["count"] for k in rules)==s["inlet_count"]:
        groups=[(program["parameters"][k],s["bindings"][k]["count"]) for k in rules]
        diameter=min(d for d,n in groups)
        exact=math.fsum(math.pi*(d/2)**2*n for d,n in groups)
    elif "fixed_inlet" in s:
        ref=s["fixed_inlet"]
        exact=ref["area_mm2"]
        if not ref.get("source") or type(exact) not in (int,float) or not 0<exact<math.inf:
            raise ValueError("need a sourced fixed inlet area")
        diameter=2*math.sqrt(exact/(s["inlet_count"]*math.pi))
    elif policy=="solidworks":
        raise ValueError("need bound circular top inlets or sourced fixed inlet area")
    else:
        return None
    actual=layout["inlet_area_m2"]*1e6
    error=abs(actual/exact-1)
    tol=s.get("cad_area_tol",.02)
    if not 0<tol<1:
        raise ValueError("invalid geometry tolerance")
    if policy=="auto" and error<=tol:
        return None
    facets(s)
    return dict(backend="solidworks",trigger="inlet_area" if error>tol else "explicit",
                diameter_mm=diameter,analytic_mm2=exact,structured_mm2=actual,relative_error=error)


def stamp(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def generate(p,path):
    from . import sw_native,cad_mesh
    directory=path.resolve().parent
    program=p["program"]
    routing=p["cad"]
    native=sw_native.export(program,directory)
    points,solid,fluid,volume=cad_mesh.triangulate(directory/"core.step",
        program["spec"]["extent_mm"],routing["diameter_mm"],native["solid_mm3"],segments=facets(program["spec"]))
    stats=cad_mesh.write(path,points,solid,fluid,program["spec"],routing["analytic_mm2"])
    hashes={name:stamp(directory/name) for name in ("core.SLDPRT","core.step",path.name)}
    return dict(stats,native=native,volume_mm3=volume,sha256=hashes,route=routing)


def matched(folder,mesh,model):
    if "cad" not in model:
        nx,ny,nf,ns=model["cells"]
        return mesh["cells"]==nx*ny*(nf+ns)-model.get("layout",{}).get("void_cells",0) and ("layout" not in model or
            (mesh.get("layout")==model["layout"] and mesh.get("contact_faces",0)>0))
    error=abs(mesh["areas_mm2"]["inlet"]/model["cad"]["analytic_mm2"]-1)
    return (math.isclose(error,mesh["inlet_relative_error"],abs_tol=1e-12)
            and mesh["route"]==model["cad"] and mesh["native"]["reopened"] is True
            and mesh["cells"]==mesh["fluid_tets"]+mesh["solid_tets"] and mesh["contact_faces"]>0
            and mesh["inlet_relative_error"]<model["program"]["spec"].get("cad_area_tol",.02)
            and all(stamp(folder/n)==mesh["sha256"][n] for n in ("core.SLDPRT","core.step","channel.msh")))

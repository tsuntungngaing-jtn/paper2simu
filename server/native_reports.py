"""Explicit Fluent SI report routes for built and independently reopened cases."""
import re

# group, report type, field, zone selector, SI unit
KINDS = {
    "temperature": ("surface", "surface-areaavg", "temperature", "surface_names", "K"),
    "pressure": ("surface", "surface-areaavg", "pressure", "surface_names", "Pa"),
    "fluid_temperature": ("volume", "volume-average", "temperature", "cell_zones", "K"),
    "mass_temperature": ("surface", "surface-massavg", "temperature", "surface_names", "K"),
    "mass": ("flux", "flux-massflow", None, "boundaries", "kg/s"),
    "heat": ("flux", "flux-heattransfer", None, "boundaries", "W"),
    "area": ("surface", "surface-area", None, "surface_names", "m2"),
}


def validate(routes, names):
    if not isinstance(routes, dict) or not routes or set(routes)!=set(names) or len(names)!=len(routes):
        raise ValueError("expected exactly one mapping per native report")
    for name,r in routes.items():
        if (not re.fullmatch("[a-z][a-z0-9_-]*",name) or set(r)!={"kind","zones","unit"}
                or r["kind"] not in KINDS or r["unit"]!=KINDS[r["kind"]][-1]
                or not isinstance(r["zones"],list) or not r["zones"]
                or not all(isinstance(z,str) and z.strip() for z in r["zones"])
                or len(set(r["zones"]))!=len(r["zones"])
                or any(z+"-shadow" in r["zones"] for z in r["zones"])):
            raise ValueError("invalid native mapping "+name)


def compatible(plan, model, legacy):
    if (model.get("viscous")=="sst" or plan.get("viscous")=="sst") and plan.get("viscous")!=model.get("viscous"):
        return False
    spec=model.get("program",{}).get("spec",{})
    if any(plan.get(k)!=spec.get(k) for k in ("water_table","void_wall")):
        return False
    routes=model.get("program",{}).get("spec",{}).get("report_map")
    if routes is None:
        return "report_map" not in plan and set(plan["reports"])<=legacy
    validate(routes,plan["reports"])
    return routes==plan.get("report_map")


def configure(reports, routes, create=False):
    validate(routes,list(routes))
    for name,r in routes.items():
        group,kind,field,slot,_=KINDS[r["kind"]]
        collection=getattr(reports,group)
        if create:
            collection[name]={}
        item=collection[name]
        if create:
            item.report_type.set_state(kind)
            if field:
                item.field.set_state(field)
            getattr(item,slot).set_state(r["zones"])
        if (item.report_type.get_state()!=kind or (field and item.field.get_state()!=field)
                or sorted(getattr(item,slot).get_state())!=sorted(r["zones"])):
            raise ValueError("native report definition changed "+name)


def verify_void(settings,zone):
    wall=settings.setup.boundary_conditions.wall[zone]
    if (wall.momentum.shear_condition.get_state()!="No Slip"
            or wall.momentum.wall_motion.get_state()!="Stationary Wall"
            or wall.thermal.thermal_condition.get_state()!="Heat Flux"
            or wall.thermal.heat_flux.value.get_state()!=0):
        raise ValueError("expected stationary adiabatic no-slip wall "+zone)


def verify(settings,plan):
    if "void_wall" in plan:
        verify_void(settings,plan["void_wall"])
    from .material_study import verify_water
    verify_water(settings,plan)
    if "report_map" in plan:
        validate(plan["report_map"],plan["reports"])
        configure(settings.solution.report_definitions,plan["report_map"])
    if plan.get("viscous")=="sst":
        sst(settings.setup.models.viscous)


def sst(visc,create=False):
    if create:
        visc.model.set_state("k-omega")
        visc.k_omega_model.set_state("sst")
    if visc.model.get_state()!="k-omega" or visc.k_omega_model.get_state()!="sst":
        raise ValueError("SST readback mismatch")

from pathlib import Path
import re
import math
from .channel_mesh import write_mesh


def build(p,cfg,update):
    import ansys.fluent.core as pyfluent
    path=Path("channel.msh").resolve()
    update("MESH_CREATED",mesh=write_mesh(p,path))
    session=pyfluent.launch_fluent(product_version=cfg["version"],mode="solver",
        dimension=3,precision="double",processor_count=1,ui_mode="no_gui",
        cwd=str(path.parent),start_timeout=90,start_watchdog=False)
    try:
        run(session,p,cfg,update,path)
    finally:
        session.exit()
    if cfg["solve"]:
        log=Path("worker.log").read_text(encoding="utf8",errors="replace")
        match=re.search(r"!\s+(\d+) solution is converged",log)
        update("SOLVER_RETURNED",convergence="REPORTED" if match else "NOT_CONFIRMED",
               converged_at=int(match[1]) if match else None)


def run(session,p,cfg,update,path):
    s=session.settings
    s.file.read_mesh(file_name=str(path))
    s.mesh.check()
    setup=s.setup
    setup.models.energy.enabled.set_state(True)
    setup.models.viscous.model.set_state("laminar")
    zones=setup.cell_zone_conditions
    bc=setup.boundary_conditions
    walls=bc.wall.get_object_names()
    if not {"contact","contact-shadow","heater"}<=set(walls):
        raise ValueError("mesh did not create full CHT pair")
    update("IMPORTED",version=str(session.get_fluent_version()),walls=list(walls))
    materials={}
    for kind,zone,name in [("fluid","liquid","water"),("solid","base","silicon")]:
        group=getattr(setup.materials,kind)
        group[name]={}
        mat=group[name]
        mat.chemical_formula.set_state("si" if name=="silicon" else "h2o")
        for key,prop in dict(k="thermal_conductivity",rho="density",mu="viscosity",cp="specific_heat").items():
            if key in p[name]:
                setting=getattr(mat,prop)
                setting.value.set_state(p[name][key])
                if not math.isclose(setting.value.get_state(),p[name][key],rel_tol=1e-8):
                    raise ValueError("material mismatch: "+prop)
        region=getattr(zones,kind)[zone]
        region.general.material.set_state(name)
        if region.general.material.get_state()!=name:
            raise ValueError("wrong material")
        materials[name]=mat.get_state()
        print(materials[name])
    entry=bc.velocity_inlet["inlet"]
    print(entry.thermal.get_state())
    momentum=entry.momentum
    vel=momentum.velocity_magnitude if hasattr(momentum,"velocity_magnitude") else momentum.velocity
    vel.value.set_state(p["velocity_m_s"])
    entry.thermal.temperature.value.set_state(p["inlet_k"])
    heater=bc.wall["heater"].thermal
    heater.heat_flux.value.set_state(p["bottom_w_m2"])
    pairs=[bc.wall[n].thermal.thermal_condition.get_state() for n in ("contact","contact-shadow")]
    if pairs!=["Coupled","Coupled"]:
        raise ValueError("not coupled")
    reports=s.solution.report_definitions
    equations=s.solution.monitor.residual.equations
    equations["energy"].absolute_criteria.set_state(1e-10)
    names=[]
    for name,zone in [("qinlet","inlet"),("qoutlet","outlet"),("qheater","heater")]:
        reports.flux[name]={}
        reports.flux[name].report_type.set_state("flux-heattransfer")
        reports.flux[name].boundaries.set_state([zone])
        names.append(name)
    for name,surface,field in [("tin","inlet","temperature"),("tout","outlet","temperature"),
                               ("bulk","outlet","temperature"),("tbase","heater","temperature"),("pin","inlet","pressure")]:
        reports.surface[name]={}
        item=reports.surface[name]
        item.report_type.set_state("surface-massavg" if name=="bulk" else "surface-areaavg")
        item.field.set_state(field)
        item.surface_names.set_state([surface])
        names.append(name)
    for name,zone in [("heatarea","heater"),("pairarea","contact")]:
        reports.surface[name]={}
        reports.surface[name].report_type.set_state("surface-area")
        reports.surface[name].surface_names.set_state([zone])
        names.append(name)
    for name,zone in [("minput","inlet"),("moutput","outlet")]:
        reports.flux[name]={}
        reports.flux[name].boundaries.set_state([zone])
        names.append(name)
    s.file.write_case(file_name=str(path.parent/"prepared.cas.h5"))
    update("PREPARED",energy_criterion=equations["energy"].absolute_criteria.get_state(),materials=materials,coupled=pairs,velocity=vel.value.get_state(),
           heater=heater.heat_flux.value.get_state(),inlet_k=entry.thermal.temperature.value.get_state())
    if not cfg["solve"]:
        return
    s.solution.initialization.hybrid_initialize()
    s.solution.run_calculation.iterate(iter_count=p["iterations"])
    case=str(path.parent/"result.cas.h5")
    s.file.write_case_data(file_name=case)
    update("SAVED")
    s.file.read_case_data(file_name=case)
    raw=s.solution.report_definitions.compute(report_defs=names)
    print(raw)
    row={k:v for item in raw for k,v in item.items()}
    def value(key):
        return float(row[key][0])
    mass=value("minput")
    update("REOPENED",net_heat_in_w=sum(value(n) for n in ("qinlet","qoutlet","qheater")),reports=raw,measured_re=mass*p["dh_m"]/(p["width_m"]*p["height_m"]*p["water"]["mu"]),
           inlet_kg_s=mass,outlet_kg_s=-value("moutput"),outlet_bulk_k=value("bulk"),
           outlet_area_k=value("tout"),base_area_k=value("tbase"),
           applied_w=value("heatarea")*s.setup.boundary_conditions.wall["heater"].thermal.heat_flux.value.get_state())

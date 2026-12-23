from pathlib import Path
import re
import math
from .channel_mesh import write_mesh


def _v231(version):
    return str(version) in ("23.1", "23.1.0", "231", "2023 R1", "2023R1")


def _configure_zone(mat, region, name, properties, legacy, variable=False, rows=None):
    # In 23.1 the formula label may be absent. Never skip properties or zone readback.
    if not legacy:
        mat.chemical_formula.set_state({"silicon":"si","copper":"cu","water":"h2o"}[name])
    for key,prop in dict(k="thermal_conductivity",rho="density",mu="viscosity",cp="specific_heat").items():
        if key in properties:
            setting=getattr(mat,prop)
            if variable:
                from .material_study import configure
                configure(mat,key,setting,rows,legacy=legacy)
                continue
            setting.value.set_state(properties[key])
            if not math.isclose(setting.value.get_state(),properties[key],rel_tol=1e-8):
                raise ValueError("material mismatch: "+prop)
    material = region.material if legacy else region.general.material
    material.set_state(name)
    if material.get_state()!=name:
        raise ValueError("wrong material")


def build(p,cfg,update):
    import ansys.fluent.core as pyfluent
    if "urf" in cfg:
        from .clinic_urf import validate
        validate(cfg)
    from .clinic_urf import release, PROFILES, ALIASES
    if cfg["version"]=="25.2" and getattr(pyfluent,"__version__",None)!=PROFILES["25.2"][1]:
        raise ValueError("unverified Fluent 25.2 API")
    path=Path("channel.msh").resolve()
    if "compare" not in cfg:
        update("MESH_CREATED",mesh=write_mesh(p,path))
    ui = "hidden_gui" if _v231(cfg["version"]) else "no_gui"
    session=pyfluent.launch_fluent(product_version=cfg["version"],mode="solver",
        dimension=3,precision="double",processor_count=1,ui_mode=ui,
        cwd=str(path.parent),start_timeout=90,start_watchdog=False)
    try:
        if cfg["version"]=="25.2" and release(session.get_fluent_version()) not in ALIASES["25.2"]:
            raise ValueError("unexpected Fluent version")
        update("CONNECTED",ui_mode=ui,route="fluent_pyfluent",api_version=getattr(pyfluent,"__version__",None),
               observed_version=release(session.get_fluent_version()),cores=1,precision="double",start_watchdog=False)
        if "compare" in cfg:
            read_pair(session.settings,p,update,str(path.parent/"result.cas.h5"),"FRESH",legacy=_v231(cfg["version"]))
        else:
            run(session,p,cfg,update,path)
    finally:
        session.exit()
    if cfg["solve"]:
        log=Path("worker.log").read_text(encoding="utf8",errors="replace")
        match=re.search(r"!\s+(\d+) solution is converged",log)
        update("SOLVER_RETURNED",convergence="REPORTED" if match else "NOT_CONFIRMED",
               converged_at=int(match[1]) if match else None)


def run(session,p,cfg,update,path):
    legacy=_v231(cfg["version"])
    s=session.settings
    update("READING_MESH")
    s.file.read_mesh(file_name=str(path))
    s.mesh.check()
    setup=s.setup
    setup.models.energy.enabled.set_state(True)
    from .native_reports import configure,sst,selector
    if p.get("viscous")=="sst":
        sst(setup.models.viscous,True)
        update("VISCOUS",viscous="sst")
    elif p.get("viscous")=="realizable":
        visc=setup.models.viscous
        visc.model.set_state("k-epsilon")
        visc.k_epsilon_model.set_state("realizable")
        if visc.model.get_state()!="k-epsilon" or visc.k_epsilon_model.get_state()!="realizable":
            raise ValueError("viscous model mismatch")
        update("VISCOUS",viscous="realizable")
    else:
        setup.models.viscous.model.set_state("laminar")
        if "program" in p:
            if setup.models.viscous.model.get_state()!="laminar":
                raise ValueError("viscous model mismatch")
            update("VISCOUS",viscous="laminar")
    zones=setup.cell_zone_conditions
    bc=setup.boundary_conditions
    walls=bc.wall.get_object_names()
    if not {"contact","contact-shadow","heater"}<=set(walls):
        raise ValueError("mesh did not create full CHT pair")
    update("IMPORTED",version=str(session.get_fluent_version()),walls=list(walls))
    materials={}
    from .material_study import frozen_water
    rows=frozen_water(p.get("program",{}).get("spec",{}))
    for kind,zone,name in [("fluid","liquid","water"),("solid","base","silicon")]:
        from .material_study import profile
        code=profile(p)
        slot=name
        if code>=3 and kind=="solid":
            name="copper"
        group=getattr(setup.materials,kind)
        group[name]={}
        mat=group[name]
        region=getattr(zones,kind)[zone]
        _configure_zone(mat, region, name, p[slot], _v231(cfg["version"]),kind=="fluid" and code in (2,4),rows)
        materials[name]=mat.get_state()
        print(materials[name])
    ports=p.get("layout",{}).get("zones",{})
    inlets=[k for k,r in ports.items() if r["role"]=="inlet"] or ["inlet"]
    rates=p.get("layout",{}).get("inlet_kg_s")
    group=bc.mass_flow_inlet if rates else bc.velocity_inlet
    if ports:
        outlets=[k for k,r in ports.items() if r["role"]=="outlet"]
        if (set(inlets)!=set(group.get_object_names()) or
                set(outlets)!=set(bc.pressure_outlet.get_object_names())):
            raise ValueError("port import mismatch")
    measured={}
    for inlet in inlets:
        entry=group[inlet]
        momentum=entry if legacy else entry.momentum
        if rates:
            vel=entry.mass_flow if legacy else momentum.mass_flow_rate
            temp=entry.t0 if legacy else entry.thermal.total_temperature
            target=rates[inlet]
        else:
            if legacy:
                vel,temp=entry.vmag,entry.t
            else:
                vel=momentum.velocity_magnitude if hasattr(momentum,"velocity_magnitude") else momentum.velocity
                temp=entry.thermal.temperature
            target=p["velocity_m_s"]
        vel.value.set_state(target)
        temp.value.set_state(p["inlet_k"])
        measured[inlet]=vel.value.get_state()
        if (not math.isclose(measured[inlet],target,rel_tol=1e-7)
                or not math.isclose(temp.value.get_state(),p["inlet_k"],rel_tol=1e-7)):
            raise ValueError("inlet readback mismatch")
    if rates:
        update("MASS_INLETS",inlet_kg_s=measured)
        speed=sum(measured.values())/(p["layout"]["inlet_area_m2"]*p["water"]["rho"])
    else:
        speed=vel.value.get_state()
    spec=p.get("program",{}).get("spec",{})
    if "solid_boxes_mm" in spec and p["layout"]["fluid_void_m2"]:
        from .native_reports import verify_void
        verify_void(s,spec.get("void_wall","outer"),legacy=legacy)
    heater=bc.wall["heater"].q if legacy else bc.wall["heater"].thermal.heat_flux
    heater.value.set_state(p["bottom_w_m2"])
    pairs=[(bc.wall[n].thermal_bc if legacy else bc.wall[n].thermal.thermal_condition).get_state()
           for n in ("contact","contact-shadow")]
    if pairs!=["Coupled","Coupled"]:
        raise ValueError("not coupled")
    reports=s.solution.report_definitions
    # 23.1 does not expose monitor.residual through this settings API.
    equations=None if legacy else s.solution.monitor.residual.equations
    routes=p.get("program",{}).get("spec",{}).get("report_map")
    if routes is not None:
        configure(reports,routes,True,legacy=legacy)
        update("REPORTS",report_map=routes)
    else:
        if p.get("program",{}).get("spec",{}).get("study_reports") is True:
            # Paper studies retain the solver's residual criteria. Record them before solving.
            update("STUDY_RESIDUALS",criteria=None if legacy else equations.get_state())
            for name,kind,zone,field in (
                    ("pout","surface-areaavg","outlet","pressure"),
                    ("tmax","surface-facetmax","heater","temperature"),
                    ("tmin","surface-facetmin","heater","temperature")):
                reports.surface[name]={}
                item=reports.surface[name]
                item.report_type.set_state(kind)
                item.field.set_state(field)
                item.surface_names.set_state([zone])
            reports.volume["fluidvolume"]={}
            volume=reports.volume["fluidvolume"]
            volume.report_type.set_state("volume-zonevol")
            getattr(volume,selector("volume","cell_zones",legacy)).set_state(["liquid"])
        elif not legacy:
            equations["energy"].absolute_criteria.set_state(1e-10)
        for name,zone in [("qinlet","inlet"),("qoutlet","outlet"),("qheater","heater")]:
            reports.flux[name]={}
            reports.flux[name].report_type.set_state("flux-heattransfer")
            getattr(reports.flux[name],selector("flux","boundaries",legacy)).set_state([zone])
        for name,surface,field in [("tin","inlet","temperature"),("tout","outlet","temperature"),
                                   ("bulk","outlet","temperature"),("tbase","heater","temperature"),("pin","inlet","pressure")]:
            reports.surface[name]={}
            item=reports.surface[name]
            item.report_type.set_state("surface-massavg" if name=="bulk" else "surface-areaavg")
            item.field.set_state(field)
            item.surface_names.set_state([surface])
        for name,zone in [("heatarea","heater"),("pairarea","contact")]:
            reports.surface[name]={}
            reports.surface[name].report_type.set_state("surface-area")
            reports.surface[name].surface_names.set_state([zone])
        for name,zone in [("minput","inlet"),("moutput","outlet")]:
            reports.flux[name]={}
            getattr(reports.flux[name],selector("flux","boundaries",legacy)).set_state([zone])
    if "urf" in cfg:
        import ansys.fluent.core as api
        from .clinic_urf import apply
        apply(session,cfg,api.__version__,update)
    prepared=str(path.parent/"prepared.cas.h5")
    if legacy:
        s.file.write(file_type="case",file_name=prepared)
    else:
        s.file.write_case(file_name=prepared)
    if "urf" in cfg:
        from .clinic_urf import zero
        update("URF_SAVED",urf_save_iteration=zero(session))
    update("PREPARED",energy_criterion=None if legacy else equations["energy"].absolute_criteria.get_state(),materials=materials,coupled=pairs,velocity=speed,
           heater=heater.value.get_state(),inlet_k=temp.value.get_state())
    if not cfg["solve"]:
        return
    s.solution.initialization.hybrid_initialize()
    update("ITERATE_CALL_STARTED")
    s.solution.run_calculation.iterate(iter_count=p["iterations"])
    update("ITERATE_RETURNED",iterate_returned=True)
    case=str(path.parent/"result.cas.h5")
    update("SAVE_CALL_STARTED")
    if legacy:
        from .round_events import save231
        save231(session,case)
    else:
        s.file.write_case_data(file_name=case)
    update("SAVED",save_returned=True)
    read_pair(s,p,update,case,"SAME",legacy=legacy)


def read_pair(s,p,update,case,mode,*,legacy=False):
    names=["qinlet","qoutlet","qheater","tin","tout","bulk","tbase","pin","heatarea","pairarea","minput","moutput"]
    s.file.read_case_data(file_name=case)
    update("PAIR_RELOADED",reopen_session=mode,additional_iterations=0)
    raw=s.solution.report_definitions.compute(report_defs=names)
    print(raw)
    wall=s.setup.boundary_conditions.wall["heater"]
    row={k:v for item in raw for k,v in item.items()}
    def value(key):
        return float(row[key][0])
    mass=value("minput")
    update("REOPENED",net_heat_in_w=sum(value(n) for n in ("qinlet","qoutlet","qheater")),reports=raw,measured_re=mass*p["dh_m"]/(p["width_m"]*p["height_m"]*p["water"]["mu"]),
           inlet_kg_s=mass,outlet_kg_s=-value("moutput"),outlet_bulk_k=value("bulk"),
           outlet_area_k=value("tout"),base_area_k=value("tbase"),
           applied_w=value("heatarea")*(wall.q if legacy else wall.thermal.heat_flux).value.get_state())

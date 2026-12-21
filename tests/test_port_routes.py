"""Offline, synthetic construction and normal task entry."""
import json
from pathlib import Path
from unittest.mock import MagicMock
import pytest
from server import channel, channel_mesh, program_author, native_reports, score_binding, science_review
from test_score_binding import fixture


def route(kind,unit,*zones):
    return dict(kind=kind,zones=list(zones),unit=unit)


def model(**overrides):
    spec=dict(extent_mm=[6,4,4],grid=[6,4,4],base_mm=1,heater_mm=[1,5,.75,3.25],
              edges_mm=dict(y=[0,.75,2,3.25,4]),parameters=[],
              boundaries={s:dict(role=r,zone=z,count=n) for s,r,z,n in [
                  ("x-","inlet","left",1),("x+","inlet","right",1),("z+","outlet","top",2)]},
              inlet_kg_s=dict(left=.001,right=.002),
              report_map=dict(pin=route("pressure","Pa","left","right"),
                              pout=route("pressure","Pa","top")),
              water=dict(rho=1000,cp=4200,mu=.001,k=.6),
              profile=3,fixed_solid="copper",silicon=dict(rho=8960,cp=385,k=388),
              inlet_k=293,bottom_w_m2=1e6,viscous="sst",iterations=20)
    spec.update(overrides)
    script="fluid_box(0,6,.75,3.25,1,2)\nfluid_box(1,2,.75,3.25,2,4)\nfluid_box(4,5,.75,3.25,2,4)"
    return channel.compile_case(program_author.model(spec,script,{})[0])


def test_ports(tmp_path):
    p=model()
    assert p["mass_kg_s"]==pytest.approx(.003)
    assert p["layout"]["inlet_area_m2"]==pytest.approx(5e-6)
    assert p["power_w"]==pytest.approx(10) and p["silicon"]["k"]==388
    dest=tmp_path/"channel.msh"
    channel_mesh.write_mesh(p,dest)
    data=dest.read_text()
    for label in ("mass-flow-inlet left","mass-flow-inlet right","pressure-outlet top","wall heater","wall baseouter"):
        assert label in data
    assert native_reports.compatible(dict(viscous="sst",reports=["pin","pout"],report_map=p["program"]["spec"]["report_map"]),p,set())


@pytest.mark.parametrize("change",[dict(heater_mm=[1,5,1.1,3]),dict(inlet_kg_s=dict(left=.001)),
                                  dict(boundaries={}),dict(viscous="unknown"),dict(velocity_m_s=1)])
def test_invalid(change):
    with pytest.raises(ValueError):
        model(**change)


def test_sst_and_reports():
    reports=MagicMock()
    visc=MagicMock()
    def setting(obj):
        obj.set_state.side_effect=lambda x:setattr(obj.get_state,"return_value",x)
    for f in (visc.model,visc.k_omega_model):
        setting(f)
    native_reports.sst(visc,True)
    visc.k_omega_model.get_state.return_value="standard"
    with pytest.raises(ValueError):
        native_reports.sst(visc)
    tf=reports.volume["tf"]
    for f in (tf.report_type,tf.field,tf.cell_zones):
        setting(f)
    routes=dict(tf=route("fluid_temperature","K","water"))
    native_reports.configure(reports,routes,True)
    native_reports.configure(reports,routes)
    tf.cell_zones.get_state.return_value=["solid"]
    with pytest.raises(ValueError):
        native_reports.configure(reports,routes)


@pytest.mark.parametrize("change",["ok","draft","wrong_unit","wrong_mean","shadow","wrong_sha","wrong_round"])
def test_round_binding(tmp_path,change):
    task,binding,plan,metrics=fixture(tmp_path)
    routes=dict(wall_avg=route("temperature","K","contact"),
                bulk=route("fluid_temperature","K","water-channel"),
                p1=route("pressure","Pa","inlet"),p2=route("pressure","Pa","outlet"))
    if change=="wrong_unit": routes["bulk"]["unit"]="C"
    if change=="wrong_mean": routes["bulk"]["kind"]="mass_temperature"
    if change=="shadow": routes["wall_avg"]["zones"].append("contact-shadow")
    if change=="wrong_round": (tmp_path/"selection.json").write_text('{"round_id":"test","paper_sha256":"x","authorized":false}')
    doc=json.loads(task.read_bytes())
    del doc["round_evidence"],doc["score_binding"]
    doc["autonomy"]=dict(authorized=True,trial_policy="response-v1")
    task.write_text(json.dumps(doc))
    folder=tmp_path/"build"
    folder.mkdir()
    (tmp_path/plan["case"]).rename(folder/"prepared.cas.h5")
    plan.update(case="build/prepared.cas.h5",report_map=routes)
    (tmp_path/"plan.json").write_text(json.dumps(plan))
    binding.write_text(json.dumps(dict(json.loads(binding.read_bytes()),report_map=routes)))
    if change=="draft":
        binding.write_text(json.dumps(dict(json.loads(binding.read_bytes()),provenance=dict(status="REVIEW_ONLY"))))
    import hashlib
    digest=hashlib.sha256(binding.read_bytes()).hexdigest()
    args=task,"selection.json",binding.name,"original","built",digest if change!="wrong_sha" else "bad"
    if change!="ok":
        with pytest.raises(ValueError):
            score_binding.bind_round(*args)
        return
    result=score_binding.bind_round(*args)
    assert not result["submissions"] and result["revision_authorized"]
    assert result["trial_policy"]=="response-v1" and result["native_state"]=="NOT_STARTED"
    assert json.loads(Path(result["effective_task"]).read_bytes())["metrics"]==metrics
    assert json.loads(task.read_bytes())==doc


def test_resistance():
    spec=dict(formula="area_resistance",unit="cm2 K/W",flux_W_cm2=100,scale_source="flux",
              inputs={k:dict(unit="K",selection=k,report=k) for k in ["wall","inlet"]})
    assert str(science_review.study_value(dict(wall=330,inlet=293),spec))=="0.37"


def test_advice_excludes_opaque_rejected_and_unrelated():
    from server.seed_research import sensitivity
    fields=dict(x=dict(action="ASSUMPTION",unit="mm",bounds=[0,2]))
    anchor=dict(x=1,z=1)
    rows=[dict(asset="a",point=anchor,decision="KEEP",residuals={"q":"1.1"}),
          dict(asset="b",point={},decision="KEEP",residuals={"q":"0"}),
          dict(asset="c",point=dict(x=0,z=2),decision="KEEP",residuals={"q":"0"}),
          dict(asset="d",point=dict(x=2,z=1),decision="INVALID",residuals={"q":"0"})]
    out=sensitivity(fields,anchor,rows)
    assert out["x"]["proposal"]["method"]=="paired_probe"
    assert sensitivity(fields,anchor,rows[1:])=={}
    fields["x"]["action"]="SOURCE"
    assert sensitivity(fields,anchor,rows)=={}


@pytest.mark.parametrize("version",["23.1.0","24.2"])
def test_native_build_route(tmp_path,monkeypatch,version):
    legacy=version=="23.1.0"
    from server import channel_fluent
    session=MagicMock()
    settings=session.settings
    bc=settings.setup.boundary_conditions
    bc.wall.get_object_names.return_value=["heater","contact","contact-shadow"]
    (bc.wall["contact"].thermal_bc if legacy else bc.wall["contact"].thermal.thermal_condition).get_state.return_value="Coupled"
    bc.mass_flow_inlet.get_object_names.return_value=["left","right"]
    bc.pressure_outlet.get_object_names.return_value=["top"]
    visc=settings.setup.models.viscous
    ports={z:MagicMock() for z in ("left","right")}
    bc.mass_flow_inlet.__getitem__.side_effect=ports.__getitem__
    reports={z:MagicMock() for z in ("pin","pout","tf","massin")}
    defs=settings.solution.report_definitions
    defs.volume.__getitem__.side_effect=reports.__getitem__
    defs.flux.__getitem__.side_effect=reports.__getitem__
    for key,modern in (("tf","cell_zones"),("massin","boundaries")):
        delattr(reports[key],modern if legacy else "zone_names")
    settings.solution.report_definitions.surface.__getitem__.side_effect=reports.__getitem__
    def mutable(obj):
        obj.set_state.side_effect=lambda x:setattr(obj.get_state,"return_value",x)
    for item in (visc.model,visc.k_omega_model,bc.wall["heater"].q.value if legacy else bc.wall["heater"].thermal.heat_flux.value):
        mutable(item)
    for entry in ports.values():
        mutable(entry.mass_flow.value if legacy else entry.momentum.mass_flow_rate.value)
        mutable(entry.t0.value if legacy else entry.thermal.total_temperature.value)
    for item in reports.values():
        for prop in (item.report_type,item.field,item.surface_names):
            mutable(prop)
    mutable(getattr(reports["tf"],"zone_names" if legacy else "cell_zones"))
    mutable(getattr(reports["massin"],"zone_names" if legacy else "boundaries"))
    for kind,name,zone in (("fluid","water","liquid"),("solid","copper","base")):
        mat=getattr(settings.setup.materials,kind)[name]
        region=getattr(settings.setup.cell_zone_conditions,kind)[zone]
        mutable(region.material if legacy else region.general.material)
        for prop in ("density","specific_heat","thermal_conductivity","viscosity"):
            mutable(getattr(mat,prop).value)
    log={}
    p=model()
    p["program"]["spec"]["report_map"].update(tf=route("fluid_temperature","K","liquid"),
                                            massin=route("mass","kg/s","left","right"))
    channel_fluent.run(session,p,dict(solve=False,version=version),
                       lambda phase,**kw:log.update(kw),tmp_path/"mesh.msh")
    settings.file.read_mesh.assert_called_once_with(file_name=str(tmp_path/"mesh.msh"))
    if legacy:
        settings.file.write.assert_called_once_with(file_type="case",file_name=str(tmp_path/"prepared.cas.h5"))
    assert log["inlet_kg_s"]=={"left":.001,"right":.002}
    assert log["viscous"]=="sst" and log["heater"]==1e6
    settings.solution.run_calculation.iterate.assert_not_called()
    (settings.file.write if legacy else settings.file.write_case).assert_called_once()
    native_reports.verify(settings,dict(version=version,viscous="sst",reports=list(reports),report_map=log["report_map"]))
    reports["pin"].surface_names.get_state.return_value=["left"]
    with pytest.raises(ValueError):
        native_reports.verify(settings,dict(version=version,viscous="sst",reports=list(reports),report_map=log["report_map"]))


def test_supply_resistance():
    spec=dict(formula="area_resistance_supply",unit="cm2 K/W",flux_W_cm2=100,scale_source="flux",
              supply_K=293.15,inputs=dict(wall=dict(unit="K",selection="heater",report="tw")))
    science_review.validate_routes(dict(R=spec),["tw"])
    assert str(science_review.study_value(dict(tw=330.15),spec))=="0.37"

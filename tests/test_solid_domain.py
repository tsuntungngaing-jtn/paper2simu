"""Evidence-bound solids and independent property checks. No commercial software."""
from collections import Counter
from hashlib import sha256
import struct
from unittest.mock import MagicMock

import pytest
from server import channel_mesh,material_study,native_reports
from test_port_routes import model


def isolated(**changes):
    spec=dict(solid_boxes_mm=[[1,5,0,4,0,3]],solid_source="synthetic central body",
              void_boundary="adiabatic-wall")
    return model(**dict(spec,**changes))


def test_cut_mesh(tmp_path):
    case=isolated()
    layout=case["layout"]
    assert layout["solid_m3"]==pytest.approx((48-10-5)*1e-9,abs=1e-16)
    assert layout["contact_m2"]>0 and layout["void_cells"]>0
    path=tmp_path/"domain.msh"
    info=channel_mesh.write_mesh(case,path)
    assert info["cells"]==96-layout["void_cells"]
    assert info["nodes"]<7*5*5
    assert layout["mask_sha256"]!=model()["layout"]["mask_sha256"]
    # Each active hexahedron has exactly six faces and eight used vertices.
    used=set()
    cells=Counter()
    vertices={}
    active=False
    for line in path.read_text().splitlines():
        if line.startswith("(13 ("):
            active=line.endswith("(")
        elif line=="))":
            active=False
        elif active:
            *corners,a,b=[int(x,16) for x in line.split()]
            assert len(set(corners))==4 and a>0 and a!=b
            used.update(corners)
            for k in (a,b):
                if k:
                    cells[k]+=1
                    vertices.setdefault(k,set()).update(corners)
    assert used==set(range(1,info["nodes"]+1))
    assert cells==Counter({i:6 for i in range(1,info["cells"]+1)})
    assert all(len(v)==8 for v in vertices.values())


@pytest.mark.parametrize("change",[dict(solid_boxes_mm=[[2,5,0,4,0,3]]),
                                   dict(solid_boxes_mm=[[1,5.2,0,4,0,3]]),
                                   dict(void_boundary=""),dict(solid_source="")])
def test_fail_closed(change):
    with pytest.raises(ValueError):
        isolated(**change)


def water():
    rows=[dict(T=280+i,k=.6,mu=.001,rho=1000-i,cp=4200) for i in range(41)]
    raw=b"".join(struct.pack("<5d",r["T"],r["rho"],r["mu"],r["cp"],r["k"]) for r in rows)
    return dict(rows=rows,sha256=sha256(raw).hexdigest(),source="synthetic SI")


def test_frozen_table():
    table=water()
    case=isolated(water_table=table,profile=4)
    assert case["program"]["spec"]["water_table"]==table
    plan=dict(water_table=table)
    settings=MagicMock()
    owner=settings.setup.cell_zone_conditions.fluid["liquid"].general
    owner.material.get_state.return_value="water"
    mat=settings.setup.materials.fluid["water"]
    for k,name in material_study.PROPERTIES.items():
        prop=getattr(mat,name)
        points=[dict(item=row["T"],value=row[k]) for row in table["rows"]]
        prop.get_state.return_value=dict(option="piecewise-linear",
                piecewise_linear=dict(function_of="temperature",data_points=points))
        material_study.configure(mat,k,prop,table["rows"])
        prop.piecewise_linear.data_points.set_state.assert_called_once_with(points)
    mat.reset_mock()
    native_reports.verify(settings,plan)
    assert not any("set_state" in str(call) for call in mat.mock_calls)
    owner.material.get_state.return_value="other"
    with pytest.raises(ValueError,match="assigned"):
        native_reports.verify(settings,plan)
    owner.material.get_state.return_value="water"
    points[-1]["value"]*=1.01
    with pytest.raises(ValueError,match="readback"):
        native_reports.verify(settings,plan)
    table["rows"].pop()
    with pytest.raises(ValueError,match="frozen"):
        isolated(water_table=table,profile=4)


def test_vertical_edges_and_interface_area(tmp_path):
    p=isolated(edges_mm=dict(y=[0,.75,2,3.25,4],z=[0,1,2,3,3.5,4]),grid=[6,4,5])
    old=isolated()["layout"]
    for key in ("water_m3","solid_m3","contact_m2","fluid_void_m2"):
        assert p["layout"][key]==pytest.approx(old[key],abs=1e-16)
    assert sum(p["layout"]["contact_axis_m2"].values())==pytest.approx(old["contact_m2"])
    path=tmp_path/"cut.msh"
    channel_mesh.write_mesh(p,path)
    assert "0.0035" in path.read_text()


def test_void_wall():
    s=MagicMock()
    wall=s.setup.boundary_conditions.wall["duct"]
    wall.momentum.wall_motion.get_state.return_value="Stationary Wall"
    wall.momentum.shear_condition.get_state.return_value="No Slip"
    wall.thermal.thermal_condition.get_state.return_value="Heat Flux"
    wall.thermal.heat_flux.value.get_state.return_value=0
    native_reports.verify(s,dict(void_wall="duct"))
    wall.thermal.thermal_condition.get_state.return_value="Coupled"
    with pytest.raises(ValueError,match="adiabatic"):
        native_reports.verify(s,dict(void_wall="duct"))
    with pytest.raises(ValueError,match="void wall"):
        isolated(void_wall="left")


def test_legacy_water_pairs():
    prop=MagicMock()
    rows=[dict(T=290,k=.6),dict(T=300,k=.61)]
    pairs=[[290,.6],[300,.61]]
    prop.get_state.return_value=dict(option="piecewise-linear",piecewise_linear=pairs)
    material_study.configure(None,"k",prop,rows,legacy=True)
    prop.piecewise_linear.set_state.assert_called_once_with(pairs)
    pairs.reverse()
    with pytest.raises(ValueError,match="readback"):
        material_study.configure(None,"k",prop,rows,legacy=True,write=False)

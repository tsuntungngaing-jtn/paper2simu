import math
import pytest
from server import cad_route as cad
from server.geometry_program import operations

def geometry(d=.4,count=3):
    return dict(spec=dict(extent_mm=[10,6,3],inlet_face="z+",inlet_count=count,
                bindings={"port":dict(primitive="fluid_cylinder",argument=2,count=count,end_z=3)}),
                parameters={"port":d})

def test_area_only():
    p=geometry()
    exact=.12*math.pi*1e-6
    assert cad.choose(p,dict(inlet_area_m2=exact,thermal_error=.55)) is None
    assert cad.choose(p,dict(inlet_area_m2=.9*exact))["relative_error"]==pytest.approx(.1)
    p["spec"]["cad_backend"]="structured"
    assert cad.choose(p,dict(inlet_area_m2=.9*exact)) is None

def test_no_invented_shape():
    p=geometry()
    p['spec']['bindings']={}
    assert cad.choose(p,{}) is None
    p["spec"]["cad_backend"]="solidworks"
    with pytest.raises(ValueError):cad.choose(p,{})

@pytest.mark.parametrize("d,a",[(.3,.2),(.4,.6),(.5,.8)])
def test_regression(d,a):
    r=cad.choose(geometry(d,5),dict(inlet_area_m2=a*1.e-6))
    assert r["analytic_mm2"]==pytest.approx(math.pi*d*d*1.25)
    assert r["trigger"]=="inlet_area"

def test_facet_resolution():
    assert cad.facets({})==20
    assert cad.facets({"cad_area_tol":.01})==28
    with pytest.raises(ValueError):cad.facets({"cad_area_tol":1e-6})

def test_no_com_in_script():
    with pytest.raises(ValueError):operations("import win32com",{})

def test_tampered_step(tmp_path):
    hashes={}
    for name in ["core.SLDPRT","core.step","channel.msh"]:
        path=tmp_path/name
        path.write_bytes(b"test")
        hashes[name]=cad.stamp(path)
    m=dict(cad={"backend":"solidworks","analytic_mm2":1},program={"spec":{}})
    meta=dict(areas_mm2={"inlet":.99},cells=2,fluid_tets=1,solid_tets=1,contact_faces=1,native={"reopened":True},
              sha256=hashes,route=m['cad'],inlet_relative_error=.01)
    assert cad.matched(tmp_path,meta,m)
    (tmp_path/"core.step").write_bytes(b"altered")
    assert not cad.matched(tmp_path,meta,m)

import io,json,os,shutil
from contextlib import redirect_stdout
from pathlib import Path
from unittest.mock import patch
import pytest
from server import program_author as author,geometry_program as gp
import test_array_agent as old
from test_case_revision import synthetic_stop
from server import science_workflow as wf,channel_revision as builder,local_cases as local,improve_case as loop


def exercise(source=None,export=None):
    # The inherited fixture supplies only the synthetic vendor API and stop proof.
    c,key,value=old.fixture(old.PIN)
    try:
        t=c.t
        t.doc.pop("template")
        t.doc.pop("template_type")
        (t.f.root/"template.json").unlink()
        if source:
            shutil.copyfile(source,t.f.root/"article.pdf")
            t.doc["paper_file"]="article.pdf"
        else:
            (t.f.root/"paper.txt").write_text("\f".join(["","","Fig. 2\nTwo pin beds with vertical feed and return.",
                    "Water, 2.4 m/s, 293.15 K, uniform bottom flux.","","","Fig. 8\nTwo beds 0.3 mm each."]))
        t.doc.update(construction=dict(SPEC,cad_backend="structured"),inputs=INPUTS,model=dict(required=["supply","beds","return"],
                     built=dict(supply="top",beds="parallel",**{"return":"side"})))
        t.doc["improvement"]["max_revisions"]=3
        t.write()
        original=wf.continue_authorized
        def supervised(path,report,execute):
            assert report["native_state"]=="CLOSED",report["next"]
            base,_=loop.history(t.f.root,local.selected(t.f.path)[0])
            synthetic_stop(t.f.root,base,t.proof)
            return original(path,report,execute)
        fake=[s.replace('s=session.settings','s=session.settings\ns.setup.models.viscous.model.get_state.return_value="k-epsilon"\ns.setup.models.viscous.k_epsilon_model.get_state.return_value="realizable"') for s in c.fake]
        with patch.object(wf,"continue_authorized",side_effect=supervised), \
             patch.object(builder,"command",return_value=fake) as build, \
             patch.object(local,"command",return_value=t.cmd) as solve, \
             redirect_stdout(io.StringIO()) as buf:
            code=wf.main([str(t.task),"--built","--execute"])
            assert code==0,buf.getvalue()
            r=loop.run(t.task,True)
            assert r["state"]=="CONDITIONAL_PASS" and r["new_submissions"]==0,r["state"]
            assert build.call_count==solve.call_count==2
            base,rows=loop.history(t.f.root,local.selected(t.f.path)[0])
            assert len(rows)==1 and rows[0]["deadline_ns"]==base["deadline_ns"]
            assert r["best"]["point"]["bore"]!=.4
            return r
    finally:
        if export:
            export.mkdir(exist_ok=True)
            for path in t.f.root.rglob("*"):
                if path.name in ("input.json","model.csg","status.json","accepted.json","channel.msh",
                                "improvement.json","task.json","report.md","evidence.json") or path.name.startswith(
                                 ("error-","generation-","decision-","agent-","reading.")):
                    if path.is_file():
                        out=export/path.relative_to(t.f.root)
                        out.parent.mkdir(parents=True,exist_ok=True)
                        shutil.copyfile(path,out)
        c.doCleanups()


# Test-only anonymized vendor boundary. The regression script is never loaded by server/.
SPEC={'pages': [3, 4, 7], 'figures': [3, 4], 'intent': 'Fig.2-3 and 8 double layer 0.8 mm round pins at 2.4 m/s. Parallel jets into BOTH\nlayers via top feed holes, separate heated returns into two side outlet slots open on x+.\nUse Fig.3 staggered 3-2-3 pattern (8 lower pin islands), infer upper distribution from\nFig.2. Conditional construction assumptions, document them: 0.2 mm walls, heated base,\nseparator, outlet floor and lid, 0.2 mm outlet cavity height. Nominal header span in y\nabout 1.0 mm each. 5 top holes in x along y=2; three serve lower layer via hollow upper\nposts, alternate two serve upper layer. 4 lower returns up via hollow posts to outlet\nslots; give upper water its own exhaust holes as well. Keep inlet passage sealed from return\nslots until after it passes a pin bed. Label all inferred dimensions and placements.\nThe lower and upper beds span z=0.2..0.5 and 0.7..1.0. Base, feed paths and return paths must\nbe resolved. Bore is the feed hole diameter; exhaust diameter may be assumed 0.4 mm.', 'extent_mm': [5.6, 4.0, 1.6], 'base_mm': 0.2, 'grid': [56, 40, 16], 'inlet_face': 'z+', 'outlet_face': 'x+', 'inlet_count': 5, 'outlet_count': 2, 'parallel_mm': [[0.2, 0.5], [0.7, 1.0]], 'sections': [{'z': 0.35, 'fluid': 1, 'islands': 8}, {'z': 0.85, 'fluid': 8, 'islands': 7}], 'parameters': ['pin_d', 'bore'], 'velocity_m_s': 2.4, 'inlet_k': 293.15, 'bottom_w_m2': 1000000.0, 'viscous': 'realizable', 'iterations': 200, 'water': {'rho': 998.2, 'mu': 0.001002, 'k': 0.598, 'cp': 4182}, 'silicon': {'rho': 2330, 'cp': 700, 'k': 148}, 'bindings': {'bore': {'primitive': 'fluid_cylinder', 'argument': 2, 'count': 5, 'end_z': 1.6}, 'pin_d': {'primitive': 'solid_cylinder', 'argument': 2, 'count': 15}}}
INPUTS={'pin_d': {'unit': 'mm', 'domain': 'geometry', 'options': [{'kind': 'reported', 'value': 0.8, 'unit': 'mm', 'source': 'p7 section 3.1'}]}, 'bore': {'unit': 'mm', 'domain': 'geometry', 'labels': ['feed bore diameter'], 'assumed_range': {'unit': 'mm', 'lower': 0.3, 'upper': 0.5, 'initial': 0.4, 'source': 'Fig.2 conditional, not a reported dimension', 'basis': 'diameter below pin diameter while preserving annular wall and hole clearance'}}}
ANSWER={'assumptions': 'The 0.2 mm perimeter walls, base, separator, outlet floor, outlet cavity and lid follow the supplied conditional construction assumptions. The lower and upper beds occupy z=0.2–0.5 and 0.7–1.0 mm. The inferred pin lattice uses a 1.6 mm pitch with a 0.8 mm stagger. Seven hollow upper posts carry three lower feeds and four lower returns. Six additional upper exhaust holes use an assumed 0.4 mm diameter. The two inferred 1.0 mm wide outlet slots occupy y=0.7–1.7 and 2.3–3.3 mm. Exact manifold dimensions and upper exhaust placements are not established by the article excerpts. Grid connectivity and section counts were assessed geometrically without executing the script.', 'basis': 'Water 2022, 14, 3140, Section 2.1 and Figure 2 establish the double-layer arrangement, downward injection, upward discharge and 5.6 × 4.0 mm footprint. Figure 3 establishes the staggered 3-2-3 lower pin arrangement, three feed locations and four return locations. Section 3.1 specifies round 0.8 mm pins and 0.3 mm channel heights for the selected double-layer comparison. The supplied task establishes the five alternating top feeds, two x+ outlets, section topology and vertical construction dimensions. The complementary upper post arrangement isolates the lower passages while providing independent upper-layer flow. The validation geometry is excluded.', 'script': 'wall = 0.2\nlength = 5.6\nwidth = 4.0\nheight = 1.6\nbase = 0.2\nbed_h = 0.3\nseparator = 0.2\nfloor_h = 0.2\nheader_h = 0.2\nlower_bottom = base\nlower_top = lower_bottom + bed_h\nupper_bottom = lower_top + separator\nupper_top = upper_bottom + bed_h\nheader_bottom = upper_top + floor_h\nheader_top = header_bottom + header_h\nexhaust_d = 0.4\nheader_width = 1.0\nfluid_box(wall,length-wall,wall,width-wall,lower_bottom,lower_top)\nfor x,y in [(1.2,1.2),(2.8,1.2),(4.4,1.2),(2.0,2.0),(3.6,2.0),(1.2,2.8),(2.8,2.8),(4.4,2.8)]:\n    solid_cylinder(x,y,pin_d,lower_bottom,lower_top)\nfluid_box(wall,length-wall,wall,width-wall,upper_bottom,upper_top)\nfor x,y in [(1.2,2.0),(2.8,2.0),(4.4,2.0),(2.0,1.2),(3.6,1.2),(2.0,2.8),(3.6,2.8)]:\n    solid_cylinder(x,y,pin_d,upper_bottom,upper_top)\nfor y in [1.2,2.8]:\n    fluid_box(wall,length,y-header_width/2,y+header_width/2,header_bottom,header_top)\nfor x in [1.2,2.8,4.4]:\n    fluid_cylinder(x,2.0,bore,lower_top,height)\nfor x in [2.0,3.6]:\n    fluid_cylinder(x,2.0,bore,upper_top,height)\nfor x,y in [(2.0,1.2),(3.6,1.2),(2.0,2.8),(3.6,2.8)]:\n    fluid_cylinder(x,y,exhaust_d,lower_top,header_bottom)\nfor x,y in [(1.2,1.2),(2.8,1.2),(4.4,1.2),(1.2,2.8),(2.8,2.8),(4.4,2.8)]:\n    fluid_cylinder(x,y,exhaust_d,upper_top,header_bottom)'}

@pytest.mark.parametrize("source",["import os", "__import__('os').system('echo no')",
    "open('q','w')","while True: pass","a=2**100000","bore=2","a=1/0",
    "for x in range(5):\n    solid_box(x,1,0,1,0,1)"])
def test_language(source):
    with pytest.raises(ValueError):
        gp.operations(source,dict(bore=.4))


def test_distinct_elbow():
    spec=dict(extent_mm=[4,3,2],grid=[16,12,8],base_mm=.5,inlet_face="x-",
              outlet_face="y+",inlet_count=1,outlet_count=1)
    script="fluid_box(0,3,1,2,.5,1.5)\nfluid_box(2,3,1,3,.5,1.5)"
    fluid,data,_=gp.volume(spec,script,{})
    assert data["water_m3"]==pytest.approx(4e-9,abs=1e-20)
    assert data["faces"]=={"x-":"inlet","y+":"outlet"}
    with pytest.raises(ValueError,match="disconnected"):
        gp.volume(spec,script.replace("2,3,1,3","3.25,3.75,1,3"),{})


def test_block_and_bypass():
    script=ANSWER["script"]
    def check(s):
        return gp.volume(SPEC,s,dict(bore=.4,pin_d=.8))
    grid,report,_=check(script)
    assert report["independent_layers"]==2 and report["sections"]==SPEC["sections"]
    with pytest.raises(ValueError):
        check(script+"\nsolid_box(0,5.6,0,4,.5,.7)")
    with pytest.raises(ValueError,match="bypass"):
        check(script+"\nfluid_box(1.1,1.3,1,2.1,1.2,1.4)")


@pytest.mark.skipif(os.name!="nt",reason="Windows Jobs")
def test_workflow_from_no_template():
    def write(payload,images,deadline):
        assert payload["evidence"]["references"]["hits"]
        if not payload["feedback"]:
            return dict(ANSWER,script=ANSWER["script"]+"\nfluid_box(1.1,1.3,1,2.1,1.2,1.4)")
        assert "bypass" in payload["feedback"][-1]["error"]
        return ANSWER
    answer=dict(action="trial",field="bore",value=.3,query="mass flow",reason="mock feedback")
    with patch.object(author,"generate",side_effect=write) as gen, \
         patch.object(author.research_agent,"consult",return_value=answer) as agent:
        result=exercise()
        assert gen.call_count==2 and agent.call_count==1
        assert result["best"]["point"]=={"bore":.3}
        assert result["deadline_ns"]-result["first_submit_ns"]==14400*10**9


def test_offline_and_replay(tmp_path):
    (tmp_path/"article.txt").write_text("Fig. 2\nManifold")
    spec=dict(SPEC,pages=[1],figures=[])
    doc=dict(construction=spec,inputs=INPUTS,paper_file="article.txt",improvement=dict(research_agent=False))
    params=dict(bore=.4,pin_d=.8)
    with patch.object(author,"generate",side_effect=AssertionError):
        with pytest.raises(ValueError,match="offline"):
            author.prepare(tmp_path,tmp_path,doc,params,True)
    doc["improvement"]["research_agent"]=True
    with patch.object(author,"generate",return_value=ANSWER) as gen:
        model=author.prepare(tmp_path,tmp_path,doc,params,True)
        assert author.prepare(tmp_path,tmp_path,doc,params,False)==model
        assert gen.call_count==1
        next(tmp_path.rglob("model.csg")).write_text("fluid_box(0,1,0,1,0,1)")
        with pytest.raises(ValueError,match="changed"):
            author.prepare(tmp_path,tmp_path,doc,params,False)


def test_parameter_scope():
    script=ANSWER["script"].replace("exhaust_d = 0.4","exhaust_d = bore")
    with pytest.raises(ValueError,match="controls"):
        gp.volume(SPEC,script,dict(bore=.4,pin_d=.8))


def test_read_then_author(tmp_path):
    (tmp_path/"article.txt").write_text("Selected flow drawing")
    missing={"extent_mm","inlet_face","outlet_face","sections","parallel_mm"}
    spec=dict({k:v for k,v in SPEC.items() if k not in missing},pages=[1],figures=[])
    doc=dict(construction=spec,inputs=INPUTS,paper_file="article.txt")
    reading={k:SPEC[k] for k in author.DIMS}
    reading.update(assumptions="test",basis="drawing")
    with patch.object(author.research_agent,"consult",side_effect=[reading,ANSWER]) as agent:
        data=author.prepare(tmp_path,tmp_path,doc,dict(pin_d=.8,bore=.4),True)
        assert agent.call_count==2 and data["program"]["spec"]["extent_mm"]==SPEC["extent_mm"]


@pytest.mark.skipif(os.name!="nt",reason="Windows Jobs")
def test_voxel_duplicate():
    reply=dict(action="trial",field="bore",value=.401,query="mass flow",reason="probe")
    with patch.object(author,"generate",return_value=ANSWER), \
         patch.object(author.research_agent,"consult",return_value=reply):
        result=exercise()
        assert result["best"]["point"]["bore"]!=.401


@pytest.mark.parametrize("extra",["solid_cylinder(1.2,1.2,1.0,.2,.5)",
                                  "fluid_box(1.1,1.3,1.1,2,.9,1.0)",
                                  "solid_box(1.1,1.3,1.9,2.1,1.4,1.5)"])
@pytest.mark.parametrize("diameter",[.3,.4,.5])
def test_bound_profile_not_overwritten(extra,diameter):
    vals=dict(bore=diameter,pin_d=.8)
    gp.volume(SPEC,ANSWER["script"],vals)
    with pytest.raises(ValueError,match="profile|disconnected|floating"):
        gp.volume(SPEC,ANSWER["script"]+"\n"+extra,vals)

@pytest.mark.parametrize("diameter",[.3,.4,.5])
@pytest.mark.parametrize("layer,end,extra",[
    ("lower",".4","solid_cylinder(x,y,1.0,.4,lower_top)"),
    ("upper",".9","solid_cylinder(x,y,.8,.9,upper_top)")])
def test_post_span(layer,end,extra,diameter):
    script=ANSWER["script"].replace(f"pin_d,{layer}_bottom,{layer}_top)",
                                   f"pin_d,{layer}_bottom,{end})\n    "+extra)
    if layer=="upper":
        script+="\nfluid_box(1.9,2.1,.6,1.2,.9,1.0)"
    with pytest.raises(ValueError,match="complete layer"):
        gp.volume(SPEC,script,dict(bore=diameter,pin_d=.8))

@pytest.mark.parametrize("diameter",[.3,.4,.5])
@pytest.mark.parametrize("extra",["fluid_box(.3,.7,.3,.7,.5,.7)",
                                  "solid_cylinder(.5,.5,.4,.2,.3)",
                                  "fluid_box(.3,.7,.3,.7,.5,.6)"])
def test_separator_and_bed_integrity(extra,diameter):
    with pytest.raises(ValueError,match="cross-bed|cross section|separator"):
        gp.volume(SPEC,ANSWER["script"]+"\n"+extra,dict(bore=diameter,pin_d=.8))

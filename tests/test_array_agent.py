"""Entire workflow. Real mesh, Job and SQLite. Synthetic vendor, supervisor proof and agent."""
from contextlib import redirect_stdout
from pathlib import Path
from unittest.mock import patch
import json
import io
import os
import pytest

import test_channel_revision as cht
from test_case_revision import synthetic_stop
from server import science_workflow as wf, channel_revision as builder, local_cases as local
from server import channel, channel_mesh, research_agent as agent, improve_case as loop

PIN=dict(kind="pin_fin",rows=2,columns=4,diameter_m=.00030)
HEADER=dict(kind="manifold",channels=3,header_m=.001,rib_m=.00012)


def model(g):
    return dict(wf.read(cht.fx.ROOT/"examples/channel.json"),cells=[64,24,3,2],geometry=g)


@pytest.mark.parametrize("g",[PIN,HEADER])
def test_mesh(tmp_path,g):
    p=channel.compile_case(model(g))
    path=tmp_path/"grid.msh"
    receipt=channel_mesh.write_mesh(p,path)
    assert receipt["contact_faces"]>64*24
    assert receipt["layout"]["solid_cells"]>64*24*2
    # Every face belongs to its expected cell domains and each hex has 6 incidences.
    rows=path.read_text().splitlines()
    zones={int(s.split()[1][1:]):s.split()[3].split(")")[0] for s in rows if s.startswith("(45 ")}
    end=receipt["layout"]["solid_cells"]
    counts=[0]*(receipt["cells"]+1)
    for i,line in enumerate(rows):
        if line.startswith("(13 (") and not line.startswith("(13 (0 "):
            name=zones[int(line.split()[1][1:],16)]
            for row in rows[i+1:]:
                if row=="))":
                    break
                a,b=[int(s,16) for s in row.split()[-2:]]
                if name=="contact":
                    assert a>end>=b>0
                if name in ("inlet","outlet"):
                    assert a>end and not b
                if name=="baseint":
                    assert 0<a<=end and 0<b<=end
                if name=="liquidint":
                    assert min(a,b)>end
                counts[a]+=1
                counts[b]+=1
    assert set(counts[1:])=={6}


@pytest.mark.parametrize("g",[dict(PIN,diameter_m=.001),dict(HEADER,header_m=.004),
                              dict(HEADER,rib_m=.0006)])
def test_invalid(g):
    with pytest.raises(ValueError):
        channel.compile_case(model(g))


def fixture(g):
    c=cht.ChannelRebuild()
    c.setUp()
    t=c.t
    key,lo,hi,value=(("diameter_m",.00023,.00042,.00038) if g==PIN else
                     ("header_m",.0006,.0015,.0012))
    name="geometry."+key
    template=model(dict(g,**{key:{"$input":name}}))
    (t.f.root/"template.json").write_text(json.dumps(template))
    t.doc.pop("diagnosis",None)
    t.doc.update(template_type=g["kind"],paper_file="paper.txt",target_figure="Fig. 8",
                 inputs={name:dict(unit="m",domain="geometry",positive=True,
                    assumed_range=dict(lower=lo,upper=hi,initial=g[key],basis="lateral clearance",
                                       source="synthetic Fig. 8 envelope",unit="m"))})
    t.doc["improvement"]={"max_revisions":"until_deadline"}
    (t.f.root/"paper.txt").write_text("Fig. 8\nHeat transfer in "+g["kind"])
    t.f.write(dict(t.f.plan,case_id="A",case="baseline/prepared.cas.h5"))
    t.write()
    t.cmd=[s.replace('Path("current.cas.h5").read_bytes().startswith(b"fixture")',
          'Path("current.cas.h5").read_bytes() != (Path.cwd().parents[1]/"baseline"/"prepared.cas.h5").read_bytes()')
           for s in t.cmd]
    return c,name,value


def exercise(g,reply=None,offline=False,no_hits=False):
    c,key,value=fixture(g)
    t=c.t
    if offline:
        t.doc['improvement']['research_agent']=False
        t.write()
    if reply:
        (t.f.root/'paper.txt').write_text('Fig. 8\n'+reply)
    original=wf.continue_authorized
    def supervised(path,report,execute):
        base,_=loop.history(t.f.root,local.selected(t.f.path)[0])
        assert base["state"]=="CLOSED",base.get("error")
        synthetic_stop(t.f.root,base,t.proof)
        return original(path,report,execute)
    try:
        with patch.object(wf,"continue_authorized",side_effect=supervised), \
             patch.object(builder,"command",return_value=c.fake) as build, \
             patch.object(local,"command",return_value=t.cmd) as solve, \
             redirect_stdout(io.StringIO()) as buf:
            assert wf.main([str(t.task),"--built","--execute"])==0,buf.getvalue()
            r=loop.run(t.task,True)
            assert r["state"]=="CONDITIONAL_PASS" and r["new_submissions"]==0,r
            assert build.call_count==2 and solve.call_count==2
            assert r["agent_calls"][0]["replay"]
            note=wf.read(Path(r["decisions"][0]))
            assert no_hits or note["knowledge"]["geometry"]["hits"]
            base,rows=loop.history(t.f.root,local.selected(t.f.path)[0])
            assert len(rows)==1 and rows[0]["deadline_ns"]==base["deadline_ns"]
            return note,r["best"]["point"][key],buf.getvalue()
    finally:
        c.doCleanups()


@pytest.mark.skipif(os.name!="nt",reason="real Windows Jobs")
@pytest.mark.parametrize("g",[PIN,HEADER])
def test_auto(g):
    def choose(data,deadline,*,watch_end_tick):
        assert watch_end_tick>0
        assert data["allow_search"] and data["knowledge"]
        return dict(action="trial",field=next(iter(data["fields"])),
                    value=.00038 if g==PIN else .0012,query="hydraulic diameter",reason="check resistance")
    with patch.object(agent,"consult",side_effect=choose) as call:
        note,v,_=exercise(g)
        assert call.call_count==1 and not note["agent"]["applied"]
        assert note["agent"]["review_block"] and not note["agent"]["linked_evidence"]
        assert v==(.00023 if g==PIN else .0006)
        assert note["agent"]["followup"]["hits"]


@pytest.mark.skipif(os.name!="nt",reason="real Windows Jobs")
@pytest.mark.parametrize("g",[PIN,HEADER])
def test_supported_geometry(g):
    # Synthetic source and retrieval only. Production admission and revision run unchanged.
    from server import round_review
    field="geometry.diameter_m" if g==PIN else "geometry.header_m"
    card=dict(id="FIXTURE_GEOMETRY",book="Synthetic clearance fixture",locator="synthetic Fig. 8 clearance envelope",
              summary="Vary only "+field+" within the supplied synthetic bounds to test flow redistribution.")
    original=agent.science_inputs.lookup
    def lookup(root,doc,query,domain,depth):
        got=original(root,doc,query,domain,depth)
        if query=="fixture geometry flow redistribution":
            return dict(got,hits=[card])
        return got
    def brief(*args,**kwargs):
        return dict(asset=args[2].get("asset"),mode="TEST_HYPOTHESIS",references=[card],query="fixture geometry flow redistribution",focus="flow",checks=[],warnings=[])

    def choose(data,deadline,*,watch_end_tick):
        assert watch_end_tick>0
        assert data["allow_search"] and data["knowledge"]
        return dict(action="trial",field=next(iter(data["fields"])),
                    value=.00038 if g==PIN else .0012,query="fixture geometry flow redistribution",reason="FIXTURE_GEOMETRY test "+field+" only. Reject if flow uniformity does not improve.")
    with patch.object(round_review,"brief",side_effect=brief),patch.object(agent.science_inputs,"lookup",side_effect=lookup),patch.object(agent,"consult",side_effect=choose) as call:
        note,v,_=exercise(g)
        assert call.call_count==1 and note["agent"]["applied"]
        assert v==(.00038 if g==PIN else .0012)
        assert note["agent"]["linked_evidence"]==["FIXTURE_GEOMETRY"]


@pytest.mark.skipif(os.name!="nt",reason="real Windows Jobs")
def test_bad_agent():
    with patch.object(agent,"consult",return_value=dict(action="trial",field="inlet_k",
                      value=0,query="energy balance",reason="untrusted")):
        note,v,_=exercise(PIN)
        assert note["agent"]["excluded"] and not note["agent"]["applied"]
        assert v==.00023


@pytest.mark.skipif(os.name!="nt",reason="real Windows Jobs")
def test_no_candidate_reread():
    def follow(data,deadline,*,watch_end_tick):
        assert watch_end_tick>0
        assert data["suggested"] is None and not data["allow_search"]
        return dict(action="trial",field="geometry.diameter_m",value=.00041,
                    query="hydraulic diameter",reason="double check diameter")
    with patch.object(agent,"consult",side_effect=follow) as call:
        note,v,_=exercise(PIN,"The pin diameter = 0.38 mm.")
        assert call.call_count==1
        assert note["agent"]["reread"] and v==.00038
        assert note["fields"]["geometry.diameter_m"]["leads"][0]["excluded"]=="not_a_field"


@pytest.mark.skipif(os.name!="nt",reason="real Windows Jobs")
def test_expired_and_out_of_scope():
    c,key,v=fixture(PIN)
    t=c.t
    try:
        (t.f.root/"paper.txt").write_text("Fig. 8(b)\nThe pin diameter = 0.38 mm.")
        with patch.object(builder,"command",return_value=c.fake) as build, \
             patch.object(local,"command",return_value=t.cmd) as solve:
            r,_=wf.run(t.task,True,True)
            base,_=loop.history(t.f.root,local.selected(t.f.path)[0])
            synthetic_stop(t.f.root,base,t.proof)
            with patch.object(agent,"consult",side_effect=AssertionError):
                with patch.object(loop.time,"time_ns",return_value=base["deadline_ns"]+1):
                    assert loop.run(t.task,True)["state"]=="EXPIRED"
            with patch.object(agent,"consult",side_effect=OSError("offline")) as consult:
                r=loop.run(t.task,True)
                assert r["new_submissions"]==0 and r["best"] is None
                consult.assert_called_once()
                assert r["state"]=="CORRECTION_REVIEW"
                assert r["reason"]=="Required Codex consultation failed"
                assert not r.get("agent_calls")
            assert build.call_count==solve.call_count==1
    finally:
        c.doCleanups()


def test_diameter_path():
    last_a=last_p=0
    cells=set()
    for d in range(230,421):
        data=channel.compile_case(model(dict(PIN,diameter_m=d*1e-6)))["layout"]
        a,p=data["feature_area_m2"],data["perimeter_m"]
        assert last_a<a<data["exact_area_m2"] and last_p<p<data["exact_perimeter_m"]
        assert a/data["exact_area_m2"]>.99 and p/data["exact_perimeter_m"]>.99
        assert data["min_corner_jacobian_m2"]>0
        cells.add(data["solid_cells"])
        last_a,last_p=a,p
    assert len(cells)==1


@pytest.mark.skipif(os.name!="nt",reason="real Windows Jobs")
def test_offline():
    with patch.object(agent,"consult",side_effect=AssertionError):
        note,v,_=exercise(PIN,offline=True)
        assert note["agent"]["mode"]=="LOCAL_RULES" and note["agent"]["answer"]["action"]=="default"
        assert v==.00023


@pytest.mark.skipif(os.name!="nt",reason="real Windows Jobs")
def test_missing_reference():
    with patch.object(agent,"consult",return_value=dict(action="trial",
            field="geometry.diameter_m",value=.00038,query="unknown",reason="synthetic")), \
         patch.object(agent.science_inputs,"retrieve",return_value=[]):
        note,v,_=exercise(PIN,no_hits=True)
        assert not note["agent"]["applied"] and v==.00023



@pytest.mark.parametrize("g",[PIN,HEADER])
def test_written_volume(tmp_path,g):
    """Integrate the emitted oriented faces, independently from the layout metadata."""
    import numpy as np
    p=channel.compile_case(model(g))
    path=tmp_path/"grid.msh"
    channel_mesh.write_mesh(p,path)
    lines=path.read_text().splitlines()
    start=next(i for i,s in enumerate(lines) if s.startswith("(10 (1 "))+1
    xyz=np.array([[float(t) for t in row.split()] for row in lines[start:lines.index("))",start)]])
    assert np.unique(xyz[:,2])==pytest.approx([0,.000125,.00025,.00025+.0005/3,
                                               .00025+.001/3,.00075],abs=1e-15)
    vol=np.zeros(7681)
    for i,line in enumerate(lines):
        if not line.startswith("(13 (") or line.startswith("(13 (0 "):
            continue
        group=np.array([[int(t,16) for t in s.split()] for s in lines[i+1:lines.index("))",i+1)]])
        a,b,c,d=xyz[group[:,:4]-1].transpose(1,0,2)
        # c0 is on the inward side of each oriented quadrilateral.
        v=np.einsum("ij,ij->i",a,np.cross(b,c)+np.cross(c,d))/6
        np.add.at(vol,group[:,4],-v)
        np.add.at(vol,group[:,5],v)
    assert min(vol[1:])>0
    split=p["layout"]["solid_cells"]+1
    assert vol[split:].sum()==pytest.approx(p["layout"]["water_m3"],rel=1e-10,abs=1e-20)
    assert vol[1:].sum()==pytest.approx(.006*.001*.00075,rel=1e-10,abs=1e-20)

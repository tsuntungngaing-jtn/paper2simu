"""Production MCP, Windows Job, SQLite and reader with synthetic Java and consultations."""
import tempfile
from test_managed_workflow import CHILD, READER, m, fx, asyncio, sys
from test_fyp_migration import legacy, PATTERN, put, old, queue
from test_discovery import WALL, JAVA, EXPOSED, hypothesis
from test_case_revision import synthetic_stop
from server import discovery, java_study_stop, research_agent


def test_fyp_managed(tmp_path,monkeypatch,request):
    parent=tmp_path/"round"
    parent.mkdir()
    monkeypatch.setattr(tempfile,"tempdir",str(parent))
    t=fx.Loop()
    t.setUp()
    request.addfinalizer(t.doCleanups)
    root=t.f.root
    monkeypatch.setattr(tempfile,"tempdir",str(tmp_path))
    source=WALL+" Alternative net flux 9500 W/m2."
    (root/"paper.txt").write_text(source)
    t.doc.update(case_id="Re300",operation_id="new300",paper_file="paper.txt",target_figure="Figure A",
                 solver="comsol",inputs={},ordinary_recovery=True,
                 improvement=dict(trial_policy="response-v1",pivot_strategy="physics-discovery-v1"),
                 metrics=dict(bulk=dict(reference=105,unit="K",definition="mean",source="fixture")))
    t.doc["revision"]["stop_receipt"]="stop-drill/stop.json"
    t.recipe.write_text(JAVA)
    t.f.write(dict(case_id="Re300",operation_id="new300",recipe="recipe.java",root=str(root)))
    t.proof["route"]=str(root)
    put(t.task,t.doc)
    def drill(*args,**kwargs):
        base,=m.lc.run(t.f.path,status=True)
        folder=root/"stop-drill"
        folder.mkdir()
        synthetic_stop(folder,base,t.proof)
        (folder/"proof.json").rename(folder/"stop.json")
    monkeypatch.setattr(java_study_stop,"ensure",drill)
    monkeypatch.setattr(m.standalone,"discover",lambda path:root)
    monkeypatch.setattr(m.standalone,"version",lambda path:(6,3,0,0))
    script=CHILD[:CHILD.index("v=float(")]+'''source=Path("NativeRecipe.java").read_text()
temp="115" if "(10[W/(m^2*K)])*(T-300[K])" in source else "131" if "9500[W/m^2]" in source else "130"
'''+CHILD[CHILD.index("sys.argv[2]="):]
    cmd=[sys.executable,"-I","-B","-c",script,str(fx.fx.ROOT),
         fx.fx.JAVA.replace("mean_temperature_K","bulk"),READER.replace("mean_temperature_K","bulk")]
    monkeypatch.setattr(m.lc,"command",lambda mode:cmd)
    calls=[]
    def decide(ctx,end,**opts):
        assert ctx["readback"] and not ctx["declared"]
        if opts["schema"]==discovery.REVIEW:
            return dict(scope_matches=True,consistent=True,unfrozen=True,no_double_count=True,reason="fixture")
        proposal=hypothesis(False)
        calls.append(len(ctx["history"]))
        if len(ctx["history"])==1:
            proposal=dict(proposal,kind="boundary",parameters=[],mechanism="supply",
                          quote="Alternative net flux 9500 W/m2.",expected_value=123.5,
                          changes=[dict(EXPOSED[0],value=9500)])
        else:
            assert ctx["history"][-1]["decision"]=="REVERT"
        return dict(diagnosis="missing mechanism",next_check="balance",trials=[proposal])
    monkeypatch.setattr(research_agent,"consult",decide)
    m.wf.run(t.task,False,True)
    def fixture_audit(task,pin):
        with monkeypatch.context() as patch:
            patch.setattr(old.windows_job,"process_identity",lambda pid:None)
            return old.audit(task,pin)
    monkeypatch.setattr(queue,"audit",fixture_audit)
    cases={}
    for pattern in PATTERN:
        name="Re"+str(pattern[0])
        folder=root if name=="Re300" else parent/name
        folder.mkdir(exist_ok=True)
        doc=dict(t.doc,case_id=name,operation_id="new"+str(pattern[0]))
        put(folder/t.task.name,doc)
        (folder/"paper.txt").write_text(source)
        task,file=legacy(tmp_path/name,pattern,doc,report_only=True,compiled=True)
        (task.parent/"paper.txt").write_text(source)
        cases[folder.name]=dict(case_id=name,operation_id=doc["operation_id"],task=t.task.name,
            task_sha256=m.sha(folder/t.task.name),legacy_task=str(task),legacy_task_sha256=m.sha(task),
            ledger_sha256=m.sha(file),reference=dict(case_id=name,source="fixture",metrics_sha256=m.wf.digest(doc["metrics"])))
    reg=parent/"fyp.json"
    selection=tmp_path/"selection.json"
    put(selection,dict(root=str(parent),authorized=True,authorization_ref="synthetic",host=m.socket.gethostname(),
                 round_id="fresh",paper="paper",paper_sha256=m.sha(root/"paper.txt"),
                 selected=[dict(case,directory=name) for name,case in cases.items()]))
    import pytest
    spec=m.wf.read(selection)
    with pytest.raises(ValueError,match="digest"):
        queue.prepare(selection,"0"*64)
    put(selection,dict(spec,authorized=False))
    with pytest.raises(ValueError,match="unbound"):
        queue.prepare(selection,m.sha(selection))
    put(selection,spec)
    assert queue.prepare(selection,m.sha(selection))==m.sha(reg)
    with pytest.raises(FileExistsError):
        queue.prepare(selection,m.sha(selection))
    changed=m.wf.read(reg)
    changed["cases"][root.name]["reference"]["metrics_sha256"]="0"*64
    with pytest.raises(ValueError,match="reference"):
        queue.validate(reg,changed)

    file=tmp_path/"host.json"
    key=m.prepare(t.task,file,drill=True)
    service=m.Service(file,key)
    request.addfinalizer(service.close)
    api=m.create(service)
    args=dict(operation_id="new300",enrollment_sha256=key)
    assert "QUEUED_ONLY" in str(asyncio.run(api.call_tool("workflow_run",args)))
    service.disconnect()  # observer EOF after acceptance does not cancel the Job
    result=service.future.result()
    print(result.get("state"),result.get("reason"),calls)
    assert result["state"]=="CONDITIONAL_PASS",result
    assert result["remaining"]==["Re100","Re500","Re800","Re1000"] and not result["workflow_complete"]
    assert calls==[1,2]
    assert [r["decision"] for r in result["case"]["rounds"]][-2:]==["REVERT","KEEP"]
    rows=m.campaign.ledger_rows(t.task)
    assert len(rows)==3 and all(r["independent_sha256"] for r in rows)
    assert len({r["deadline_ns"] for r in rows})==1
    import sqlite3
    from contextlib import closing
    with closing(sqlite3.connect(parent/".fyp.sqlite3")) as db:
        done={n:m.wf.decode(e) for n,e in db.execute("select name,event from journal order by rowid")}
    with pytest.raises(ValueError,match="unregistered"):
        queue.neighbors(parent,cases,"Re100",{})
    queue.neighbors(parent,cases,"Re100",done)
    again=m.Service(file,key)
    request.addfinalizer(again.close)
    assert again.work("new300")["state"]=="HOLD_RECONCILE"
    assert m.campaign.ledger_rows(t.task)==rows

"""Single-case first enrollment and resumed FYP queue, synthetic Fluent only."""
import asyncio
import json
import tempfile
from scripts import managed_queue
from server import managed_workflow as m, vendor_connect, fyp_managed
import test_channel_revision


def test_first_fluent252(tmp_path,monkeypatch,request):
    parent=tmp_path/"round"
    parent.mkdir()
    monkeypatch.setattr(tempfile,"tempdir",str(parent))
    fixture=test_channel_revision.ChannelRebuild()
    fixture.setUp()
    request.addfinalizer(fixture.doCleanups)
    t=fixture.t
    root=t.f.root
    monkeypatch.setattr(tempfile,"tempdir",str(tmp_path))
    (root/"paper.txt").write_text("synthetic reference")
    (root/"prepared.cas.h5").write_bytes(b"fixture")
    t.f.write(dict(t.f.plan,version="25.2",case_id="A",operation_id="op",case="prepared.cas.h5"))
    t.doc.update(operation_id="op",paper_file="paper.txt",solver="fluent",target_figure="A")
    t.doc["revision"]["stop_receipt"]="stop-drill/stop.json"
    t.doc["improvement"].update(trial_policy="response-v1",max_revisions="until_deadline")
    t.task.write_text(json.dumps(t.doc))
    m.wf.run(t.task,False,True)
    entry=dict(directory=root.name,case_id="A",operation_id="op",task=t.task.name,
               task_sha256=m.sha(t.task),admission="first-managed-v1",never_submitted=True,
               reference=dict(case_id="A",source="fixture",metrics_sha256=m.wf.digest(t.doc["metrics"])))
    selection=tmp_path/"selection.json"
    selection.write_text(json.dumps(dict(root=str(parent),paper="paper",paper_sha256=m.sha(root/"paper.txt"),
         authorized=True,authorization_ref="fixture",host=m.socket.gethostname(),round_id="new",selected=[entry])))
    fyp_managed.prepare(selection,m.sha(selection))
    file=tmp_path/"profile.json"
    key=m.prepare(t.task,file,drill=True)
    profiles=[(file,key)]
    cmd=[s.replace('session.get_fluent_version.return_value="24.2"',
        'api.__version__="0.40.1"\nsession.get_fluent_version.return_value="25.2"') for s in t.cmd]
    monkeypatch.setattr(m.lc,"command",lambda mode:cmd)
    observed=[]
    async def invoke(profile,digest,operation):
        service=m.Service(profile,digest)
        api=m.create(service)
        args=dict(operation_id=operation,enrollment_sha256=digest)
        try:
            assert json.loads((await api.call_tool("workflow_run",args))[0].text)["state"]=="QUEUED_ONLY"
            service.future.result(timeout=30)
            result=json.loads((await api.call_tool("workflow_status",args))[0].text)
            observed.append(result)
            return result
        finally:
            service.disconnect()
    monkeypatch.setattr(managed_queue,"invoke",invoke)
    monkeypatch.setattr(vendor_connect,"isolated_api",lambda:dict(api=None))
    assert asyncio.run(managed_queue.supervise(profiles,once=True))==3
    assert observed[-1]["state"]=="HOLD_PREPARATION" and not m.campaign.ledger_rows(t.task)
    monkeypatch.setattr(vendor_connect,"isolated_api",lambda:dict(api="0.40.1"))
    assert asyncio.run(managed_queue.supervise(profiles,once=True))==0,observed[-1]
    assert observed[-1]["case_complete"] and observed[-1]["workflow_complete"]
    assert asyncio.run(managed_queue.supervise(profiles,once=True))==0 and len(observed)==2
    row,=m.campaign.ledger_rows(t.task)
    assert row["submissions"]==1 and row["ready"]["pid"]!=row["readback"]["pid"]
    assert row["readback"]["additional_iterations"]==row["active_at_close"]==row["exit_code"]==0

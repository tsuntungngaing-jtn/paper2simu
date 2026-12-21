"""Offline phase contract, scope and failure telemetry. No native launch."""
import hashlib
import json
import sqlite3
import time

import pytest
from server import phase_restart as phase, transient
from server.science_workflow import digest
from server.fluent_round import content_digest
from test_transient import plan


def staged(tmp_path):
    p=plan()
    storage=tmp_path/'.paper2simu-local'
    folder=storage/'run-source'
    native=folder/'comsol-source'
    native.mkdir(parents=True)
    point=native/'point-1.mph'
    point.write_bytes(b'synthetic field')
    (folder/'NativeRecipe.java').write_bytes(b'synthetic recipe')
    p['case_sha256']=hashlib.sha256(b'synthetic recipe').hexdigest()
    (folder/'plan.json').write_text(json.dumps(p))
    receipt=point.with_suffix('.json')
    h=hashlib.sha256(point.read_bytes()).hexdigest()
    stamp=digest(p['transient'])
    row=dict(operation_id='a',folder=str(folder),ready=dict(folder=str(native)),
             input_sha256=p['case_sha256'],time_contract=stamp,state='TIMEOUT',
             active_at_close=0,deadline_ns=123+14400*10**9)
    row.update(paper=p["paper"],case_id=p["case_id"],solver="comsol",exit_code=124,
               submissions=1,first_submit_ns=123,plan_sha256=content_digest(p))
    terminal=json.dumps(row).encode()
    (folder/'terminal-c2.json').write_bytes(terminal)
    row['terminal_sha256']=hashlib.sha256(terminal).hexdigest()
    with sqlite3.connect(storage/'cases.sqlite3') as db:
        db.execute("create table cases(paper,id,op,data)")
        db.execute("insert into cases values('heat','a','a',?)",(json.dumps(row),))
    receipt.write_text(json.dumps(dict(index=1,checkpoint=point.name,operation='a',
        recipe=p['case_sha256'],contract=stamp,deadline_ns=123+14400*10**9,reopened_s=5,sha256=h)))
    p['operation_id']='new-phase'
    p['transient'].update(strict=True,phase=dict(
        file=str(point),continuous_fields={"comp1.T":.01},study='std1',start_s=5,outputs=[[10,5],[15,2.5]],
        sha256=h,receipt_sha256=hashlib.sha256(receipt.read_bytes()).hexdigest(),
        collapse_s=.001,retry_initial_s=.05,maxsegiter=30,basis='synthetic'))
    return p,point


def test_nonzero_origin_and_pin(tmp_path):
    p,f=staged(tmp_path)
    c=transient.contract(p)
    assert phase.grid(c)==[5,10,12.5,15]
    assert phase.source(p)==f
    f.write_bytes(b'changed')
    with pytest.raises(ValueError):
        phase.source(p)


@pytest.mark.parametrize("field,bad",[('case_id','B'),('operation_id','a'),('paper','foreign'),
                                     ('version','6.3')])
def test_scope(tmp_path,field,bad):
    p,_=staged(tmp_path)
    p[field]=bad
    with pytest.raises(ValueError):
        phase.source(p)


@pytest.mark.parametrize("field,bad",[('outputs',[[15,3]]),('collapse_s',.1),('start_s',0),
                                      ('retry_initial_s',1),('study','../bad')])
def test_contract(tmp_path,field,bad):
    p,_=staged(tmp_path)
    p['transient']['phase'][field]=bad
    with pytest.raises(ValueError):
        transient.contract(p)


def test_nonlinear_failures_are_not_rejections(tmp_path):
    p,_=staged(tmp_path)
    monitor=transient.Monitor(tmp_path,p['transient'],time.time_ns()+10**12)
    log=tmp_path/'progress.log'
    log.write_bytes(b'Step Time Stepsize Res Jac Sol Order Tfail NLfail\n1 5 0.01 4 3 4 1 0 0\n')
    monitor.poll()
    with log.open('ab') as stream:
        stream.write(b'5 5 0.00048 out 12 8 12 1 0 1\n')
    monitor.poll()
    sample=json.loads((tmp_path/'transient.jsonl').read_text())
    assert sample['tfail']==0 and sample['nlfail']==1 and sample['reject_rate'] is None
    assert sample['action']=='SAVE_AND_DIAGNOSE'

def test_phase_worker_clock_and_breaks(tmp_path):
    import io
    from types import SimpleNamespace
    from server.local_workers import LocalJava
    p,_=staged(tmp_path)
    c=p['transient']
    c['phase']['breaks_s']=[10]
    proc=SimpleNamespace(stdin=io.BytesIO())
    w=object.__new__(LocalJava)
    w.key='session'
    w.process=proc
    w.folder=tmp_path
    w.transient=transient.contract(p)
    w.recheck=lambda: None
    w.send("PREPARE")
    def ack(message):
        if message.startswith("POINT "):
            part=message.split()[1]
            (tmp_path/("point-"+part+".mph")).write_bytes(b"synthetic")
        else:
            assert message=="RETURNED"
    w.receive=ack
    deadline=time.time_ns()+10**12
    last=transient.advance(w,p,deadline)
    first=json.loads((tmp_path/'point-1.json').read_text())
    assert first['deadline_ns']==last['deadline_ns']==deadline
    assert first['prior_s']==5 and first['reopened_s']==last['prior_s']==10
    assert last['reopened_s']==15 and last['source']=='verified_copy'
    lines=proc.stdin.getvalue().decode().splitlines()
    assert lines[0]=="PREPARE_PHASE session"
    assert lines[-3:]==["SOLVE session","ADVANCE session 10 0.5","ADVANCE session 15 0.5"]


def test_ordinary_segment_without_external_source(tmp_path):
    import io
    from types import SimpleNamespace
    from server.local_workers import LocalJava
    p=plan()
    c=p['transient']
    c['in_segment']=dict(collapse_s=1e-5,retry_initial_s=.1,basis="synthetic")
    w=object.__new__(LocalJava)
    w.transient=transient.contract(p)
    w.process=SimpleNamespace(stdin=io.BytesIO())
    w.key="x"
    w.send("PREPARE")
    assert w.process.stdin.getvalue().splitlines()[::2]==[b"PREPARE_ADAPT x",b"1e-05 0.1"]
    c['initial_s']=1e-6
    with pytest.raises(ValueError):
        transient.contract(p)


def test_tampered_receipt_and_live_parent(tmp_path):
    p,f=staged(tmp_path)
    with sqlite3.connect(f.parents[2]/'cases.sqlite3') as db:
        row=json.loads(db.execute("select data from cases").fetchone()[0])
        row["active_at_close"]=1
        db.execute("update cases set data=?",(json.dumps(row),))
    with pytest.raises(ValueError,match="unverified"):
        phase.source(p)
    f.with_suffix('.json').write_bytes(b'{}')
    with pytest.raises(ValueError,match="receipt"):
        phase.source(p)

@pytest.mark.parametrize("bad",[{},{"comp1.u":-1},{"a b":.01}])
def test_fields_required(tmp_path,bad):
    p,_=staged(tmp_path)
    p['transient']['phase']['continuous_fields']=bad
    with pytest.raises(ValueError):
        transient.contract(p)


def test_absolute_grid_with_nonzero_offset(tmp_path):
    p,_=staged(tmp_path)
    c=p['transient']
    c.update(target_s=11.5,output_s=2,checkpoint_s=6.5)
    c['phase'].update(outputs=[[9,2],[11.5,2.5]],breaks_s=[9])
    assert phase.grid(transient.contract(p))==[5,7,9,11.5]
    c['phase']['breaks_s']=[10]
    with pytest.raises(ValueError):
        transient.contract(p)


def test_unsigned_terminal_refused(tmp_path):
    p,f=staged(tmp_path)
    (f.parents[1]/"terminal-c2.json").write_text("{}")
    with pytest.raises(ValueError,match="terminal"):
        phase.source(p)


def test_standalone_classpath_only_omits_osgi_bridge(tmp_path):
    import zipfile
    from scripts.check_comsol_java import phase_classpath
    plugins=tmp_path/"plugins"
    plugins.mkdir()
    for name in ["org.osgi.slf4j.osgi-version.jar","api.jar","sqlite.jar"]:
        (plugins/name).touch()
    phase_classpath(tmp_path,tmp_path)
    with zipfile.ZipFile(tmp_path/"phase-classpath.jar") as z:
        info=z.read("META-INF/MANIFEST.MF").replace(b"\r\n ",b"")
    assert b"api.jar" in info and b"sqlite.jar" in info and b"org.osgi.slf4j.osgi-" not in info

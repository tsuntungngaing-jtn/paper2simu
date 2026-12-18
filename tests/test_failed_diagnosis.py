"""Synthetic ledger and PC8 reported flux excerpt. No solver."""
import json
import os
import sqlite3
import subprocess
import sys
from pathlib import Path

import pytest

from server import local_cases as lc
from server.failed_diagnosis import channel

VOLUME = dict(domain="fluid",outlet="outlet",source="PC8 C and D",
              mass_kg_s=dict(inlet=.017912804,outlet=-.016478776),
              heat_W=dict(inlet=-4990.638,wall=21009.867,outlet=-15195.197),
              directional=dict(domain="fluid",outlet="outlet",forwardm=-.11069521854619,
                               forwardmT=-35.20310736290241,reversem=.09421644280794736,
                               reversemT=26.66325331464912))


def test_weights():
    d = channel(dict(VOLUME,wall_K=363,inlet_K=290))
    assert d["log_domain"]=="INVALID"
    assert d["signed_K"]==pytest.approx(518.23352559)
    assert d["absolute_K"]==pytest.approx(301.91722750)
    assert d["heat_net_W"]==pytest.approx(824.032)
    assert round(d["mass_pct_inlet"],3)==8.006
    assert round(d["heat_pct_wall"],3)==3.922
    for change in (dict(forwardm=1),dict(domain="wrong"),dict(outlet="another"),
                   dict(forwardmT=float("nan")),dict(reversem=0)):
        with pytest.raises(ValueError):
            channel(dict(VOLUME,directional=dict(VOLUME["directional"],**change)))
    with pytest.raises(ValueError):
        channel(dict(VOLUME,heat_W={"wall":5}))


def test_one_window():
    volume = dict(VOLUME,window="last",reverse_area_pct=77.5)
    split = dict(volume["directional"],source=volume["source"],window="last")
    assert channel(dict(volume,directional=split))["reverse_area_pct"]==77.5
    for bad in (dict(source="other"),dict(window="first"),dict(binding="other"),
                dict(job_id="other")):
        with pytest.raises(ValueError):
            channel(dict(volume,directional=dict(split,**bad)))
    with pytest.raises(ValueError):
        channel(dict(volume,reverse_area_pct=101))


def fixture(root, **changes):
    folder=root/".paper2simu-local"/"run-test"
    folder.mkdir(parents=True)
    plan=dict(operation_id="op",paper="test",case_id="case",solver="fluent",
              iterations=1200,case="input.cas.h5")
    write=lc.fr.publish
    write(root/"task.json",dict(plan="plan.json",**plan))
    write(root/"plan.json",plan)
    (root/plan["case"]).write_bytes(b"input")
    (folder/"current.cas.h5").write_bytes(b"input")
    stamp=lc.fr._hash(folder/"current.cas.h5")
    write(folder/"plan.json",dict(plan,case_sha256=stamp))
    row=dict(plan,folder=str(folder),state="FAILED",first_submit_ns=10,finished_ns=30,
             deadline_ns=10+lc.FOUR_HOURS_NS,input_sha256=stamp,
             plan_sha256=lc.fr.content_digest(plan),job_root_pid=os.getpid(),job_created=1,
             supervisor_pid=os.getpid(),supervisor_birth=1,submissions=1,exit_code=1,
             active_at_close=0,save_receipt_present=True,ready=dict(pid=118),
             returned=dict(iteration_limit=1200,iteration_delta=None,at_ns=20))
    for name in ("ready","returned"):
        write(folder/(name+".json"),row[name])
    write(folder/"release.json",dict(operation_id="op",deadline_ns=row["deadline_ns"]))
    pair={}
    for name in ("result.cas.h5","result.dat.h5"):
        (folder/name).write_bytes(name.encode())
        pair[name]=lc.fr._hash(folder/name)
    write(folder/"saved.json",pair)
    write(folder/"extraction-error.json",dict(operation="op",pid=119,saved=pair,
          folder=str(folder),reason="NONFINITE_OR_INVALID_JSON",diagnostic_values={"Nu":None}))
    row.update(changes)
    db=sqlite3.connect(folder.parent/"cases.sqlite3")
    db.execute("create table cases(paper,id,op,data,primary key(paper,id))")
    lc.store(db,plan,row)
    db.close()
    return folder


def invoke(root,*args,mode="diagnose",code=0):
    db=root/".paper2simu-local"/"cases.sqlite3"
    before=db.read_bytes()
    cmd=[sys.executable,"-I","-B",str(Path(__file__).resolve().parents[1]/"scripts/case_flow.py"),
         mode,str(root/"task.json"),*args]
    res=subprocess.run(cmd,capture_output=True,text=True,timeout=15)
    assert res.returncode==code,(res.stdout,res.stderr)
    assert db.read_bytes()==before
    return json.loads(res.stdout)


@pytest.mark.skipif(sys.platform!="win32",reason="Windows Job identity")
def test_real_cli(tmp_path):
    folder=fixture(tmp_path)
    r=invoke(tmp_path)
    assert r["state"]=="FAILED" and not r["can_fit"] and not r["can_revise"]
    assert r["new_submissions"]==0 and r["best"] is None and r["reopen"]=="NOT_VERIFIED"
    assert r["diagnostic_values"]=={"Nu":None}
    assert r["conservation"]==r["termination"]=="UNKNOWN"
    obs=tmp_path/"observations.json"
    lc.fr.publish(obs,dict(binding=r["binding"],volume=VOLUME))
    d=invoke(tmp_path,"--observations",obs)
    assert d["conservation"]["signed_K"]==pytest.approx(518.23352559)
    assert d["metrics"]=="UNSCORABLE" and not d["execution_performed"]
    lc.fr.publish(obs,dict(binding="other",volume=VOLUME))
    invoke(tmp_path,"--observations",obs,code=2)
    invoke(tmp_path,"--execute",code=2)
    assert "not cleanly CLOSED" in invoke(tmp_path,mode="revise",code=2)["error"]
    (folder/"result.dat.h5").write_bytes(b"altered")
    assert "checkpoint" in invoke(tmp_path,code=2)["error"]


@pytest.mark.skipif(sys.platform!="win32",reason="Windows Job identity")
@pytest.mark.parametrize("field",["state","active_at_close","job_created","deadline_ns","input_sha256","supervisor_birth"])
def test_refuse(tmp_path,field):
    from server.windows_job import process_identity
    changes=dict(state="SUBMITTED",active_at_close=1,job_created=process_identity(os.getpid()),
                 deadline_ns=33,input_sha256="bad",supervisor_birth=process_identity(os.getpid()))
    fixture(tmp_path,**{field:changes[field]})
    assert invoke(tmp_path,code=2)["auto_retry"] is False

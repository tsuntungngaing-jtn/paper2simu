"""Direct-run diagnostics never become managed submissions."""
import json
from pathlib import Path
import socket
import subprocess
import sys
import time

import pytest
from server import native_history as history
from scripts.history_stdio import History


def fixture(tmp_path):
    root=tmp_path/"evidence"
    root.mkdir()
    model=root/"A-v.mph"
    model.write_bytes(b"synthetic")
    (root/"targets.json").write_text('{"A":2}')
    (root/"index.csv").write_text("id,pid,read_pid,path,sha256,Q,ref\n"
            +f"A-v,10,12,{model},{history.sha(model)},3,2\n")
    (root/"read.log").write_text("INT inlet 2*(u*nx+v*ny+w*nz)*3[J/(kg*K)] -1\n"
            "INT outlet 2*(u*nx+v*ny+w*nz)*3[J/(kg*K)] 4\n"
            "CUT,A-v,0,0,1,1\nCUT,A-v,1,0,1,3\n")
    start=int(time.time())-15000
    clock=tmp_path/"A.clock"
    clock.write_text(str(start))
    phases=[]
    for i,code in enumerate([0,1,0]):
        mode="solve" if not i else "read"
        phases.extend([dict(mode=mode,pid=10+i,time=start+2*i,deadline=start+14400,
                            cmd=["java.exe","-cp",str(root),"NativeRecipe","A-v",mode]),
                       dict(time=start+2*i+1,exit=code,active=0)])
    def write():
        (root/"events.jsonl").write_text("\n".join(map(json.dumps,phases)))
        files={p.name:history.sha(p) for p in root.iterdir() if p!=model}
        profile=tmp_path/"profile.json"
        profile.write_text(json.dumps(dict(host=socket.gethostname(),paper="paper",schema="direct-java-history-v1",
            clocks={"A":dict(path=str(clock),sha256=history.sha(clock))},
            kind="outer-port",index="index.csv",reference="targets.json",root=str(root),sources=files,
            cases={"A-v":dict(case_id="A",readback="read.log",journals=["events.jsonl"])})))
        return profile,history.sha(profile),tmp_path/"review.json"
    return phases,write,model


def test_history_stdio(tmp_path):
    phases,write,model=fixture(tmp_path)
    profile,pin,out=write()
    source={p:history.sha(p) for p in model.parent.iterdir()}
    cmd=[sys.executable,str(Path(__file__).resolve().parents[1]/"scripts/managed_queue.py"),
         "--history",str(profile),pin,str(out)]
    for _ in range(2):
        process=subprocess.run(cmd,check=True,capture_output=True,timeout=60)
        result=json.loads(process.stdout)
        assert result["entry"]=="mcp.workflow_run" and result["new_submissions"]==0
        assert not result["case_complete"] and not result["release_authorized"]
        assert result["receipt_sha256"]==history.sha(out)
    case=json.loads(out.read_bytes())["cases"]["A"]
    assert case["clock_state"]=="EXPIRED" and case["deadline_ns"]==phases[0]["deadline"]*10**9
    attempt,=case["attempts"]
    assert attempt["scores"]["net_W"]["error"]==.5
    assert attempt["diagnosis"]["outside_sections_W"]==1
    assert [r["exit"] for r in attempt["events"]]==[0,1,0]
    assert source=={p:history.sha(p) for p in model.parent.iterdir()}
    service=History(profile,pin,out)
    assert service.call("history-"+pin,pin,False)["state"]=="HISTORY_ANALYZED"
    model.write_bytes(b"changed")
    assert service.call("history-"+pin,pin,True)["state"]=="HOLD_RECONCILE"


@pytest.mark.parametrize("fault",["clock","pid","active","failed","source","partial","future","model","wrong_host","clock_file","swap"])
def test_reject(tmp_path,fault):
    phases,write,model=fixture(tmp_path)
    if fault=="clock":phases[2]["deadline"]+=1
    if fault=="pid":phases[4]["pid"]=10
    if fault=="active":phases[1]["active"]=1
    if fault=="failed":phases[-1]["exit"]=1
    if fault=="partial":phases.pop()
    if fault=="future":phases[-1]["time"]=int(time.time())+30
    if fault=="model":phases[0]["cmd"][-2]="B-v"
    profile,pin,out=write()
    if fault=="clock_file":(tmp_path/"A.clock").write_text("1")
    if fault=="swap":out.write_text("foreign")
    if fault=="source":(model.parent/"read.log").write_text("changed")
    if fault=="wrong_host":
        profile.write_text(json.dumps(dict(json.loads(profile.read_bytes()),host="other-host")))
        pin=history.sha(profile)
    with pytest.raises(ValueError):
        history.archive(profile,pin,out)
    assert out.read_text()=="foreign" if fault=="swap" else not out.exists()


def test_channel_crosscheck():
    raw="height=1\nlength=2\nqin=2\nqout=2\npin=4\npout=0\nwall=8\ntu=6\nvolu=2\nTw=4\nTb=3\ndp=4\nRe=4\nf=2\nNu=2\npu3=6\npu7=0"
    plan=dict(height_m=1,length_m=2,rho=1,mu=1,flux=1,k=1,Darcy=4,Nu=2)
    row=dict(dp=4,Re=4,Darcy=2,Nu=2)
    values,diag=history.channel(raw,row,plan)
    assert values["Darcy"]["error"]==.5 and diag["required_mean_dp_Pa"]==8
    assert diag["flow_weighted_dp_diagnostic_Pa"]==3
    with pytest.raises(ValueError):
        history.channel(raw,dict(row,Darcy=4),plan)
    bounds="\nMinLine3=3\nMaxLine3=5\nMinLine7=0\nMaxLine7=0"
    values,diag=history.channel(raw+bounds,row,plan)
    assert diag["same_section_nonnegative_weights"]["ruled_out"]
    assert values["Darcy"]["actual"]==2


def test_common_loss_is_diagnostic_only():
    def trial(key,q):
        return dict(id=key,failed_solve=False,scores=dict(net_W=history.score(q,1.)),
                    diagnosis=dict(outside_sections_W=.5))
    # Exactly touching open ends do not meet the strict criterion.
    first=trial("low",1.3)
    result=history.common_loss([first,trial("high",1.)])
    assert result["uniform_loss_W"]["ruled_out"] and result["uniform_outside_fraction"]["ruled_out"]
    assert first["scores"]["net_W"]["actual"]==1.3
    assert not history.common_loss([first,trial("high",1.1)])["uniform_loss_W"]["ruled_out"]

"""Actual stdio transport against a deterministic protocol fixture, not Codex."""
import subprocess
import sys
import hashlib
import pytest
from server.codex_app_server import AppServer
from test_round13_protocol import fixture_schema
from server.app_protocol import AppProtocol

FAKE = r'''
import sys,json
prompt=""
def send(o):
    print(json.dumps(o),flush=True)
for line in sys.stdin:
    x=json.loads(line)
    m=x.get("method")
    if m=="initialized":
        continue
    p=x.get("params",{})
    if m=="initialize":
        r={"userAgent":"fixture","platformFamily":"fixture"}
    elif m=="thread/start":
        assert p["approvalPolicy"]=="never" and p["sandbox"]=="read-only"
        r={"thread":{"id":"t1","ephemeral":False},"approvalPolicy":"never","sandbox":{"type":"readOnly","networkAccess":False}}
    elif m=="turn/start":
        assert p["threadId"]=="t1" and p["sandboxPolicy"]["access"]["type"]=="restricted"
        prompt=p["input"][0]["text"]
        send({"method":"turn/started","params":{"threadId":"t1","turn":{"id":"v1","status":"inProgress"}}})
        r={"turn":{"id":"v1","status":"inProgress"}}
    elif m=="thread/read":
        assert p["threadId"]=="t1"
        r={"thread":{"id":"t1","turns":[{"id":"v1","status":"completed","items":[
           {"type":"userMessage","content":[{"type":"text","text":prompt}]},
           {"type":"agentMessage","id":"out","text":"fixture output"},
           {"type":"reasoning","id":"private","summary":["not retained"]}]}]}}
    else:
        raise AssertionError(m)
    send({"id":x["id"],"result":r})
    if m=="turn/start":
        send({"method":"turn/completed","params":{"threadId":"t1","turn":{"id":"v1","status":"completed"}}})
'''

def test_stdio_protocol_and_exact_original_input(tmp_path):
    process=subprocess.Popen([sys.executable,"-u","-c",FAKE],stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=subprocess.PIPE)
    try:
        client=AppServer(process,timeout=5,protocol=AppProtocol(fixture_schema(True),"RESTRICTED_ACCESS"))
        t=client.start_thread(tmp_path)
        v=client.start_turn(t,"Read fixture")
        client.wait_terminal(t,v)
        r=client.read_turn(t,v)
        assert r["status"]=="completed"
        assert r["input_sha256"]==hashlib.sha256(b"Read fixture").hexdigest()
        assert r["outputs"]==[{"id":"out","text":"fixture output"}]
        with pytest.raises(PermissionError):
            client.rpc("command/exec",{})
        client.close()
        assert process.wait(timeout=5)==0
    finally:
        if process.poll() is None:
            process.terminate()
            process.wait(timeout=5)
        for s in (process.stdin,process.stdout,process.stderr):
            s.close()

# The controlled provider persists an original operation across process restarts.
# Unlike a live connection, the replacement process emits no completion event.
RECOVERY_FAKE = r'''
import sys,json
from pathlib import Path
store=Path(sys.argv[1]); log=Path(sys.argv[2]); mode=sys.argv[3]
reads=0
for line in sys.stdin:
    x=json.loads(line); m=x.get("method"); p=x.get("params",{})
    with log.open("a",encoding="utf-8") as f:
        f.write(m+"\n")
    if m=="initialized": continue
    if m=="initialize": r={"userAgent":"fixture"}
    elif m=="thread/start":
        assert mode=="initial" and not store.exists()
        r={"thread":{"id":"t1","ephemeral":False},"approvalPolicy":"never","sandbox":{"type":"readOnly","networkAccess":False}}
    elif m=="turn/start":
        assert mode=="initial" and p["threadId"]=="t1" and not store.exists()
        store.write_text(json.dumps(p["input"][0]["text"]),encoding="utf-8")
        r={"turn":{"id":"v1","status":"inProgress"}}
    elif m=="thread/read":
        assert mode!="initial" and p["threadId"]=="t1"
        reads+=1
        status="completed" if mode=="recover" and reads>=2 else "inProgress"
        r={"thread":{"id":"t1","turns":[{"id":"v1","status":status,"items":[
          {"type":"userMessage","content":[{"type":"text","text":json.loads(store.read_text(encoding="utf-8"))}]},
          {"type":"agentMessage","id":"out","text":"original output"}]}]}}
    else: raise AssertionError(m)
    print(json.dumps({"id":x["id"],"result":r}),flush=True)
'''


def test_restart_wait_reads_original_without_completion_notification(tmp_path):
    store=tmp_path/"provider.json"; log=tmp_path/"requests.log"
    protocol=AppProtocol(fixture_schema(True),"RESTRICTED_ACCESS")
    def launch(mode,timeout):
        p=subprocess.Popen([sys.executable,"-u","-c",RECOVERY_FAKE,str(store),str(log),mode],
            stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=subprocess.PIPE)
        c=AppServer(p,timeout=5,protocol=protocol)
        c.timeout=timeout
        return p,c
    def close(p,c):
        c.close()
        try: assert p.wait(timeout=5)==0
        finally:
            if p.poll() is None: p.kill(); p.wait(timeout=5)
            for stream in (p.stdin,p.stdout,p.stderr): stream.close()
    p,c=launch("initial",3)
    try:
        thread=c.start_thread(tmp_path)
        turn=c.start_turn(thread,"Original input")
    finally: close(p,c)
    p,c=launch("recover",3)
    try:
        assert not c.events
        c.wait_terminal(thread,turn)
        read=c.read_turn(thread,turn)
        assert read["status"]=="completed"
        assert read["input_sha256"]==hashlib.sha256(b"Original input").hexdigest()
        assert read["outputs"]==[{"id":"out","text":"original output"}]
    finally: close(p,c)
    p,c=launch("pending",0.35)
    try:
        with pytest.raises(TimeoutError): c.wait_terminal(thread,turn)
    finally: close(p,c)
    methods=log.read_text(encoding="utf-8").splitlines()
    assert methods.count("thread/start")==methods.count("turn/start")==1
    assert methods.count("thread/read")>=4

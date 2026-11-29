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

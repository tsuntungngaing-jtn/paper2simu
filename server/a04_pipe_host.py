"""Opt-in local-only Windows named-pipe fixture endpoint + per-worker MCP bridge.

No service/user/ACL creation, no production attach, no solve. Administrator
must provision protected directories, registry, trust and process access.
"""
import argparse
import hashlib
import json
import os
from pathlib import Path
from contextlib import closing
import re
import struct
import sys
import time
import uuid
from . import __version__
from .a04_signed_build import BuildEndpoint, Journal, DispatchUncertain, check, SID, _canonical_directory
from .a04_isolated_mph import IsolatedMphBuild, file_sha
from .a04_windows_peer import observe_connected_peer, local_process_identity, verify_pipe_server
from .coordination import Coordinator
from .review_authority import content_digest
from . import shared_guard

MAX=1024*1024
PIPE=re.compile(r"\\\\\.\\pipe\\Paper2Simu-A04-[A-Za-z0-9_-]{1,64}")
ACCESS=0x00100003  # SYNCHRONIZE + FILE_READ_DATA + FILE_WRITE_DATA; no create-instance bit.

def _pipe(name):
    check(isinstance(name,str) and PIPE.fullmatch(name),"exact local fixture pipe required")
    return name

def _read_exact(handle,n):
    import win32file
    data=bytearray()
    while len(data)<n:
        code,part=win32file.ReadFile(handle,n-len(data))
        if code or not part: raise OSError("truncated local pipe frame")
        data.extend(part)
    return bytes(data)

def receive(handle):
    n=struct.unpack("<I",_read_exact(handle,4))[0]
    check(0<n<=MAX,"bounded pipe frame required")
    return json.loads(_read_exact(handle,n))

def send(handle,payload):
    import win32file
    data=json.dumps(payload,ensure_ascii=False,allow_nan=False,separators=(",",":")).encode()
    check(len(data)<=MAX,"bounded response required")
    frame=struct.pack("<I",len(data))+data
    code,written=win32file.WriteFile(handle,frame)
    if code or written!=len(frame): raise OSError("incomplete pipe frame")

def call_pipe(name,expected_server,request):
    import win32file
    handle=win32file.CreateFile(_pipe(name),ACCESS,0,None,3,0x00100000|0x00010000,None)
    try:
        verify_pipe_server(handle,expected_server)
        send(handle,request)
        return receive(handle)
    finally: handle.Close()

def call_stable_live_pipe(name,expected_server,request):
    """Only the explicitly enrolled stable-SID signed live protocol uses this.

    Authenticate the exact real instance for the complete exchange. The caller
    separately verifies the challenge-bound enrolled Ed25519 signature.
    Do not use this as a replacement for other process-pinned pipe clients.
    """
    import win32file
    from .a04_windows_peer import observe_pipe_server
    check(isinstance(expected_server,dict) and set(expected_server)=={"sid"}
          and SID.fullmatch(expected_server["sid"]),"explicit stable live service SID required")
    handle=win32file.CreateFile(_pipe(name),ACCESS,0,None,3,0x00100000|0x00010000,None)
    try:
        actual=observe_pipe_server(handle)
        check(actual["sid"]==expected_server["sid"],"unexpected stable live service SID")
        send(handle,request)
        response=receive(handle)
        check(observe_pipe_server(handle)==actual,"live pipe server instance changed")
        return response
    finally:
        handle.Close()


def protected_json(path):
    p=Path(path)
    _canonical_directory(p.parent)
    check(p.is_absolute() and str(p.resolve(strict=True))==str(p) and p.is_file() and p.stat().st_nlink==1
          and not getattr(p.lstat(),"st_file_attributes",0)&0x400,"protected exact configuration file required")
    return json.loads(p.read_bytes())

def source_digest():
    h=hashlib.sha256()
    for p in sorted(Path(__file__).parent.glob("*.py")):
        h.update(p.name.encode()+b"\0"+p.read_bytes()+b"\0")
    return h.hexdigest()

def audit_event(directory,event):
    path=directory/(uuid.uuid4().hex+".json")
    with path.open("x",encoding="utf-8",newline="\n") as f:
        json.dump(event,f,ensure_ascii=False,allow_nan=False,indent=2)
        f.flush();os.fsync(f.fileno())
    return {"receipt_path":str(path),"receipt_sha256":file_sha(path)}

def _security(service_sid,worker_sids):
    import pywintypes,win32security
    check(SID.fullmatch(service_sid) and all(SID.fullmatch(s) for s in worker_sids),"explicit SID ACL required")
    # Protected DACL, no Everyone/Authenticated Users, no inheritance, no
    # FILE_CREATE_PIPE_INSTANCE for worker accounts.
    sddl="D:P(A;;GA;;;SY)(A;;GA;;;"+service_sid+")"+"".join(f"(A;;0x00100003;;;{s})" for s in sorted(set(worker_sids)))
    sa=pywintypes.SECURITY_ATTRIBUTES()
    sa.SECURITY_DESCRIPTOR=win32security.ConvertStringSecurityDescriptorToSecurityDescriptor(sddl,1)
    return sa

def serve(config_path):
    check(os.name=="nt","Windows fixture host required")
    import win32pipe,win32file,pywintypes
    cfg=protected_json(config_path)
    fields={"mode","pipe","service_sid","worker_sids","registry","trust","journal","audit_dir","output_root",
            "coordination_db","resource_id","endpoint_id","comsol_version","approved_commit","config_review_sha256"}
    check(set(cfg) in (fields,fields|{"autonomous_policy"}) and cfg["mode"]=="ISOLATED_FIXTURE_ONLY","exact fixture-only config required")
    check(os.environ.get("PAPER2SIMU_REQUIRE_A04_GATE")=="1","strict fixture runtime configuration required")
    from .native_first import digest
    check(digest(cfg["config_review_sha256"]) and re.fullmatch(r"[0-9a-f]{40}",cfg["approved_commit"]),"approved candidate/config fingerprint required")
    me=local_process_identity(os.getpid())
    check(me["sid"]==cfg["service_sid"] and me["sid"] not in cfg["worker_sids"],"dedicated service identity required")
    root=_canonical_directory(cfg["output_root"]);audit=_canonical_directory(cfg["audit_dir"])
    for key in ("registry","trust","journal","audit_dir","coordination_db"):
        check(not Path(cfg[key]).is_relative_to(root),"protected host state outside fixture outputs required")
    check(not Path(config_path).is_relative_to(root),"protected configuration required")
    c=Coordinator(cfg["coordination_db"],cfg["resource_id"])
    check(c.roots()==[root] and not any(not j["released"] for j in c.inspect()),"dedicated enrolled idle fixture resource required")
    journal=Journal(cfg["journal"])
    # Missing journal is a blocker; never silently initialize after restart.
    with closing(journal._db()) as db:
        check(db.execute("SELECT 1 FROM intents LEFT JOIN results USING(operation_id) WHERE results.operation_id IS NULL").fetchone() is None,
              "unresolved original write")
    policy_path=cfg.get("autonomous_policy")
    if policy_path is not None:
        from .autonomous_a04_review import FixtureTaskGate
        path=Path(policy_path)
        _canonical_directory(path.parent)
        check(path.is_absolute() and str(path.resolve())==str(path) and not path.is_relative_to(root),
              "protected task policy outside output root required")
        # A policy may be absent at first commissioning: only inspect is
        # possible. No unsigned or unscoped write route is enabled.
        task_gate=FixtureTaskGate(resource_id=cfg["resource_id"],endpoint_id=cfg["endpoint_id"],
                                  root=str(root),host_sid=me["sid"],
                                  load_policy=lambda:protected_json(policy_path),
                                  load_trust=lambda:protected_json(cfg["trust"]))
        task_authorize=task_gate.authorize
    else:
        task_authorize=None
    import mph
    client=mph.Client(cores=1,version=cfg["comsol_version"])
    host={"process":me,"source_sha256":source_digest(),"python_sha256":file_sha(Path(sys.executable)),
          "approved_commit":cfg["approved_commit"],"config_sha256":file_sha(config_path),"skill_version":__version__}
    provider=IsolatedMphBuild(client,root=root,resource_id=cfg["resource_id"],endpoint_id=cfg["endpoint_id"],host_fingerprint=host)
    def history(roots,jobs):
        check(roots==[root],"fixture root drift")
        shared_guard.check_history(roots,jobs)
    security=_security(cfg["service_sid"],cfg["worker_sids"])
    pipe=win32pipe.CreateNamedPipe(_pipe(cfg["pipe"]),3|0x00080000,0x8,1,65536,65536,0,security)
    try:
        print(json.dumps({"status":"FIXTURE_ENDPOINT_LISTENING","host":host,"provider_sha256":provider.fingerprint(),
                          "endpoint_id":cfg["endpoint_id"],"native_validation":"NOT_RUN"}),flush=True)
        while True:
            try:
                win32pipe.ConnectNamedPipe(pipe,None)
            except pywintypes.error as exc:
                if exc.winerror!=535: raise
            request=None;observed=None
            try:
                request=receive(pipe)
                registry=protected_json(cfg["registry"])
                check(isinstance(registry,list) and all(isinstance(r,dict) and r.get("sid") in cfg["worker_sids"] for r in registry),"registered worker SID not approved")
                for r in registry:
                    check(r.get("role") in {"A00","A01","A02","A03","A04","A05","A06","A07","A08","A09"},"unknown worker role")
                roles_by_sid={r["sid"]:{x["role"] for x in registry if x["sid"]==r["sid"]} for r in registry}
                check(all(len(roles)==1 for roles in roles_by_sid.values()),"distinct OS identities for role isolation required")
                with observe_connected_peer(pipe,registry,cfg["endpoint_id"]) as observe:
                    observed=observe()
                    # Status is read-only, no model creation or arbitrary API.
                    if isinstance(request,dict) and set(request)=={"inspect_model"}:
                        model_id=request["inspect_model"]
                        from .a04_signed_build import ID
                        check(isinstance(model_id,str) and ID.fullmatch(model_id),"model identifier required")
                        response={"decision":"READ_ONLY","observed_peer":observed,"provider_sha256":provider.fingerprint(),
                                  "state":provider._state(model_id),"model_sha256":provider.state_digest(model_id)}
                    else:
                        endpoint=BuildEndpoint(provider=provider,journal=journal,trust=protected_json(cfg["trust"]),
                                               coordinator=c,history_check=history,authorize_scope=task_authorize)
                        response=endpoint.dispatch(request,observe)
            except DispatchUncertain:
                response={"decision":"UNKNOWN","error":"original operation retained; reconcile before further writes"}
            except PermissionError as exc:
                response={"decision":"DENY","error":str(exc)}
            except Exception as exc:
                response={"decision":"BLOCKED","error_type":type(exc).__name__,"error":"inspect protected host log; do not retry"}
            try:
                response.update(audit_event(audit,{"at_ns":time.time_ns(),"request":request,"observed_peer":observed,
                         "provider_sha256":provider.fingerprint(),"response":dict(response),"host":host}))
                send(pipe,response)
                win32file.FlushFileBuffers(pipe)
            except (OSError,pywintypes.error):
                # Lost reply does not invalidate persisted intent/receipt or allow replay.
                pass
            finally:
                try: win32pipe.DisconnectNamedPipe(pipe)
                except pywintypes.error: pass
    finally: pipe.Close()

def mcp_proxy(config_path):
    from mcp.server.fastmcp import FastMCP
    cfg=protected_json(config_path)
    check(set(cfg)=={"pipe","expected_server"},"exact protected worker proxy configuration required")
    server=FastMCP("Paper2Simu-A04-Fixture")
    @server.tool()
    def a04_fixture_inspect(model_id:str)->dict:
        """Read the fixture model and actual provider identity; no native mutation."""
        return call_pipe(cfg["pipe"],cfg["expected_server"],{"inspect_model":model_id})
    @server.tool()
    def a04_fixture_write(scope:dict,approvals:list[dict])->dict:
        """One signed create, parameter or fresh-save action. Never solve."""
        return call_pipe(cfg["pipe"],cfg["expected_server"],{"scope":scope,"approvals":approvals})
    server.run(transport="stdio")

def main():
    parser=argparse.ArgumentParser(description=__doc__)
    sub=parser.add_subparsers(dest="command",required=True)
    for cmd in ("serve","mcp","init-journal"):
        p=sub.add_parser(cmd);p.add_argument("path",type=Path)
    args=parser.parse_args()
    if args.command=="serve": serve(args.path)
    elif args.command=="mcp": mcp_proxy(args.path)
    else: Journal(args.path).initialize()

if __name__=="__main__": main()

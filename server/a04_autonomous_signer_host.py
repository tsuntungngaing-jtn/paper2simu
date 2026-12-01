"""Windows local-only autonomous A05 or A07 reviewer signing service.
Run one separately protected service/credential per role. No key access from
Agent, A00 or A04, no remote endpoint, no native writes, no automatic ACL setup.
"""
import argparse
import base64
import hashlib
import json
import os
import time
from pathlib import Path
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from cryptography.hazmat.primitives.serialization import Encoding,PrivateFormat,PublicFormat,NoEncryption
from .a04_pipe_host import protected_json,_security,_pipe,receive,send,call_pipe,audit_event
from .a04_signed_build import check,_canonical_directory
from .a04_windows_peer import local_process_identity,observe_connected_peer
from .autonomous_a04_review import KINDS,validate_policy,review_and_sign
from .review_authority import content_digest

def _key_file(path):
    p=Path(path);_canonical_directory(p.parent)
    check(p.is_absolute() and str(p.resolve(strict=True))==str(p) and p.is_file() and p.stat().st_nlink==1
          and not getattr(p.lstat(),"st_file_attributes",0)&0x400,"protected exact private key required")
    return Ed25519PrivateKey.from_private_bytes(p.read_bytes())

def public_record(key):
    raw=key.public_key().public_bytes(Encoding.Raw,PublicFormat.Raw)
    return {"public_key":base64.b64encode(raw).decode(),"fingerprint_sha256":hashlib.sha256(raw).hexdigest()}

def initialize_key(path):
    """Explicit first provisioning under the signing service identity only.
    Windows administrator must have already protected the parent ACL.
    No automatic regeneration, no private bytes printed.
    """
    p=Path(path);_canonical_directory(p.parent)
    check(p.is_absolute() and str(p)==str(p.resolve()),"exact protected key path required")
    key=Ed25519PrivateKey.generate()
    fd=os.open(p,os.O_WRONLY|os.O_CREAT|os.O_EXCL,0o600)
    with os.fdopen(fd,"wb") as f:
        f.write(key.private_bytes(Encoding.Raw,PrivateFormat.Raw,NoEncryption()));f.flush();os.fsync(f.fileno())
    return public_record(key)

def _load_config(path):
    cfg=protected_json(path)
    check(set(cfg)=={"role","pipe","policy","registry","key_path","audit_dir"} and cfg["role"] in KINDS,
          "exact independently enrolled signer config required")
    return cfg

def serve(config_path):
    check(os.name=="nt","Windows reviewer host required")
    import win32pipe,win32file,pywintypes
    cfg=_load_config(config_path);role=cfg["role"]
    policy=validate_policy(protected_json(cfg["policy"]))
    me=local_process_identity(os.getpid())
    check(me["sid"]==policy["service_sids"][role],"actual dedicated signer service SID required")
    key=_key_file(cfg["key_path"])
    audit=_canonical_directory(cfg["audit_dir"])
    root=Path(policy["output_root"])
    for name in ("policy","registry","key_path","audit_dir"):
        check(not Path(cfg[name]).is_relative_to(root),"protected signer state outside output root required")
    check(not Path(config_path).is_relative_to(root),"protected signer config outside outputs required")
    identity={k:policy[k] for k in ("resource_id","endpoint_id","principals","service_sids","reviewer_sids")}
    pipe=win32pipe.CreateNamedPipe(_pipe(cfg["pipe"]),3|0x00080000,0x8,1,65536,65536,0,
                                   _security(me["sid"],[policy["reviewer_sids"][role]]))
    try:
        print(json.dumps({"status":"AUTONOMOUS_SIGNER_LISTENING","role":role,"principal":policy["principals"][role],
                          "kind":KINDS[role],"service_identity":me,**public_record(key)}),flush=True)
        while True:
            try: win32pipe.ConnectNamedPipe(pipe,None)
            except pywintypes.error as exc:
                if exc.winerror!=535: raise
            request=None
            try:
                request=receive(pipe)
                check(isinstance(request,dict) and set(request)=={"scope","review"},"exact review envelope required")
                current=validate_policy(protected_json(cfg["policy"]))
                check(all(current[k]==v for k,v in identity.items()),"signer enrollment changed; restart and re-enroll")
                registry=protected_json(cfg["registry"])
                check(isinstance(registry,list) and all(isinstance(x,dict) and x.get("role")==role and
                      x.get("sid")==current["reviewer_sids"][role] for x in registry),"role-specific protected review registry required")
                with observe_connected_peer(pipe,registry,current["endpoint_id"]) as observe:
                    result=review_and_sign(policy=current,scope=request["scope"],review=request["review"],
                                           role=role,observe_reviewer=observe,private_key=key)
                    check(content_digest(protected_json(cfg["policy"]))==content_digest(current),
                          "task policy changed during review; re-evaluate")
            except PermissionError as exc:
                result={"decision":"DENY","error":str(exc)}
            except Exception as exc:
                result={"decision":"BLOCKED","error_type":type(exc).__name__}
            try:
                result.update(audit_event(audit,{"at_ns":time.time_ns(),"service_identity":me,"request":request,
                                                 "response":dict(result)}))
                send(pipe,result)
                win32file.FlushFileBuffers(pipe)
            except (OSError,pywintypes.error): pass
            finally:
                try: win32pipe.DisconnectNamedPipe(pipe)
                except pywintypes.error: pass
    finally: pipe.Close()

def mcp_proxy(config_path):
    from mcp.server.fastmcp import FastMCP
    cfg=protected_json(config_path)
    check(set(cfg)=={"pipe","expected_server"},"exact protected review proxy config required")
    mcp=FastMCP("Paper2Simu-Autonomous-Review")
    @mcp.tool()
    def a04_submit_independent_review(scope:dict,review:dict)->dict:
        """Submit this independently enrolled worker's actual ALLOW/DENY/HOLD.
        Scope exact, review includes scope_sha256, reason, evidence_sha256.
        Returns signed approval only for ALLOW within protected task policy.
        """
        return call_pipe(cfg["pipe"],cfg["expected_server"],{"scope":scope,"review":review})
    mcp.run(transport="stdio")

def main():
    p=argparse.ArgumentParser(description=__doc__)
    sub=p.add_subparsers(dest="command",required=True)
    for cmd in ("init-key","public-key","serve","mcp"):
        sub.add_parser(cmd).add_argument("path",type=Path)
    a=p.parse_args()
    if a.command=="init-key": print(json.dumps(initialize_key(a.path)))
    elif a.command=="public-key": print(json.dumps(public_record(_key_file(a.path))))
    elif a.command=="serve": serve(a.path)
    else: mcp_proxy(a.path)

if __name__=="__main__": main()

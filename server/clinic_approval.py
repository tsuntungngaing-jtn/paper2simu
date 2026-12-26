"""R4 machine trust is provisioned externally. No private key, signing or trust installation."""
from contextlib import contextmanager
from contextvars import ContextVar
from pathlib import Path
import hashlib,json,os,socket,time

_release=ContextVar("r4_release",default=None)

def require(ok,msg):
    if not ok:raise ValueError("HOLD_APPROVAL "+msg)

def sha(path):
    h=hashlib.sha256()
    with path.open("rb") as f:
        for block in iter(lambda:f.read(1048576),b""):h.update(block)
    return h.hexdigest()

def encode(obj):
    return json.dumps(obj,sort_keys=True,separators=(",",":"),allow_nan=False,ensure_ascii=False).encode()

def machine_values(*names):
    import winreg
    try:
        registry=winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE,r"SOFTWARE\Paper2Simu\ClinicC2",0,
                                winreg.KEY_READ|winreg.KEY_WOW64_64KEY)
    except FileNotFoundError as exc:
        raise ValueError("ClinicC2 HKLM64 missing") from exc
    values=[]
    with registry as k:
        for name in names:
            try:
                value,kind=winreg.QueryValueEx(k,name)
            except FileNotFoundError as exc:
                raise ValueError("ClinicC2 missing "+name) from exc
            require(kind==winreg.REG_SZ and isinstance(value,str) and value.strip(),"invalid "+name)
            values.append(value)
    return values

def trust():
    import win32security,win32api,win32con
    key,reviewer,executor=machine_values("PublicKeyHex","ReviewerSID","ExecutorSID")
    token=win32security.OpenProcessToken(win32api.GetCurrentProcess(),win32con.TOKEN_QUERY)
    actual=win32security.ConvertSidToStringSid(win32security.GetTokenInformation(token,win32security.TokenUser)[0])
    require(actual==executor and reviewer!=executor and reviewer.startswith("S-1-"),"identity")
    require(len(key)==64 and all(c in "0123456789abcdefABCDEF" for c in key),"invalid PublicKeyHex")
    return bytes.fromhex(key),reviewer,executor

def verify(request,approval,key):
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey
    from cryptography.exceptions import InvalidSignature
    require(set(approval)=={"request","expires_ns","signature"} and encode(approval["request"])==encode(request),"scope")
    expiry=approval["expires_ns"]
    require(type(expiry) is int and time.time_ns()<expiry,"expired")
    try:
        Ed25519PublicKey.from_public_bytes(key).verify(bytes.fromhex(approval["signature"]),
            encode(dict(request=request,expires_ns=expiry)))
    except (ValueError,TypeError,InvalidSignature) as exc:raise ValueError("HOLD_APPROVAL signature") from exc

def issue(folder,request,key):
    stem=hashlib.sha256(encode(request)).hexdigest()
    req=folder/("request-"+stem+".json")
    signed=folder/("approval-"+stem+".json")
    try:
        if not req.exists():
            with req.open("xb") as f:f.write(encode(request))
        require(req.read_bytes()==encode(request),"request changed")
        require(signed.is_file(),"pending "+req.name)
        raw=signed.read_bytes()
        verify(request,json.loads(raw),key)
        return hashlib.sha256(raw).hexdigest()
    except OSError as exc:
        raise ValueError("HOLD_APPROVAL_IO "+str(exc)) from exc

def evidence_chain(root,folder,plan,review):
    """Bind previous REVIEW rows to distinct evidence and a re-evaluated current issue."""
    prior=[]
    for src in sorted(folder.glob("r4-*.json")):
        if src.name=="r4-"+plan["key"]+".json":continue
        old=json.loads(src.read_bytes())
        if old.get("state")!="RECORDED":continue
        for i,r in enumerate(old["rows"]):
            if r["decision"]!="REVIEW":continue
            prior.append((sha(src),i))
    links=review.get("resolutions",[])
    require(len(links)==len(prior) and sorted((c["prior_sha256"],c["row"]) for c in links)==sorted(prior),"unresolved prior REVIEW")
    for c in links:
        p=(root/c["evidence"]).resolve(strict=True)
        require(p.is_relative_to(root) and sha(p)==c["sha256"] and
                all(c[k].strip() for k in ("locator","finding","rejected_alternative","recheck")) and
                c["current_field"] in {r["request"]["issue"]["field"] for r in plan["rows"]},"resolution evidence")
    return links

def authorize(task,folder,plan,stage,asset=None,operation=None,parent=None):
    from .uncertainty_plan import review_gate
    try:
        key,reviewer,executor=trust()
    except (ImportError,OSError,ValueError,TypeError) as exc:
        raise ValueError("HOLD_TRUST "+str(exc)) from exc
    root=task.parent
    doc=json.loads(task.read_bytes().decode("utf-8-sig"))
    review=folder/("review-"+plan["key"]+".json")
    raw=review.read_bytes()
    data=json.loads(raw)
    digest=review_gate(root,folder,doc,plan)
    require(digest==hashlib.sha256(raw).hexdigest() and data["reviewer"]==reviewer and data["executor"]==executor,"review identity")
    evidence_chain(root,folder,plan,data)
    if asset is not None:
        require(asset.resolve(strict=True).is_relative_to(root) and not asset.is_symlink(),"asset path")
    op=operation or (root/doc["plan"])
    require(op.resolve().parent==root and op.is_file(),"operation path")
    body=dict(protocol="P2S-C2",stage=stage,host=socket.gethostname().upper(),root=str(root),
        reviewer=reviewer,executor=executor,task_sha256=sha(task),plan_key=plan["key"],review_sha256=digest,
        operation_sha256=sha(op),operation=op.name,parent=parent,asset_sha256=sha(asset) if asset else None)
    require(stage in ("BUILD","SOLVE","REVISION","STOP_DRILL") and (stage=="BUILD")== (asset is None),"stage")
    return issue(folder,body,key)

@contextmanager
def permit(operation,proof,check):
    token=_release.set((operation.resolve(),proof,check))
    try:yield
    finally:_release.reset(token)

def gate(operation=None):
    from .uncertainty_plan import enabled
    scope=_release.get()
    if not enabled() and scope is None:return None
    require(scope is not None,"signed workflow required")
    path,proof,check=scope
    require(operation is None or operation.resolve()==path,"operation")
    require(check()==proof,"changed approval")
    return proof

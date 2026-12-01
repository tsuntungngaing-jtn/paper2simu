"""Read-only diagnostics in the actual worker/service identity.
Never changes an ACL, launches a model, reads credentials or grants authority.
Run under the intended identity, not an elevated administrator substitute.
"""
import argparse
import json
import os
import stat
import sys
from pathlib import Path

def attempt(name, callback):
    try:
        result=callback()
        return {"check":name,"ok":True,"observation":result}
    except Exception as exc:
        return {"check":name,"ok":False,"error_type":type(exc).__name__,
                "errno":getattr(exc,"errno",None),"winerror":getattr(exc,"winerror",None),
                "message":str(exc)}

def directory_check(p):
    st=p.lstat()
    if not stat.S_ISDIR(st.st_mode) or stat.S_ISLNK(st.st_mode) or getattr(st,"st_file_attributes",0)&0x400:
        raise PermissionError("directory is not a plain, non-reparse directory")
    return "PLAIN_DIRECTORY"

def probe(paths, expected_sid=None):
    if not isinstance(paths,list) or not paths or not all(isinstance(x,str) and Path(x).is_absolute() for x in paths):
        raise ValueError("nonempty list of absolute directory paths required")
    if expected_sid is not None and not isinstance(expected_sid,str):
        raise ValueError("expected SID must be a string")
    def identity():
        if os.name!="nt":
            raise RuntimeError("Windows actual SID observation unavailable")
        from server.a04_windows_peer import local_process_identity
        observed=local_process_identity(os.getpid())
        if expected_sid is not None and observed["sid"]!=expected_sid:
            raise PermissionError("actual SID differs from intended worker identity")
        return observed
    checks=[attempt("actual_windows_identity",identity)]
    seen=set()
    for value in paths:
        p=Path(value)
        for q in (p,*p.parents):
            if q in seen:continue
            seen.add(q)
            checks.append(attempt(str(q)+":lstat",lambda q=q:directory_check(q)))
            checks.append(attempt(str(q)+":resolve",lambda q=q:str(q.resolve(strict=True))))
        # Exercise the identical existing protected directory check.
        from server.a04_signed_build import _canonical_directory
        checks.append(attempt(str(p)+":canonical_preflight",lambda p=p:str(_canonical_directory(p))))
    return {"schema":"worker-preflight/1","platform":os.name,"python":sys.executable,
            "pid":os.getpid(),"expected_sid":expected_sid,"checks":checks,
            "status":"DIAGNOSTIC_OK" if all(x["ok"] for x in checks) else "DIAGNOSTIC_BLOCKED",
            "model_access":"NOT_RUN","private_proxy":"NOT_RUN","native_execution_authorized":False}

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("input",type=Path);p.add_argument("output",type=Path)
    a=p.parse_args()
    # Exclusive output preserves the prior diagnostic receipt.
    report=probe(**json.loads(a.input.read_text(encoding="utf-8")))
    with a.output.open("x",encoding="utf-8") as out:
        json.dump(report,out,ensure_ascii=False,indent=2)
    print(report["status"])
    return 0 if report["status"]=="DIAGNOSTIC_OK" else 1

if __name__=="__main__":sys.exit(main())

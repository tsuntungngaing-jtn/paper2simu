"""Trusted Windows local named-pipe observer; no identity from request JSON."""
import os
import time
from contextlib import contextmanager

def _api():
    if os.name!="nt":
        raise RuntimeError("Windows local peer observation required")
    import ctypes
    from ctypes import wintypes as w
    k=ctypes.WinDLL("kernel32",use_last_error=True)
    k.GetNamedPipeClientProcessId.argtypes=[w.HANDLE,ctypes.POINTER(w.ULONG)]
    k.GetNamedPipeClientProcessId.restype=w.BOOL
    k.GetProcessTimes.argtypes=[w.HANDLE,*([ctypes.POINTER(w.FILETIME)]*4)]
    k.GetProcessTimes.restype=w.BOOL
    k.WaitForSingleObject.argtypes=[w.HANDLE,w.DWORD]
    k.WaitForSingleObject.restype=w.DWORD
    k.GetProcessId.argtypes=[w.HANDLE]
    k.GetProcessId.restype=w.DWORD
    return ctypes,w,k

def _pid(pipe):
    c,w,k=_api()
    pid=w.ULONG()
    if not k.GetNamedPipeClientProcessId(int(pipe),c.byref(pid)) or not pid.value:
        raise c.WinError(c.get_last_error())
    return pid.value

def _birth(process):
    c,w,k=_api()
    times=[w.FILETIME() for _ in range(4)]
    if not k.GetProcessTimes(int(process),*(c.byref(t) for t in times)):
        raise c.WinError(c.get_last_error())
    ft=(times[0].dwHighDateTime<<32)|times[0].dwLowDateTime
    return (ft-116444736000000000)*100

def _sid(token):
    import win32security
    return win32security.ConvertSidToStringSid(win32security.GetTokenInformation(token,win32security.TokenUser)[0])

@contextmanager
def observe_connected_peer(pipe,registry,endpoint_id):
    """Hold one process handle through dispatch; recheck actual pipe and token.

    Caller has read one message on a server-side local-only pipe. Registry
    comes from the administrator-protected worker enrollment, never the peer.
    Compare impersonation token SID with process primary token SID as well.
    """
    c,w,k=_api()
    import win32api, win32con, win32security, win32pipe
    pid=_pid(pipe)
    # PROCESS_QUERY_LIMITED_INFORMATION | SYNCHRONIZE, no debug privilege.
    process=win32api.OpenProcess(0x1000|0x100000,False,pid)
    try:
        born=_birth(process)
        if k.GetProcessId(int(process))!=pid or k.WaitForSingleObject(int(process),0)!=258:
            raise PermissionError("original peer process not live")
        token=win32security.OpenProcessToken(process,win32con.TOKEN_QUERY)
        try:
            sid=_sid(token)
        finally:
            token.Close()
        win32pipe.ImpersonateNamedPipeClient(pipe)
        try:
            thread_token=win32security.OpenThreadToken(win32api.GetCurrentThread(),win32con.TOKEN_QUERY,True)
            try:
                if _sid(thread_token)!=sid:
                    raise PermissionError("pipe token differs from process primary SID")
            finally:
                thread_token.Close()
        finally:
            win32security.RevertToSelf()
        matches=[r for r in registry if r.get("pid")==pid and r.get("birth_ns")==born and r.get("sid")==sid and r.get("endpoint_id")==endpoint_id]
        if len(matches)!=1:
            raise PermissionError("exact protected worker registration required")
        row=matches[0]
        if type(row.get("expires_ns")) is not int or time.time_ns()>=row["expires_ns"]:
            raise PermissionError("worker registration expired")
        peer={k:row[k] for k in ("role","worker_id","session_id","endpoint_id")}
        peer.update(sid=sid,pid=pid,birth_ns=born)
        def reobserve():
            if (_pid(pipe)!=pid or k.GetProcessId(int(process))!=pid or _birth(process)!=born
                    or k.WaitForSingleObject(int(process),0)!=258 or time.time_ns()>=row["expires_ns"]):
                raise PermissionError("original live peer unavailable")
            fresh=win32security.OpenProcessToken(process,win32con.TOKEN_QUERY)
            try:
                if _sid(fresh)!=sid: raise PermissionError("peer SID changed")
            finally:
                fresh.Close()
            return dict(peer)
        yield reobserve
    finally:
        process.Close()


def local_process_identity(pid):
    """Observation of a live local process; caller has OS query permission."""
    c,w,k=_api()
    import win32api,win32security,win32con
    process=win32api.OpenProcess(0x1000|0x100000,False,pid)
    try:
        if k.GetProcessId(int(process))!=pid or k.WaitForSingleObject(int(process),0)!=258:
            raise PermissionError("process not live")
        token=win32security.OpenProcessToken(process,win32con.TOKEN_QUERY)
        try: return {"pid":pid,"birth_ns":_birth(process),"sid":_sid(token)}
        finally: token.Close()
    finally: process.Close()

def observe_pipe_server(pipe):
    c,w,k=_api()
    k.GetNamedPipeServerProcessId.argtypes=[w.HANDLE,c.POINTER(w.ULONG)]
    k.GetNamedPipeServerProcessId.restype=w.BOOL
    pid=w.ULONG()
    if not k.GetNamedPipeServerProcessId(int(pipe),c.byref(pid)):
        raise c.WinError(c.get_last_error())
    return local_process_identity(pid.value)


def verify_pipe_server(pipe,expected):
    if observe_pipe_server(pipe)!=expected:
        raise PermissionError("unexpected pipe server identity")

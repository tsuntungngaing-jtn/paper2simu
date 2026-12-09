"""Read-only local reservation inspection. Never removes a reservation."""
import hashlib
import json
import os
import socket
import time
from pathlib import Path


def current_process_identity():
    """Capture birth identity of the current process, not a recycled foreign PID."""
    try:
        if os.name=="nt":
            import ctypes
            from ctypes import wintypes
            k=ctypes.WinDLL("kernel32",use_last_error=True)
            get=k.GetCurrentProcess
            get.restype=wintypes.HANDLE
            query=k.GetProcessTimes
            query.argtypes=[wintypes.HANDLE]+[ctypes.POINTER(wintypes.FILETIME)]*4
            query.restype=wintypes.BOOL
            values=[wintypes.FILETIME() for _ in range(4)]
            if query(get(),*(ctypes.byref(v) for v in values)):
                creation=(values[0].dwHighDateTime<<32)|values[0].dwLowDateTime
                if creation>0:
                    return {"source":"windows_current_process","creation_filetime":creation}
        elif Path("/proc/self/stat").is_file():
            # Linux stat field 22, after the parenthesized comm (may contain spaces).
            ticks=Path("/proc/self/stat").read_text().rsplit(")",1)[1].split()[19]
            boot=Path("/proc/sys/kernel/random/boot_id").read_text().strip()
            if ticks.isdigit() and boot:
                return {"source":"linux_proc_self","start_ticks":int(ticks),"boot_id":boot}
    except (OSError,ValueError,IndexError,AttributeError,TypeError):
        pass
    return None


def local_launcher_identity():
    """Capture a local OS birth identity for a new ordinary reservation.

    The Coordinator is a trusted cooperating local domain, not a sandbox.
    No identity is manufactured if host/process evidence is unavailable.
    Linux recovery is limited to the same boot and PID namespace.
    """
    birth = current_process_identity()
    if birth is None:
        return None
    try:
        if os.name == "nt" and birth.get("source") == "windows_current_process":
            import winreg
            with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE,
                                r"SOFTWARE\Microsoft\Cryptography", 0,
                                winreg.KEY_READ | winreg.KEY_WOW64_64KEY) as key:
                machine, kind = winreg.QueryValueEx(key, "MachineGuid")
            if kind != winreg.REG_SZ or not isinstance(machine, str) or not machine.strip():
                return None
            scope = {"os": "windows", "machine_sha256": hashlib.sha256(
                machine.casefold().encode("utf-8")).hexdigest()}
        elif birth.get("source") == "linux_proc_self":
            scope = {"os": "linux", "boot_id": birth["boot_id"],
                     "pid_namespace": os.readlink("/proc/self/ns/pid")}
        else:
            return None
        scope["host"] = socket.gethostname().casefold()
        return {"schema": "local-launcher/1", "scope": scope,
                "pid": os.getpid(), "birth": birth}
    except (OSError, ValueError, AttributeError, ImportError):
        return None


def observe_original_launcher_exit(original):
    """Read-only OS evidence; return None for live, foreign or uncertain.

    This establishes exit of the bound launcher only. It does not establish
    termination of a launched native process or authorize a recovery by itself.
    """
    local = local_launcher_identity()
    if (local is None or not isinstance(original, dict)
            or set(original) != {"schema", "scope", "pid", "birth"}
            or original["schema"] != "local-launcher/1"
            or original["scope"] != local["scope"]
            or type(original["pid"]) is not int or not 0 < original["pid"] < 2**31
            or not isinstance(original["birth"], dict)):
        return None
    pid, birth = original["pid"], original["birth"]
    reason = None
    try:
        if os.name == "nt":
            if (set(birth) != {"source", "creation_filetime"}
                    or birth["source"] != "windows_current_process"
                    or type(birth["creation_filetime"]) is not int
                    or birth["creation_filetime"] <= 0):
                return None
            import ctypes
            from ctypes import wintypes
            k = ctypes.WinDLL("kernel32", use_last_error=True)
            open_process = k.OpenProcess
            open_process.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
            open_process.restype = wintypes.HANDLE
            query = k.GetProcessTimes
            query.argtypes = [wintypes.HANDLE] + [ctypes.POINTER(wintypes.FILETIME)] * 4
            query.restype = wintypes.BOOL
            wait = k.WaitForSingleObject
            wait.argtypes = [wintypes.HANDLE, wintypes.DWORD]
            wait.restype = wintypes.DWORD
            close = k.CloseHandle
            close.argtypes = [wintypes.HANDLE]
            close.restype = wintypes.BOOL
            # QUERY_LIMITED_INFORMATION | SYNCHRONIZE, no write/terminate rights.
            handle = open_process(0x1000 | 0x00100000, False, pid)
            if not handle:
                # ERROR_INVALID_PARAMETER for a nonexistent positive PID.
                # Access denied and all other errors remain unknown.
                if ctypes.get_last_error() == 87:
                    reason = "WINDOWS_PID_ABSENT"
            else:
                try:
                    values = [wintypes.FILETIME() for _ in range(4)]
                    if not query(handle, *(ctypes.byref(v) for v in values)):
                        return None
                    creation = (values[0].dwHighDateTime << 32) | values[0].dwLowDateTime
                    if creation <= 0:
                        return None
                    if creation != birth["creation_filetime"]:
                        reason = "WINDOWS_PID_REUSED"
                    elif wait(handle, 0) == 0:  # WAIT_OBJECT_0
                        reason = "WINDOWS_ORIGINAL_PROCESS_EXITED"
                finally:
                    close(handle)
        else:
            if (set(birth) != {"source", "start_ticks", "boot_id"}
                    or birth["source"] != "linux_proc_self"
                    or birth["boot_id"] != local["birth"]["boot_id"]
                    or type(birth["start_ticks"]) is not int or birth["start_ticks"] < 0):
                return None
            try:
                fields = Path(f"/proc/{pid}/stat").read_text().rsplit(")", 1)[1].split()
            except FileNotFoundError:
                # A hidden /proc entry alone is not proof of exit.
                try:
                    os.kill(pid, 0)
                except ProcessLookupError:
                    reason = "LINUX_PID_ABSENT"
            else:
                if int(fields[19]) != birth["start_ticks"]:
                    reason = "LINUX_PID_REUSED"
                elif fields[0] in {"Z", "X"}:
                    reason = "LINUX_ORIGINAL_PROCESS_EXITED"
    except (OSError, ValueError, IndexError, AttributeError, TypeError):
        return None
    if reason is None:
        return None
    return {"source": "local_os_process_observation", "reason": reason,
            "original_launcher": original, "observing_launcher": local,
            "observed_ns": time.time_ns()}


def inspect_reservation(journal, *, expected_metadata_sha256=None):
    """Compare actual bytes against retained reservation; no liveness inference.

    Metadata may be absent, incomplete or caller-controlled. Even matching
    bytes are not proof of a terminated worker or authorized lock release.
    """
    from server.readonly_dispatch import _file_identity
    from server.review_authority import content_digest
    path=Path(journal).resolve(strict=True)
    lock=path.with_name(path.name+".writer-reservation")
    out={"status":"NO_RESERVATION","owner_state":"UNKNOWN","release_authorized":False,
         "native_execution_authorized":False,"journal_outcome":"UNKNOWN",
         "bytes_match":None,"transition_valid":"UNKNOWN","metadata_anchor_match":None}
    if not lock.exists() and not lock.is_symlink():
        return out
    out["status"]="UNRESOLVED"
    try:
        if lock.is_symlink() or not lock.is_dir():
            raise ValueError("invalid reservation path")
        meta=lock/"reservation.json"
        if meta.is_symlink():
            raise ValueError("invalid metadata path")
        meta_raw=meta.read_bytes()
        out["metadata_bytes_sha256"]=hashlib.sha256(meta_raw).hexdigest()
        if expected_metadata_sha256 is not None:
            out["metadata_anchor_match"]=out["metadata_bytes_sha256"]==expected_metadata_sha256
            if not out["metadata_anchor_match"]:
                raise ValueError("reservation metadata anchor mismatch")
        m=json.loads(meta_raw)
        out["reservation"]=m
        if not isinstance(m,dict) or not m.get("reservation_id") or m.get("phase")!="PRE_APPEND":
            raise ValueError("incomplete reservation metadata")
        identity=_file_identity(path.stat())
        if list(identity)!=m.get("file_identity"):
            raise ValueError("file identity differs")
        with path.open("rb") as stream:
            if _file_identity(os.fstat(stream.fileno()))!=identity:
                raise ValueError("file identity differs")
            raw=stream.read()
            if _file_identity(path.stat())!=identity:
                raise ValueError("file identity differs")
        n=m.get("original_length")
        if type(n) is not int or n<0 or len(raw)<n or hashlib.sha256(raw[:n]).hexdigest()!=m.get("original_sha256"):
            raise ValueError("original prefix differs")
        tail=raw[n:]
        if not tail:
            out["journal_outcome"]="ORIGINAL_BYTES_MATCH"
        elif not tail.endswith(b"\n"):
            out["journal_outcome"]="PARTIAL_TAIL"
        else:
            rows=tail.splitlines()
            semantic=len(rows)==1 and content_digest(json.loads(rows[0]))==m.get("event_sha256")
            if semantic:
                expected=m.get("expected_tail_sha256")
                length=m.get("expected_tail_length")
                if expected is None and length is None:
                    out["journal_outcome"]="SEMANTIC_ONLY"
                elif (isinstance(expected,str) and len(expected)==64 and type(length) is int and
                      len(tail)==length and hashlib.sha256(tail).hexdigest()==expected):
                    out["journal_outcome"]="INTENDED_EVENT_BYTES_MATCH"
                    out["bytes_match"]=True
                else:
                    out["journal_outcome"]="SEMANTIC_MATCH_BYTES_DIFFER"
                    out["bytes_match"]=False
            else:
                out["journal_outcome"]="UNEXPECTED_TAIL"
                out["bytes_match"]=False
        out["journal_sha256"]=hashlib.sha256(raw).hexdigest()
        out["metadata_sha256"]=content_digest(m)
    except (OSError,ValueError,TypeError,AttributeError) as exc:
        out["diagnostic"]=str(exc)
    return out


def reconcile_owner(journal,*,expected_metadata_sha256,root,index,authority,
                    observation_id,review_id):
    """Only a candidate, never release. Trusted verifier must authenticate the
    original metadata anchor, exact process exit and independent legal replay.
    """
    from server.receipt_evidence import load_receipt
    from server.review_authority import require_verified, content_digest
    out=inspect_reservation(journal,expected_metadata_sha256=expected_metadata_sha256)
    out["candidate"]="BLOCKED"
    if (out.get("metadata_anchor_match") is not True or
        out["journal_outcome"] not in {"ORIGINAL_BYTES_MATCH","INTENDED_EVENT_BYTES_MATCH"}):
        return out
    m=out["reservation"]
    if not isinstance(m.get("process_creation_identity"),dict) or not m["process_creation_identity"]:
        return out
    if not isinstance(expected_metadata_sha256,str) or observation_id==review_id:
        return out
    if authority is None or authority.index_sha256!=content_digest(index):
        raise ValueError("approved evidence index required")
    binding={k:m.get(k) for k in ("reservation_id","file_identity","pid","process_creation_identity")}
    binding.update(metadata_bytes_sha256=expected_metadata_sha256,
                   journal_sha256=out["journal_sha256"],journal_outcome=out["journal_outcome"])
    require_verified(authority,"reservation_anchor",binding)
    observation=load_receipt(root,index,observation_id)
    review=load_receipt(root,index,review_id)
    if (observation.get("binding")!=binding or observation.get("state")!="ORIGINAL_PROCESS_EXITED" or
        review.get("binding")!=binding or review.get("observation_id")!=observation_id or
        review.get("decision")!="APPROVE_RECONCILIATION_CANDIDATE" or review.get("transition_valid") is not True):
        return out
    observer,reviewer=observation.get("observer_worker"),review.get("reviewer_worker")
    if not all(isinstance(v,str) and v.strip() for v in (observer,reviewer)) or observer==reviewer:
        return out
    require_verified(authority,"reservation_owner_observation",observation)
    require_verified(authority,"reservation_independent_review",review)
    again=inspect_reservation(journal,expected_metadata_sha256=expected_metadata_sha256)
    if again.get("journal_sha256")!=out["journal_sha256"] or again.get("metadata_anchor_match") is not True:
        return out
    out["candidate"]="RELEASE_CANDIDATE_ONLY"
    out["owner_state"]="EXIT_ATTESTED_BY_CALLER"
    out["transition_valid"]="ATTESTED_BY_CALLER"
    return out

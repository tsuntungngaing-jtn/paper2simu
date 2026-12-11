"""Common host primitives for the existing native policy; no registration or solver imports."""
import hashlib
import json
import os
from pathlib import Path
from .native_first import digest
from .review_authority import require_permission as require


def sha_file(path):
    h = hashlib.sha256()
    with Path(path).open("rb") as f:
        for block in iter(lambda: f.read(1024 * 1024), b""):
            h.update(block)
    return h.hexdigest()


def source_digest():
    h = hashlib.sha256()
    for p in sorted(Path(__file__).resolve().parent.glob("*.py")):
        h.update(p.name.encode() + b"\0" + p.read_bytes() + b"\0")
    # The actual loaded candidate planner is part of the native scope.
    # Fingerprint the imported module bytes, not a neighboring checkout.
    from uncertainty import sensitivity, parameter_belief
    for module in (sensitivity,parameter_belief):
        h.update(module.__name__.encode()+b"\0"+Path(module.__file__).read_bytes()+b"\0")
    return h.hexdigest()


def canonical(path, exists=True):
    from .a04_signed_build import _canonical_directory
    p = Path(path)
    require(p.is_absolute() and p.resolve(strict=exists) == p, "canonical absolute path required")
    _canonical_directory(p if p.is_dir() else p.parent)
    if p.exists() and not p.is_dir():
        require(p.is_file() and p.stat().st_nlink == 1
                and not getattr(p.lstat(), "st_file_attributes", 0) & 0x400,
                "regular single-link protected file required")
    return p


class ElevationRequired(PermissionError):
    """The current process cannot perform protected local registration."""


def windows_admin():
    require(os.name == "nt", "actual Windows administrator process required")
    import win32api, win32con, win32security
    from .a04_windows_peer import local_process_identity
    token = win32security.OpenProcessToken(win32api.GetCurrentProcess(), win32con.TOKEN_QUERY)
    try:
        sid = win32security.CreateWellKnownSid(win32security.WinBuiltinAdministratorsSid, None)
        if not (win32security.CheckTokenMembership(None, sid)
                and win32security.GetTokenInformation(token, win32security.TokenElevation)):
            raise ElevationRequired("run the approved local entry from an elevated administrator process")
    finally:
        token.Close()
    return local_process_identity(os.getpid())


def windows_identity():
    """Observe the actual current process, without granting native authority."""
    require(os.name == "nt", "actual Windows process required")
    import win32api, win32con, win32security
    from .a04_windows_peer import local_process_identity
    token = win32security.OpenProcessToken(win32api.GetCurrentProcess(), win32con.TOKEN_QUERY)
    try:
        elevated = bool(win32security.GetTokenInformation(token, win32security.TokenElevation))
        admin_sid = win32security.CreateWellKnownSid(win32security.WinBuiltinAdministratorsSid, None)
        administrator = bool(elevated and win32security.CheckTokenMembership(None, admin_sid))
    finally:
        token.Close()
    return dict(local_process_identity(os.getpid()), elevated=elevated, administrator=administrator)


def protected(path, sid, *, secret=False):
    """Reject untrusted write ACEs; secret files also reject untrusted data reads."""
    import win32security
    p = canonical(path)
    sd = win32security.GetNamedSecurityInfo(str(p), win32security.SE_FILE_OBJECT,
        win32security.OWNER_SECURITY_INFORMATION | win32security.DACL_SECURITY_INFORMATION)
    allowed = {sid, "S-1-5-18", "S-1-5-32-544"}
    require(win32security.ConvertSidToStringSid(sd.GetSecurityDescriptorOwner()) in allowed,
            "untrusted protected-state owner: " + str(p))
    dacl = sd.GetSecurityDescriptorDacl()
    require(dacl is not None, "null DACL denied")
    # FILE_WRITE_DATA/APPEND/EA/ATTRIBUTES/DELETE_CHILD, DELETE, WRITE_DAC,
    # WRITE_OWNER, GENERIC_WRITE/ALL. Ordinary read/synchronize is not write.
    write_mask = 0x00000156 | 0x000D0000 | 0x50000000
    if secret:
        write_mask |= 0x80000001  # GENERIC_READ or FILE_READ_DATA
    for i in range(dacl.GetAceCount()):
        ace = dacl.GetAce(i)
        kind, _flags = ace[0]
        require(kind in (0, 1) and len(ace) == 3, "unsupported protected-state ACL")
        if kind == 0 and ace[1] & write_mask:
            require(win32security.ConvertSidToStringSid(ace[2]) in allowed,
                    ("untrusted access to secret file: " if secret else "untrusted write permission on ") + str(p))
    return p


def read_ref(ref, sid, *, protect):
    require(isinstance(ref, dict) and set(ref) == {"path", "sha256"} and digest(ref["sha256"]),
            "actual retained evidence reference required")
    path = protect(ref["path"], sid)
    raw = path.read_bytes()
    require(hashlib.sha256(raw).hexdigest() == ref["sha256"], "retained evidence hash mismatch")
    return json.loads(raw)



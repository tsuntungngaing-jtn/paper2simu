"""Durable, machine-local strict manifest directory locator (not authority).

The original administrator registers the actual protected publication directory
once. Ordinary discovery reads a fixed machine registry value; neither reader
nor registration grants native execution, creates a task, or initializes a clock.
"""
import json
import os
import re
import socket
from contextlib import contextmanager
from pathlib import Path

from .pc10_host_primitives import protected, windows_admin
from .review_authority import require_permission as require

KEY = r"SOFTWARE\Paper2Simu\StrictHost"
VALUE = "ManifestLocator"
SCHEMA = "ua-site-locator/1"


def _registry():
    if os.name != "nt":
        return None
    import winreg
    return winreg, winreg.HKEY_LOCAL_MACHINE


def _validate(value):
    require(isinstance(value,dict) and set(value)=={"schema","host_id","administrator_sid","manifest_root"}
            and value["schema"]==SCHEMA and value["host_id"]==socket.gethostname().casefold()
            and isinstance(value["administrator_sid"],str)
            and re.fullmatch(r"S-1-[0-9]+(?:-[0-9]+)+",value["administrator_sid"])
            and isinstance(value["manifest_root"],str) and Path(value["manifest_root"]).is_absolute(),
            "invalid original machine site locator")
    return value


def _read_value(reg,key):
    try:
        raw,kind=reg.QueryValueEx(key,VALUE)
    except FileNotFoundError:
        return None
    require(kind==reg.REG_SZ and isinstance(raw,str),"invalid original machine site locator type")
    return _validate(json.loads(raw))


def read_site_locator():
    backend=_registry()
    if backend is None:
        return None
    reg,hive=backend
    try:
        key=reg.OpenKey(hive,KEY,0,reg.KEY_READ|reg.KEY_WOW64_64KEY)
    except FileNotFoundError:
        return None
    with key as opened:
        return _read_value(reg,opened)


@contextmanager
def _write_lock():
    # Serialize cooperating installers. Failure to acquire is not permission
    # to overwrite a possibly different original registration.
    import win32event
    mutex=win32event.CreateMutex(None,False,r"Global\Paper2SimuStrictSiteLocator")
    acquired=False
    try:
        result=win32event.WaitForSingleObject(mutex,10000)
        acquired=result in (0,0x80)  # WAIT_OBJECT_0 / WAIT_ABANDONED
        require(acquired,"original site locator registration is busy")
        yield
    finally:
        if acquired:
            win32event.ReleaseMutex(mutex)
        mutex.Close()


def register_site_locator(manifest_root, *, protect=protected):
    """One-time real elevated site setup; existing entries are never replaced."""
    admin=windows_admin()["sid"]
    root=protect(manifest_root,admin)
    protect(root.parent,admin)
    require(root.is_dir(),"actual protected manifest publication directory required")
    value=_validate(dict(schema=SCHEMA,host_id=socket.gethostname().casefold(),
                         administrator_sid=admin,manifest_root=str(root)))
    backend=_registry()
    require(backend is not None,"actual Windows site registry required")
    reg,hive=backend
    with _write_lock():
        with reg.CreateKeyEx(hive,KEY,0,reg.KEY_READ|reg.KEY_SET_VALUE|reg.KEY_WOW64_64KEY) as key:
            original=_read_value(reg,key)
            require(original is None or original==value,"conflicting original machine site locator; reconcile")
            if original is None:
                reg.SetValueEx(key,VALUE,0,reg.REG_SZ,json.dumps(value,sort_keys=True,separators=(",",":")))
                reg.FlushKey(key)
            require(_read_value(reg,key)==value,"original machine site locator readback differs")
    return dict(status="SITE_LOCATOR_REGISTERED",locator=value,native_execution="NOT_RUN",
                native_execution_authorized=False)

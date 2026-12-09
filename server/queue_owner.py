"""Local process observations for an ordinary queue's pre-launch claim only."""
import os
from pathlib import Path


def _host():
    if os.name == "nt":
        import winreg
        with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\Microsoft\Cryptography",
                            access=winreg.KEY_READ | winreg.KEY_WOW64_64KEY) as key:
            return winreg.QueryValueEx(key, "MachineGuid")[0]
    machine = Path("/etc/machine-id").read_text().strip()
    # Different PID namespaces or procfs visibility cannot establish death.
    return (machine + ":" + os.readlink("/proc/self/ns/pid") + ":" + str(os.geteuid())
            if machine else None)


def _birth(pid):
    if os.name == "nt":
        from .isolated_batch import process_identity
        return process_identity(pid)
    try:
        fields = Path(f"/proc/{pid}/stat").read_text().rsplit(")", 1)[1].split()
    except FileNotFoundError:
        if Path("/proc/self/stat").exists():
            return None
        raise
    return Path("/proc/sys/kernel/random/boot_id").read_text().strip() + ":" + fields[19]


def local_owner():
    try:
        host, pid = _host(), os.getpid()
        birth = _birth(pid)
        if host and birth:
            return dict(host=host, pid=pid, birth=birth)
    except (OSError, ImportError, NotImplementedError, IndexError, ValueError):
        pass
    return None


def owner_exited(owner):
    if not isinstance(owner, dict) or type(owner.get("pid")) is not int or owner["pid"] <= 0:
        return False
    try:
        if not owner.get("birth") or not owner.get("host") or _host() != owner["host"]:
            return False
        if os.name == "nt" and type(owner["birth"]) not in (float, int):
            return False
        if os.name != "nt" and not isinstance(owner["birth"], str):
            return False
        return _birth(owner["pid"]) != owner["birth"]
    except (OSError, ImportError, NotImplementedError, IndexError, ValueError):
        return False

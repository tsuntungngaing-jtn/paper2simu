"""Shared path and byte verification for reviewed solver artifacts."""
import hashlib
import stat
from pathlib import Path

from .native_first import digest


def checked_file(path, suffix, expected):
    if not digest(expected):
        raise ValueError("reviewed SHA-256 required")
    path = Path(path)
    if not path.is_absolute() or not path.name.lower().endswith(suffix):
        raise ValueError("absolute file of the expected type required")
    info = path.lstat()
    if not stat.S_ISREG(info.st_mode) or getattr(info, "st_file_attributes", 0) & 0x400:
        raise ValueError("regular file without a reparse point required")
    if path.resolve(strict=True) != path:
        raise ValueError("unresolved or linked parent path")
    return path


def verify_stream(handle, expected):
    handle.seek(0)
    h = hashlib.sha256()
    for data in iter(lambda: handle.read(1024 * 1024), b""):
        h.update(data)
    handle.seek(0)
    if h.hexdigest() != expected:
        raise ValueError("reviewed artifact SHA-256 mismatch")

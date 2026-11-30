"""RM11-derived Fluent archive readback and reviewed Journal binding.

No launch, process ownership, deadline or permission is granted here.
The canonical A04 supervisor must independently admit any write.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import math
import re
import stat
from pathlib import Path

from .native_first import digest

JOURNAL_MODES = frozenset({"2d", "2ddp", "3d", "3ddp"})
FIELD = re.compile(r"/results/[1-9]\d*/phase-[1-9]\d*/(?:faces|cells)/SV_[A-Z0-9_]+/[1-9]\d*")
HDF_SIGNATURE = b"\x89HDF\r\n\x1a\n"


def _checked_file(path, suffix, expected):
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


def _bound_read(handle, expected):
    handle.seek(0)
    h = hashlib.sha256()
    for data in iter(lambda: handle.read(1024 * 1024), b""):
        h.update(data)
    handle.seek(0)
    if h.hexdigest() != expected:
        raise ValueError("reviewed artifact SHA-256 mismatch")


def journal_binding(*, executable, executable_sha256, solver_build, journal, journal_sha256, run_dir, mode, cores):
    """Bind the native 22.1-style argv observed in RM11 histories; no launch."""
    if mode not in JOURNAL_MODES or type(cores) is not int or not 1 <= cores <= 64:
        raise ValueError("explicit Fluent dimension/precision and 1-64 cores required")
    if not isinstance(solver_build, str) or not solver_build.strip():
        raise ValueError("reported solver build required")
    executable = _checked_file(executable, "fluent.exe", executable_sha256)
    if executable.name.lower() != "fluent.exe":
        raise ValueError("Fluent native executable required")
    journal = _checked_file(journal, ".jou", journal_sha256)
    run_dir = Path(run_dir)
    if not run_dir.is_absolute() or run_dir != run_dir.resolve(strict=True) or journal.parent != run_dir:
        raise ValueError("reviewed Journal must be in the exact staged directory")
    with executable.open("rb") as f:
        _bound_read(f, executable_sha256)
    with journal.open("rb") as f:
        _bound_read(f, journal_sha256)
    return {
        "provider": "fluent_journal_batch", "status": "CANDIDATE",
        "cwd": str(run_dir),
        "argv": [str(executable), mode, "-g", f"-t{cores}", "-i", str(journal)],
        "solver_build_reported": solver_build, "executable_sha256": executable_sha256,
        "journal_sha256": journal_sha256, "execution_performed": False,
        "native_execution_authorized": False, "hard_deadline": "NOT_RUN",
    }


def _dataset(data, path, h5py):
    current = data
    for component in path.strip("/").split("/"):
        if not isinstance(current, h5py.Group) or not isinstance(current.get(component, getlink=True), h5py.HardLink):
            raise ValueError("missing dataset or non-local HDF5 link")
        current = current[component]
    if (not isinstance(current, h5py.Dataset) or current.is_virtual or current.external
            or current.ndim != 1 or current.dtype.kind not in "fiu"):
        raise ValueError("local one-dimensional numeric dataset required")
    plist = current.id.get_create_plist()
    if any(plist.get_filter(i)[0] not in {1, 2, 3, 4, 5, 6} for i in range(plist.get_nfilters())):
        raise ValueError("nonstandard HDF5 filter is not supported")
    return current


def read_saved_scalar(*, case, data, manifest, field, start, count, units, include_values=False):
    """Read a reviewed interval, not geometry selection or a scientific verdict."""
    if not isinstance(manifest, dict) or set(manifest) != {"case_sha256", "data_sha256", "solver_build"}:
        raise ValueError("exact reviewed pair hashes and declared build required")
    build = manifest["solver_build"]
    if not isinstance(build, str) or not build.strip():
        raise ValueError("declared historical build required")
    if not isinstance(field, str) or FIELD.fullmatch(field) is None:
        raise ValueError("explicit Fluent scalar dataset path required")
    if type(start) is not int or start < 0 or type(count) is not int or not 1 <= count <= 250_000:
        raise ValueError("bounded non-empty dataset interval required")
    if not isinstance(units, str) or not units.strip() or len(units) > 24:
        raise ValueError("explicit declared scalar units required")
    if type(include_values) is not bool:
        raise ValueError("include_values must be boolean")
    case = _checked_file(case, ".cas.h5", manifest["case_sha256"])
    data = _checked_file(data, ".dat.h5", manifest["data_sha256"])
    if case.samefile(data):
        raise ValueError("distinct case and data required")
    try:
        import h5py
    except ImportError as exc:
        raise RuntimeError("h5py is required for saved-solution readback") from exc
    with case.open("rb") as cas, data.open("rb") as dat:
        for handle, sha in ((cas, manifest["case_sha256"]), (dat, manifest["data_sha256"])):
            _bound_read(handle, sha)
            if handle.read(8) != HDF_SIGNATURE:
                raise ValueError("invalid HDF5 signature")
            handle.seek(0)
        with h5py.File(dat, "r") as saved:
            source = _dataset(saved, field, h5py)
            if start + count > source.shape[0]:
                raise ValueError("requested interval outside the saved dataset")
            values = source[start:start+count].tolist()
        if not all(math.isfinite(value) for value in values):
            raise ValueError("stored field interval contains non-finite values")
        _bound_read(cas, manifest["case_sha256"])
        _bound_read(dat, manifest["data_sha256"])
    result = {
        "provider": "fluent_saved_solution", "status": "READ_ONLY_OBSERVED",
        "case_sha256": manifest["case_sha256"], "data_sha256": manifest["data_sha256"],
        "solver_build_declared": build, "dataset": field, "slice": [start, start+count],
        "units_declared": units, "count": count, "min": min(values), "max": max(values),
        "arithmetic_mean": math.fsum(values)/count, "solver_iterations": 0,
        "solver_execution_performed": False, "mcp_used": False, "scientific_status": "NOT_RUN",
    }
    if include_values:
        result["stored_values"] = values
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("operation", choices=("saved-read", "journal-binding"))
    parser.add_argument("request", type=Path)
    args = parser.parse_args()
    request = json.loads(args.request.read_text(encoding="utf-8"))
    operation = read_saved_scalar if args.operation == "saved-read" else journal_binding
    print(json.dumps(operation(**request), allow_nan=False, indent=2))


if __name__ == "__main__":
    main()

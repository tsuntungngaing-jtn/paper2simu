"""COMSOL native evidence collection, not license or execution admission.

Only explicitly selected local evidence and a trusted installed FlexNet
utility are read. No checkout, launch, recovery, attach, stop or state write.
Output is private local evidence; review/redact before sharing.
"""
import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import time

ARTIFACT_SUFFIXES = {".log", ".status", ".recovery", ".mph", ".json", ".txt"}
SERVER = re.compile(r"[1-9][0-9]{0,4}@[A-Za-z0-9][A-Za-z0-9.-]*")


def file_evidence(path):
    p = Path(path)
    if not p.is_absolute() or not p.is_file() or p.is_symlink() or p.resolve() != p:
        raise ValueError("explicit canonical regular file required")
    before = p.stat()
    if getattr(before, "st_file_attributes", 0) & 0x400:
        raise ValueError("reparse point not accepted")
    h = hashlib.sha256()
    with p.open("rb") as f:
        for block in iter(lambda: f.read(1024 * 1024), b""):
            h.update(block)
    after = p.stat()
    keys = ("st_dev", "st_ino", "st_size", "st_mtime_ns")
    if any(getattr(before, k) != getattr(after, k) for k in keys):
        raise ValueError("file changed during observation; retry only if needed")
    return {"path": str(p), "sha256": h.hexdigest(), "size": after.st_size,
            "mtime_ns": after.st_mtime_ns, "observed_ns": time.time_ns()}


def native_artifact(path):
    if Path(path).suffix.lower() not in ARTIFACT_SUFFIXES:
        raise ValueError("select a documented COMSOL/job evidence file")
    return dict(file_evidence(path), kind=Path(path).suffix.lower(),
                association="UNVERIFIED", terminal="UNVERIFIED",
                native_interval="UNVERIFIED")


def license_sources(root):
    """Report only source hints inherited by the Java runner. Never open license files."""
    from scripts.check_comsol_java import java_environment
    env=java_environment(root)
    hints=[name for name in ("LMCOMSOL_LICENSE_FILE","LM_LICENSE_FILE") if env.get(name)]
    return dict(environment_names=hints,default_file_present=(Path(root)/"license"/"license.dat").is_file(),
                license_type="UNVERIFIED",resource_admission="UNVERIFIED",query_performed=False)


def license_status(root, expected_sha, target, *, runner=subprocess.run):
    """Fixed documented lmstat query, only for an actual authorized FlexNet target."""
    root = Path(root)
    if not root.is_absolute() or root.resolve() != root or not root.is_dir():
        raise ValueError("explicit actual canonical COMSOL installation root required")
    exe = root / "license" / "win64" / "lmutil.exe"
    if os.name != "nt" and runner is subprocess.run:
        raise ValueError("Windows installed COMSOL FlexNet utility required")
    observed = file_evidence(exe)
    if observed["sha256"] != expected_sha:
        raise ValueError("trusted installed lmutil fingerprint mismatch")
    if SERVER.fullmatch(target):
        if int(target.split("@")[0]) > 65535:
            raise ValueError("invalid configured server port")
    else:
        target_path = Path(target)
        if (not target_path.is_absolute() or target_path.suffix.lower() != ".dat"
                or target_path.resolve() != target_path or not target_path.is_file()):
            raise ValueError("actual configured port@host or canonical license.dat required")
        target = str(target_path)
    args = [str(exe), "lmstat", "-a", "-c", target]
    try:
        result = runner(args, shell=False, capture_output=True, timeout=20, check=False)
    except (OSError, subprocess.TimeoutExpired) as exc:
        return {"status": "QUERY_FAILED", "error_type": type(exc).__name__,
                "utility": observed, "license_type": "UNVERIFIED",
                "resource_admission": "UNVERIFIED"}
    # Preserve raw response locally; do not parse a zero exit or an empty
    # usage list into an allocation, exclusive seat, or released remote job.
    no_server=bool(re.search(rb"(?i)no SERVER lines|(?:licensing error|FlexNet error)\s*:\s*-13\b",
                             result.stdout+b"\n"+result.stderr))
    return {"status": "QUERY_RETURNED" if result.returncode == 0 and not no_server else "QUERY_FAILED",
            "diagnostic":"NO_SERVER_IN_QUERIED_TARGET" if no_server else "UNVERIFIED",
            "utility": observed, "exit_code": result.returncode,
            "stdout_sha256": hashlib.sha256(result.stdout).hexdigest(),
            "stderr_sha256": hashlib.sha256(result.stderr).hexdigest(),
            "stdout": result.stdout.decode("utf-8", errors="replace"),
            "stderr": result.stderr.decode("utf-8", errors="replace"),
            "observed_ns": time.time_ns(), "license_type": "UNVERIFIED",
            "resource_admission": "UNVERIFIED", "remote_ownership": "UNVERIFIED"}


def isolated_job(folder):
    """Reuse existing durable job observer; never promote its status to admission."""
    folder = Path(folder)
    if not folder.is_absolute() or folder.resolve() != folder or not folder.is_dir():
        raise ValueError("explicit original canonical job directory required")
    from .isolated_batch import status
    artifacts = []
    for name in ("request.json", "state.json", "launch.json", "native.log", "result.mph"):
        path = folder / name
        if path.exists():
            artifacts.append(native_artifact(path))
    row = status(folder)
    # Do not expose full command lines or arbitrary contents of old manifests.
    keys = ("job_id", "operation_id", "status", "native_status", "supervisor_liveness",
            "native_stop_verified", "deadline_at_unix")
    return {"folder": str(folder), "artifacts": artifacts,
            "reported_status": {k: row[k] for k in keys if k in row},
            "original_disposition": "UNVERIFIED", "resource_release": "UNVERIFIED",
            "native_interval": "UNVERIFIED"}


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--artifact", action="append", type=Path, default=[])
    p.add_argument("--job-dir", action="append", type=Path, default=[])
    p.add_argument("--comsol-root", type=Path)
    p.add_argument("--lmutil-sha256")
    p.add_argument("--license-target")
    a = p.parse_args()
    if len(a.artifact) > 32 or len(a.job_dir) > 8:
        p.error("select only relevant bounded evidence")
    if any(x is not None for x in (a.comsol_root, a.lmutil_sha256, a.license_target)) and not all(
            x is not None for x in (a.comsol_root, a.lmutil_sha256, a.license_target)):
        p.error("all three actual FlexNet query inputs required")
    if not a.artifact and not a.job_dir and a.comsol_root is None:
        p.error("explicit evidence scope required")
    out = {"schema": "comsol-native-observation/1", "artifacts": [], "jobs": [],
           "license": {"status": "NOT_RUN"}, "native_execution_authorized": False,
           "execution_performed": False, "resource_admission": "UNVERIFIED"}
    for paths, target, observe in ((a.artifact, "artifacts", native_artifact),
                                  (a.job_dir, "jobs", isolated_job)):
        for path in paths:
            try:
                out[target].append(observe(path))
            except (ValueError, OSError, RuntimeError) as exc:
                out[target].append({"path": str(path), "status": "OBSERVATION_FAILED",
                                    "error": str(exc)})
    if a.comsol_root is not None:
        try:
            out["license"] = license_status(a.comsol_root, a.lmutil_sha256, a.license_target)
        except (ValueError, OSError, RuntimeError) as exc:
            out["license"] = {"status": "OBSERVATION_FAILED", "error": str(exc)}
    print(json.dumps(out, ensure_ascii=False, indent=2, allow_nan=False))


if __name__ == "__main__":
    main()

"""Offline task-package identity. Compare the loaded CLI with a task root without importing another tree."""

import argparse
import hashlib
import json
import re
import subprocess
import tempfile
from pathlib import Path

from . import __version__

ENTRY = "paper2simu/SKILL.md"
LOADED = Path(__file__).resolve().parents[1]


def digest(data):
    return hashlib.sha256(data).hexdigest()


def version(raw):
    match = re.search(rb'(?m)^  version: "([^"]+)"\r?$', raw)
    return match[1].decode() if match else None


def inspect_package(root):
    raw = (root / ENTRY).read_bytes()
    info = {
        "root": str(root),
        "version": version(raw),
        "checkout_sha256": digest(raw),
        "git_blob_sha256": None,
        "source_commit": None,
        "identity": "UNBOUND",
    }
    if (root / ".git").exists():

        def git(*args):
            return subprocess.check_output(
                ["git", "-C", str(root), *args], stderr=subprocess.PIPE, timeout=15
            )

        commit = git("rev-parse", "HEAD").decode().strip()
        blob = git("cat-file", "blob", commit + ":" + ENTRY)
        info.update(source_commit=commit, git_blob_sha256=digest(blob))
        info["git_changes"] = bool(
            git("--no-optional-locks", "status", "--porcelain", "--untracked-files=normal")
        )
        if raw == blob:
            info["identity"] = "EXACT"
        elif b"\r" not in blob and raw == blob.replace(b"\n", b"\r\n"):
            info["identity"] = "CHECKOUT_CRLF_ONLY"
        else:
            info["identity"] = "CONTENT_CHANGED"
    elif (root / "RELEASE_MANIFEST.json").is_file():
        manifest = json.loads((root / "RELEASE_MANIFEST.json").read_bytes())
        entries = [f for f in manifest["files"] if f["path"] == ENTRY]
        if len(entries) != 1:
            raise ValueError("expected one canonical release entry")
        info.update(
            source_commit=manifest.get("source_commit"),
            manifest_sha256=entries[0]["sha256"],
            source_binding=manifest.get("source_binding", "UNVERIFIED"),
        )
        info["identity"] = (
            "MANIFEST_MATCH" if entries[0]["sha256"] == digest(raw) else "CONTENT_CHANGED"
        )
    return info


def report(args):
    root = args.task_root.resolve()
    out = {
        "checked_entry": ENTRY,
        "loaded_root": str(LOADED),
        "loaded_version": __version__,
        "native_execution_authorized": False,
        "execution_performed": False,
        "blockers": [],
        "workspace": "NOT_CHECKED",
        "runtime": "NOT_RUN",
    }
    if args.global_root:
        try:
            raw = (args.global_root / ENTRY).read_bytes()
            out["global_package"] = {
                "root": str(args.global_root.resolve()),
                "version": version(raw),
                "checkout_sha256": digest(raw),
            }
        except (OSError, UnicodeError) as exc:
            out["global_package"] = {"unavailable": str(exc)}
    try:
        info = out["task_package"] = inspect_package(root)
    except (OSError, subprocess.SubprocessError, ValueError, KeyError, TypeError) as exc:
        out["blockers"].append("TASK_PACKAGE_UNREADABLE")
        out["error"] = str(exc)
        return out
    if root != LOADED or info["version"] != __version__:
        out["blockers"].append("USE_TASK_ROOT_WITH_PYTHON_MODULE")
    if info["identity"] == "CONTENT_CHANGED":
        if args.commit or "manifest_sha256" in info:
            out["blockers"].append("CANONICAL_CONTENT_CHANGED")
        else:
            out["warnings"] = ["LOCAL_CANONICAL_EDIT"]
    if args.commit and (
        info["source_commit"] != args.commit.lower()
        or info.get("source_binding", "EXACT_PUBLISHED_BYTES") != "EXACT_PUBLISHED_BYTES"
    ):
        out["blockers"].append("COMMIT_NOT_BOUND")
    actual = info["checkout_sha256"]
    if info["identity"] == "CHECKOUT_CRLF_ONLY":
        actual = info["git_blob_sha256"]
    if args.sha256 and actual != args.sha256.lower():
        out["blockers"].append("CANONICAL_SHA256_MISMATCH")
    if args.workdir:
        try:
            with tempfile.NamedTemporaryFile(dir=args.workdir, prefix=".t01-") as probe:
                probe.write(b"1")
                probe.flush()
            out["workspace"] = "WRITABLE"
        except OSError as exc:
            out.update(
                workspace="WRITE_FAILED",
                workspace_error=str(exc),
                next_action="Use an existing authorized writable task directory or ask its owner. Keep read-only work.",
            )
            out["blockers"].append("TASK_OUTPUT_UNAVAILABLE")
    return out


def main(argv):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--task-root", type=Path, required=True)
    parser.add_argument("--global-root", type=Path)
    parser.add_argument("--workdir", type=Path)
    parser.add_argument("--commit")
    parser.add_argument("--sha256")
    args = parser.parse_args(argv)
    result = report(args)
    print(json.dumps(result, indent=2))
    return int(bool(result["blockers"]))

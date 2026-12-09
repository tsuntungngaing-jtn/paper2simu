"""Shared replay bundle verification; no solver process or submission authority.

This checks private staged files and binds a vendor-specific command candidate.
It neither authenticates the host nor proves that a Journal's dependencies
are complete. The authoritative reviewed manifest and existing guard are required.
"""
from pathlib import Path, PurePosixPath
import re
from .native_artifact import checked_file, verify_stream
from .review_authority import content_digest
from .isolated_batch import command_for

ROLES = {
    "fluent": {"journal", "case", "data", "mesh", "profile", "udf", "dependency"},
    "comsol": {"mph", "dependency"},
}
SUFFIX = {"journal": ".jou", "case": ".cas.h5", "data": ".dat.h5", "mph": ".mph"}


def verify_bundle(*, solver, run_dir, files):
    if solver not in ROLES or not isinstance(files, list) or not 1 <= len(files) <= 256:
        raise ValueError("explicit bounded solver-specific dependency manifest required")
    root = Path(run_dir)
    if not root.is_absolute() or root != root.resolve(strict=True) or not root.is_dir():
        raise ValueError("exact private staging directory required")
    seen, normalized = set(), []
    for record in files:
        if not isinstance(record, dict) or set(record) != {"path", "role", "sha256"}:
            raise ValueError("exact file record required")
        name, role, sha = record["path"], record["role"], record["sha256"]
        if not isinstance(name, str) or role not in ROLES[solver] or "\\" in name or ":" in name:
            raise ValueError("invalid vendor-specific dependency")
        relative = PurePosixPath(name)
        if relative.is_absolute() or relative.as_posix() != name or any(p in {"..", "."} for p in relative.parts) or not relative.parts:
            raise ValueError("relative normalized dependency path required")
        if name.casefold() in seen:
            raise ValueError("duplicate or ambiguous dependency")
        seen.add(name.casefold())
        path = checked_file(root.joinpath(*relative.parts), SUFFIX.get(role, ""), sha)
        if not path.is_relative_to(root):
            raise ValueError("dependency escaped staging directory")
        with path.open("rb") as stream:
            verify_stream(stream, sha)
        normalized.append(dict(record))
    required = "journal" if solver == "fluent" else "mph"
    if sum(r["role"] == required for r in normalized) != 1:
        raise ValueError("exactly one solver-specific primary recipe required")
    if solver == "fluent":
        counts = {r:sum(f["role"] == r for f in normalized) for r in ("case","data")}
        if counts["data"] and counts["case"] != 1:
            raise ValueError("saved data must bind exactly one case")
        if any(n > 1 for n in counts.values()):
            raise ValueError("ambiguous initial case/data")
    return {"solver":solver, "files":normalized, "manifest_sha256":content_digest(normalized),
            "scope":"REVIEWED_DECLARED_FILES_ONLY", "native_execution_authorized":False,
            "execution_performed":False, "scientific_status":"NOT_RUN"}


def fluent_replay_binding(*, files, **request):
    bundle = verify_bundle(solver="fluent", run_dir=request["run_dir"], files=files)
    journal = next(r for r in bundle["files"] if r["role"] == "journal")
    if Path(request["journal"]) != Path(request["run_dir"]) / journal["path"] or request["journal_sha256"] != journal["sha256"]:
        raise ValueError("primary Journal differs from reviewed bundle")
    from .fluent_native_provider import journal_binding
    return dict(journal_binding(**request), dependency_bundle=bundle)


def comsol_replay_binding(*, run_dir, files, study_tag, cores, executable_sha256, solver_build):
    """Bind existing COMSOL isolated Batch command, never launch it."""
    bundle = verify_bundle(solver="comsol", run_dir=run_dir, files=files)
    root = Path(run_dir)
    model = next(r for r in bundle["files"] if r["role"] == "mph")
    if model["path"] != "input.mph":
        raise ValueError("existing isolated Batch requires input.mph")
    if not isinstance(solver_build, str) or not solver_build.strip():
        raise ValueError("reported solver build required")
    if (root/"result.mph").exists() or (root/"native.log").exists():
        raise ValueError("fresh output paths required")
    argv = command_for({"study_tag":study_tag, "cores":cores, "input_file":str(root/"input.mph")}, root)
    executable = checked_file(argv[0], "comsolbatch.exe", executable_sha256)
    with executable.open("rb") as stream:
        verify_stream(stream, executable_sha256)
    return {"provider":"comsol_batch", "status":"CANDIDATE", "argv":argv, "cwd":str(root),
            "solver_build_reported":solver_build, "executable_sha256":executable_sha256,
            "dependency_bundle":bundle, "native_execution_authorized":False,
            "execution_performed":False, "hard_deadline":"NOT_RUN", "scientific_status":"NOT_RUN"}

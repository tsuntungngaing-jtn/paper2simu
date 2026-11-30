"""Test-only integration for an independently enrolled Windows fixture host."""
from hashlib import sha256
import os
from pathlib import Path
import sys

from server import case_clock, coordination, isolated_batch, isolated_worker, review_authority

from server.coordination import Coordinator
from server.isolated_batch import read_json
from server.isolated_worker import supervise
from server.review_authority import content_digest, require_authority, require_verified

BASELINE = "a036090a9ed436be8d8a760fdad1ea5d7314a4a2"
PAYLOAD = "import time; time.sleep(600)"
MODULES = (case_clock, coordination, isolated_batch, isolated_worker, review_authority)


def local_path(root, value):
    path = Path(value)
    if not path.is_absolute():
        raise ValueError("absolute fixture path required")
    path = path.resolve(strict=True)
    if path == root or not path.is_relative_to(root):
        raise ValueError("fixture path escapes root")
    return path


def run_fixture(plan, evidence_index, authority, folder):
    """Called only by the approved external launcher with its review authority."""
    require_authority(plan, evidence_index, authority)
    if os.name != "nt" or plan["baseline"] != BASELINE or plan["purpose"] != "fixture-only":
        raise ValueError("unsupported fixture deployment")
    root = Path(plan["private_root"]).resolve(strict=True)
    folder = local_path(root, folder)
    require_verified(authority, "fixture_environment", {
        "fixture_root": str(root), "folder": str(folder),
        "launcher_pid": os.getpid(), "executor_id": plan["executor_id"],
        "baseline": BASELINE,
    })
    module_paths = {
        module.__name__: local_path(root, module.__file__) for module in MODULES
    }
    expected_modules = plan["module_sha256"]
    if set(expected_modules) != set(module_paths):
        raise ValueError("complete fixture module hashes required")
    if any(sha256(path.read_bytes()).hexdigest() != expected_modules[name]
           for name, path in module_paths.items()):
        raise ValueError("loaded fixture module origin differs from approved source")
    exe = local_path(root, plan["python_executable"])
    expected_hash = plan["python_sha256"]
    if exe.name.lower() != "python.exe" or exe != Path(sys.executable).resolve():
        raise ValueError("fixture interpreter must be the running private interpreter")
    request_path = local_path(root, folder / "request.json")
    snapshot = local_path(root, folder / "input.mph")
    if (request_path != folder / "request.json" or snapshot != folder / "input.mph"
            or snapshot.stat().st_size != 0):
        raise ValueError("fixture requires a local empty inert input snapshot")
    request = read_json(request_path)
    resource = request["resource_id"]
    if resource != plan["resource_id"] or not resource.startswith("fixture:"):
        raise ValueError("fixture resource domain required")
    if request.get("output_root") is not None or any(
        not request[key].startswith("fixture:") for key in ("case_id", "operation_id")
    ):
        raise ValueError("production-associated request refused")
    db = local_path(root, request["coordination_path"])
    clock = local_path(root, request["case_clock_path"])
    coordinator = Coordinator(db, resource)
    roots = coordinator.roots()
    if not roots or any(not Path(r).resolve().is_relative_to(root) for r in roots):
        raise ValueError("coordination roots must all be inside fixture environment")
    case = coordinator.case(request["case_id"])
    if not case or Path(case["clock_path"]).resolve() != clock:
        raise ValueError("original fixture clock binding required")
    digest = content_digest(request)
    # Coordinator allocates job_id and records owner separately at reservation.
    reserved_request = {key: value for key, value in request.items()
                        if key not in {"job_id", "owner"}}
    reserved_digest = content_digest(reserved_request)
    binding = {
        "fixture_root": str(root), "folder": str(folder), "python": str(exe),
        "python_sha256": expected_hash, "request_sha256": digest,
        "launcher_pid": os.getpid(), "resource_id": resource,
        "job_id": request["job_id"], "operation_id": request["operation_id"],
        "executor_id": plan["executor_id"], "baseline": BASELINE,
        "module_sha256": dict(expected_modules),
        "reserved_request_sha256": reserved_digest,
    }

    def verify_effective(effective, effective_folder):
        if effective_folder != folder or content_digest(effective) != digest:
            raise ValueError("fixture request changed after admission")
        if sha256(exe.read_bytes()).hexdigest() != expected_hash or snapshot.stat().st_size:
            raise ValueError("fixture executable or inert input changed")
        claim = coordinator.get(job_id=request["job_id"])
        if (not claim or claim["owner"] != request["owner"]
                or claim["operation_id"] != request["operation_id"]
                or claim["kind"] != "fixture"
                or content_digest(claim["request"]) != reserved_digest):
            raise ValueError("fixture claim is not bound to the reviewed request")
        for kind in ("fixture_os_isolation", "fixture_a05_admission", "fixture_a07_review"):
            require_verified(authority, kind, binding)

    def command_factory(effective, effective_folder):
        verify_effective(effective, effective_folder)
        return [str(exe), "-I", "-S", "-c", PAYLOAD]

    verify_effective(request, folder)
    supervise(folder, coordinator=coordinator, verifier=verify_effective,
              command_factory=command_factory)

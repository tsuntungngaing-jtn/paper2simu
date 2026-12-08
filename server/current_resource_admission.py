"""Operation-scoped present resource control for the existing local baseline.

Not a historical release, a new resource, a license checker or a generic
verifier. Only the existing actual elevated administrator policy is trusted.
Unknown remote scope, current claims, original budgets and strict lanes
remain subject to their original guards.
"""
from datetime import datetime
import json
import os
from pathlib import Path
import subprocess
import time

from .historical_evidence import _check_execution_times
from .native_first import digest
from .pc10_native_policy import canonical, protected, read_ref, require, sha_file


def _refs(refs, sid):
    require(isinstance(refs, list) and refs, "retained actual resource evidence required")
    for ref in refs:
        require(isinstance(ref, dict) and set(ref) == {"path", "sha256"}
                and digest(ref["sha256"]), "exact evidence reference required")
        path = protected(ref["path"], sid)
        require(path.stat().st_size > 0 and sha_file(path) == ref["sha256"],
                "resource evidence drift")


def observe_local():
    """Real OS observation; no service/process mutation."""
    require(os.name == "nt", "actual Windows observation required")
    ps = Path(os.environ["SystemRoot"]) / "System32/WindowsPowerShell/v1.0/powershell.exe"
    script = (
        "$ErrorActionPreference='Stop';"
        "$os=Get-CimInstance Win32_OperatingSystem;"
        "$p=@(Get-CimInstance Win32_Process | Select-Object ProcessId,Name,ExecutablePath,CommandLine);"
        "$s=@(Get-CimInstance Win32_Service | Select-Object Name,State,StartMode);"
        "$t=@(Get-ScheduledTask | ForEach-Object {[pscustomobject]@{TaskName=$_.TaskName;TaskPath=$_.TaskPath;State=$_.State.ToString()}});"
        "[Console]::OutputEncoding=[System.Text.Encoding]::UTF8;"
        "[pscustomobject]@{boot=$os.LastBootUpTime.ToUniversalTime().ToString('o');"
        "processes=$p;services=$s;tasks=$t}|ConvertTo-Json -Depth 5 -Compress"
    )
    return json.loads(subprocess.run([str(ps), "-NoProfile", "-NonInteractive", "-Command", script],
                                    check=True, capture_output=True, encoding="utf-8", timeout=30).stdout)


def _controls(policy, operation_id, *, idle, observer):
    p = policy.data
    scope = getattr(policy, "receipt", {}).get("current_admission")
    if scope is None:
        return None
    require(p["execution_profile"] == "BASELINE_SINGLE_WRITER" and p["strict_required"] is False
            and p["review_requirement"] == "ADVISORY" and p["human_hold"] is False
            and p["independent_veto"] is False, "strict/mandatory gates cannot use current local baseline")
    from .pc10_research import operation_ids
    return observe_exclusive_scope(scope, resource_id=p["resource_id"], host=p["host"],
                roots=p["roots"], operation_ids=operation_ids(p), operation_id=operation_id,
                sid=policy.sid, idle=idle, observer=observer, allow_standing=True)


def observe_exclusive_scope(scope, *, resource_id, host, roots, operation_ids, operation_id,
                            sid, idle, observer=observe_local, project_sha256=None, allow_standing=False):
    """Common current physical-resource observation, not a grant or historical release.

    The caller must already authenticate its original resource disposition.
    Historical baseline-only local-record exceptions remain in current_records.
    """
    # /1 remains an exact operation inventory. /2 is an explicitly new
    # administrator-approved project disposition, never an inferred upgrade
    # from /1. The strict host verifies signed project and derived trial first.
    project_bound=isinstance(scope,dict) and scope.get("schema")=="current-resource-admission/2"
    standing=isinstance(scope,dict) and scope.get("schema")=="current-resource-admission/3"
    selector="project_sha256" if project_bound else "operation_ids"
    fields = {"schema", "epoch_id", "resource_id", "host", "roots", selector,
              "license_type", "license_evidence", "coverage_evidence", "excluded_entries", "records"}
    if standing:
        require(allow_standing, "standing local recovery requires the protected baseline host")
        fields.add("origin_directory")
    require(isinstance(scope, dict) and set(scope) == fields
        and scope["schema"] in {"current-resource-admission/1","current-resource-admission/2",
                                "current-resource-admission/3"}
        and isinstance(scope["epoch_id"], str) and scope["epoch_id"]
        and scope["resource_id"] == resource_id
        and scope["host"].casefold() == host.casefold()
        and set(scope["roots"]) == set(roots), "current scope differs from original resource")
    if project_bound:
        require(digest(project_sha256) and scope["project_sha256"]==project_sha256
                and operation_id in operation_ids and scope["records"]==[],
                "operation not covered by actual project resource disposition")
    else:
        ops = scope["operation_ids"]
        require(isinstance(ops, list) and len(set(ops)) == len(ops) and set(ops) <= set(operation_ids)
                and operation_id in ops, "operation not covered by actual administrator disposition")
    require(scope["license_type"] in {"CPU_LOCKED", "NAMED_SINGLE_USER", "FLOATING_NETWORK", "OTHER"},
            "actual license type required, not assumed network pool")
    # The actual administrator must attest that the relevant physical
    # execution allocation is exclusively controlled; license/coverage
    # records are not inferred from the local OS probes below.
    _refs(scope["license_evidence"], sid)
    _refs(scope["coverage_evidence"], sid)
    observed = observer()
    require(isinstance(observed, dict) and set(observed) == {"boot", "processes", "services", "tasks"}
            and all(isinstance(observed[k], list) for k in ("processes", "services", "tasks"))
            and observed["processes"], "incomplete actual Windows inventory")
    boot = datetime.fromisoformat(observed["boot"].replace("Z", "+00:00"))
    require(boot.tzinfo is not None and 0 < boot.timestamp() <= time.time(), "invalid actual boot boundary")
    services = {x["Name"].casefold(): x for x in observed["services"]}
    tasks = {(x["TaskPath"] + x["TaskName"]).casefold(): x for x in observed["tasks"]}
    entries = scope["excluded_entries"]
    require(isinstance(entries, list) and entries, "actual uncoordinated entry inventory required")
    seen = set()
    for e in entries:
        require(isinstance(e, dict) and set(e) == {"entry_id", "kind", "name", "command_fragments", "evidence"}
                and isinstance(e["entry_id"], str) and e["entry_id"] and e["entry_id"] not in seen
                and e["kind"] in {"WINDOWS_SERVICE", "WINDOWS_TASK", "ADMIN_CONTROLLED_MANUAL"}
                and isinstance(e["name"], str) and e["name"].strip()
                and isinstance(e["command_fragments"], list) and e["command_fragments"]
                and all(isinstance(x, str) and x.strip() for x in e["command_fragments"]),
                "exact excluded producer identity required")
        seen.add(e["entry_id"])
        _refs(e["evidence"], sid)
        name = e["name"].casefold()
        if e["kind"] == "WINDOWS_SERVICE":
            service = services.get(name, {})
            require(service.get("State") == "Stopped" and service.get("StartMode") == "Disabled",
                    "uncoordinated service not stopped and disabled: " + e["entry_id"])
        elif e["kind"] == "WINDOWS_TASK":
            require(tasks.get(name, {}).get("State") == "Disabled",
                    "uncoordinated scheduled task not disabled: " + e["entry_id"])
        # Manual/external exclusion is maintained by the actual resource
        # administrator, not proved by a process snapshot. Do not claim
        # control over unrelated accounts or remote execution domains.
        for process in observed["processes"]:
            if process["ProcessId"] == os.getpid():
                continue
            raw = " ".join(str(process.get(k) or "") for k in ("Name", "ExecutablePath", "CommandLine")).casefold()
            require(not all(x.casefold() in raw for x in e["command_fragments"]),
                    "excluded producer still running: " + e["entry_id"])
    if idle:
        for process in observed["processes"]:
            name = str(process.get("Name") or "").casefold()
            exe = str(process.get("ExecutablePath") or "").casefold()
            require(not name.startswith(("comsol", "mphserver"))
                    and not (name in {"java.exe", "javaw.exe"} and "comsol" in exe),
                    "current native process exists before reservation")
    observation={"epoch_id": scope["epoch_id"], "operation_id": operation_id,
                 "observed_ns": time.time_ns(), "boot": observed["boot"],
                 "excluded_entries": sorted(seen), "idle_observed": bool(idle)}
    if project_bound:
        observation["project_sha256"]=project_sha256
    return scope, boot.timestamp(), observation


def _standing_records(scope, roots, sid):
    """Read original provenance from the once-enrolled protected directory.

    The fixed resource policy, not a writable manifest or caller assertion,
    authorizes this path. Existing /1 associations remain valid migration
    inputs. An unrecorded job is not silently cleared.
    """
    directory = protected(scope["origin_directory"], sid)
    protected(directory.parent, sid)
    require(directory.is_dir() and not any(directory.is_relative_to(root) for root in roots),
            "standing origin directory must be private and outside enrolled output roots")
    records = list(scope["records"])
    for path in sorted(directory.iterdir()):
        if path.suffix != ".json":
            continue
        original = json.loads(protected(path, sid).read_bytes())
        require(isinstance(original, dict) and set(original) == {"manifest", "origin"},
                "invalid protected original history association")
        records.append(original)
    return records


def current_records(policy, roots, operation_id, *, observer=observe_local, idle=True,
                    signed_receipts=None):
    checked = _controls(policy, operation_id, idle=idle, observer=observer)
    if checked is None:
        return None
    scope, boot, observation = checked
    if not idle:
        return {"observation": observation}
    require(isinstance(scope["records"], list), "explicit original record inventory required")
    standing = scope["schema"] == "current-resource-admission/3"
    inventory = _standing_records(scope, roots, policy.sid) if standing else scope["records"]
    records = {}
    seen = set()
    for item in inventory:
        require(isinstance(item, dict) and set(item) == {"manifest", "origin"},
                "exact history association required")
        ref = item["manifest"]
        require(isinstance(ref, dict) and set(ref) == {"path", "sha256"}
                and digest(ref["sha256"]), "exact original manifest reference required")
        path = canonical(ref["path"])
        require(path.parent.name == "job-manifests" and path.parent.parent in roots
                and path.suffix == ".json" and path not in seen and sha_file(path) == ref["sha256"],
                "original manifest bytes or resource binding differ")
        seen.add(path)
        row = json.loads(path.read_bytes())
        # The signed exception remains available; do not count it a second
        # time as automatic recovery. The signed verifier has already
        # authenticated the original bytes under this Coordinator snapshot.
        if standing and path in (signed_receipts or {}):
            require(signed_receipts[path]["manifest_sha256"] == ref["sha256"],
                    "signed and automatic original manifest conflict")
            continue
        eligible = {"failed", "queued", "running", "recovery_pending"} if standing else {"failed"}
        require(row.get("status") in eligible and row.get("job_id") == path.stem
                and not row.get("coordination_job_id"), "only eligible uncoordinated history may be recovered")
        if standing:
            # No automatic resource decision may erase a historical
            # submission from the immutable cumulative count.
            require(row["job_id"] in policy.data["counted_job_ids"],
                    "original historical submission not bound to cumulative budget")
        origin = read_ref(item["origin"], policy.sid)
        require(set(origin) == {"job_id", "operation_id", "model_name", "study_name",
                                "submitted_at", "case_id", "host_id", "resource_id",
                                "execution_site", "source_artifacts"}
                and origin["execution_site"] == "LOCAL_ONLY"
                and origin["host_id"].casefold() == policy.data["host"].casefold()
                and origin["resource_id"] == policy.data["resource_id"]
                and isinstance(origin["case_id"], str) and origin["case_id"].strip()
                and origin["case_id"] != policy.data["clock_contract"]["case_id"],
                "original local execution/other case not proven; remote and current case stay blocked")
        for key in ("job_id", "model_name", "study_name", "submitted_at"):
            require(key in row and row[key] == origin[key], "original execution identity mismatch: " + key)
        if "operation_id" in row:
            require(isinstance(row["operation_id"], str) and row["operation_id"]
                    and origin["operation_id"] == row["operation_id"],
                    "original operation identity mismatch")
        else:
            require(origin["operation_id"] is None,
                    "legacy manifest has no original operation ID; do not invent one")
        for key in ("case_id", "host_id", "resource_id", "execution_site"):
            if key in row:
                require(row[key] == origin[key], "original execution scope conflict")
        _refs(origin["source_artifacts"], policy.sid)
        _check_execution_times(row, boot)
        records[path] = {"manifest_sha256": ref["sha256"], "job_id": row["job_id"],
                         "operation_id": row.get("operation_id"), "historical_outcome": row["status"],
                         "historical_lifecycle": ("LOCAL_PROCESS_ENDED_BY_BOOT_BOUNDARY" if standing
                                                  else "ORIGINAL_EXIT_TIME_UNKNOWN"),
                         "current_resource_admission": "LOCAL_BOOT_AND_CONTROL_OBSERVED"}
        if standing:
            records[path].update(recovery_mode="STANDING_LOCAL_BOOT",
                                 native_result="LOST_UNVERIFIED",
                                 scientific_status="UNVERIFIED",
                                 historical_budget="UNCHANGED")
    return {"records": records, "observation": observation, "historical_disposition_changed": False}

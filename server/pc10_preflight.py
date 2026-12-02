"""Unprivileged, read-only PC10 diagnostic projection. Never grants admission.

Only explicitly supplied readable files are opened; no referenced paths are
followed, no commercial modules imported, no protected state initialized.
Draft/contract copies are declarations, not authenticated task authority.
"""
import argparse
import hashlib
import importlib.metadata
import importlib.util
import json
import os
from pathlib import Path
import re
import sys
import time

MAX_BYTES = 4 * 1024 * 1024
CONTRACT_FIELDS = ("execution_profile", "execution_mode", "strict_required",
                   "review_requirement", "human_hold", "independent_veto")
REQUIRED_BINDINGS = ("resource_receipt", "resource_id", "executor_id",
                     "endpoint_id", "coordination_db", "production_clock",
                     "audit_dir", "clock_contract.case_id",
                     "clock_contract.history", "production.case_id")
BASELINE = "BASELINE_SINGLE_WRITER"


def read_copy(path):
    """Read one caller-selected ordinary file, without following its contents."""
    with Path(path).open("rb") as f:
        raw = f.read(MAX_BYTES + 1)
    if len(raw) > MAX_BYTES:
        raise ValueError("diagnostic input exceeds 4 MiB")
    obj = json.loads(raw)
    if not isinstance(obj, dict):
        raise ValueError("diagnostic object required")
    return obj, hashlib.sha256(raw).hexdigest()


def _lookup(obj, key):
    for part in key.split("."):
        if not isinstance(obj, dict) or part not in obj:
            return False, None
        obj = obj[part]
    return True, obj


def _present(key, value):
    if key == "clock_contract.history":
        return isinstance(value, list)
    if key == "resource_receipt":
        return (isinstance(value, dict) and isinstance(value.get("path"), str)
                and bool(value["path"].strip())
                and isinstance(value.get("sha256"), str)
                and re.fullmatch(r"[0-9a-f]{64}", value["sha256"]) is not None)
    return isinstance(value, str) and bool(value.strip())


def _same(a, b):
    return type(a) is type(b) and a == b


def contract_report(draft, contract_copy=None, *, strict_runtime=None):
    """Compare explicitly supplied declarations; never select or change a profile.

    Scientific collaboration/final review are separate from per-operation
    permission. Neither proves the other; old policy fields retain semantics.
    """
    issues = []
    valid = {
        "execution_profile": ("BASELINE_SINGLE_WRITER", "STRICT_MULTI_AGENT"),
        "execution_mode": ("UNATTENDED", "SUPERVISED", "HUMAN_REQUIRED"),
        "strict_required": (True, False),
        "review_requirement": ("ADVISORY", "INDEPENDENT_REQUIRED"),
        "human_hold": (True, False),
        "independent_veto": (True, False),
    }
    for key, allowed in valid.items():
        if not any(_same(draft.get(key), v) for v in allowed):
            issues.append({"field": key, "code": "DECLARATION_MISSING_OR_INVALID"})
        if contract_copy is not None:
            if key not in contract_copy:
                issues.append({"field": key, "code": "CONTRACT_COPY_INCOMPLETE"})
            elif not _same(draft.get(key), contract_copy[key]):
                issues.append({"field": key, "code": "CONTRACT_DECLARATION_CONFLICT"})
    baseline_shape = (draft.get("execution_profile") == BASELINE
                      and draft.get("execution_mode") == "UNATTENDED"
                      and draft.get("strict_required") is False
                      and draft.get("review_requirement") == "ADVISORY"
                      and draft.get("human_hold") is False
                      and draft.get("independent_veto") is False)
    if not baseline_shape:
        issues.append({"field": "execution_profile", "code": "LOCAL_BASELINE_SHAPE_INCOMPATIBLE"})
    if strict_runtime is True:
        issues.append({"field": "strict_runtime", "code": "STRICT_RUNTIME_DECLARED"})
    if strict_runtime is None:
        issues.append({"field": "strict_runtime", "code": "RUNTIME_SCOPE_UNVERIFIED"})
    return {"status": "DECLARATION_ISSUES" if issues else "SHAPE_MATCH_NOT_AUTHENTICATED",
            "baseline_shape": baseline_shape, "issues": issues,
            "contract_authority": "UNVERIFIED",
            "scientific_collaboration": "SEPARATE_FROM_RESOURCE_AUTHORITY",
            "final_scientific_review": "ORIGINAL_TASK_CONTRACT_REQUIRED"}


def inspect_draft(draft, contract_copy=None, *, now_ns, strict_runtime=None):
    if not isinstance(draft, dict) or draft.get("schema") != "pc10-native-policy/1":
        raise ValueError("original policy draft schema required")
    if contract_copy is not None and not isinstance(contract_copy, dict):
        raise ValueError("contract copy must be an object")
    rows = []
    for key in REQUIRED_BINDINGS:
        found, value = _lookup(draft, key)
        rows.append({"field": key, "status": "PRESENT_UNVERIFIED" if found and _present(key, value)
                     else "MISSING_OR_INVALID"})
    for key in ("enrollment", "clock_enrollment"):
        rows.append({"field": key, "status": "DECLARED_UNVERIFIED"
                     if draft.get(key) in ("FIRST", "RESTORE") else "MISSING_OR_INVALID"})
    expiry = draft.get("submission_window_expires_ns")
    rows.append({"field": "submission_window_expires_ns",
                 "status": ("FUTURE_DECLARATION_UNVERIFIED" if type(expiry) is int and expiry > now_ns
                            else "EXPIRED_OR_INVALID")})
    # A missing old field does not establish FIRST; [] does not prove zero history.
    cc = draft.get("clock_contract")
    pr = draft.get("production")
    case_conflict = (isinstance(cc, dict) and isinstance(pr, dict)
                     and _present("case", cc.get("case_id"))
                     and _present("case", pr.get("case_id"))
                     and cc["case_id"] != pr["case_id"])
    return {"schema": "pc10-readonly-preflight/1", "status": "DIAGNOSTIC_ONLY",
            "contract": contract_report(draft, contract_copy, strict_runtime=strict_runtime),
            "bindings": rows, "case_identity_conflict": case_conflict,
            "enrollment": "UNKNOWN", "clock_balance": "UNVERIFIED",
            "resource_admission": "UNVERIFIED", "submission_authority": "UNVERIFIED",
            "fixture_execution": "NOT_RUN", "production": "NOT_RUN",
            "native_execution_authorized": False, "execution_performed": False,
            "next_action": "Resolve named evidence with actual issuer; elevated prepare-registration remains required."}


def legacy_fields(record):
    """Classify observed legacy keys, not a schema migration or disposition.

    No synthetic identity, resource release or time inference. Input must be
    one retained record; a missing key is not proof it never existed.
    """
    if not isinstance(record, dict):
        raise ValueError("legacy record object required")
    fields = ("operation_id", "job_id", "owner", "resource_id", "executor_id",
              "endpoint_id", "coordination_db", "production_clock", "case_id",
              "status", "state")
    return {"fields": [{"field": k, "status": ("OBSERVED_UNVERIFIED"
                         if k in record and record[k] is not None else "NOT_OBSERVED")}
                        for k in fields],
            "schema_applicability": "REQUIRES_ARCHIVED_VERSION_AND_SCHEMA_EVIDENCE",
            "historical_disposition": "UNKNOWN", "native_time": "UNVERIFIED",
            "enrollment": "UNKNOWN", "native_execution_authorized": False}


def _file_sha256(path):
    h = hashlib.sha256()
    with Path(path).open("rb") as f:
        for block in iter(lambda: f.read(1024 * 1024), b""):
            h.update(block)
    return h.hexdigest()


def deployment_report(skill=None):
    """Inspect current interpreter and installed metadata without importing vendors."""
    packages = {}
    for name, module in (("paper2simu", "server"), ("mph", "mph"),
                         ("JPype1", "jpype"), ("numpy", "numpy"),
                         ("cryptography", "cryptography"), ("mcp", "mcp"),
                         ("pywin32", "win32api"), ("setuptools", "setuptools")):
        try:
            version = importlib.metadata.version(name)
        except importlib.metadata.PackageNotFoundError:
            version = None
        try:
            discoverable = importlib.util.find_spec(module) is not None
        except (ImportError, ValueError, OSError):
            discoverable = False
        packages[name] = {"version": version, "module_discoverable": discoverable}
    missing = [name for name in ("paper2simu", "mph", "JPype1", "numpy", "cryptography", "mcp")
               if packages[name]["version"] is None or not packages[name]["module_discoverable"]]
    if os.name == "nt" and (packages["pywin32"]["version"] is None
                           or not packages["pywin32"]["module_discoverable"]):
        missing.append("pywin32")
    interpreter = Path(sys.executable).resolve(strict=True)
    module = Path(__file__).resolve(strict=True)
    entry = module.with_name("pc10_native_entry.py")
    result = {"python": str(interpreter), "python_sha256": _file_sha256(interpreter),
              "python_version": sys.version.split()[0], "prefix": sys.prefix,
              "isolated_python": bool(sys.flags.isolated),
              "diagnostic_module": {"path": str(module), "sha256": _file_sha256(module)},
              "native_entry_on_disk": {"path": str(entry), "sha256": _file_sha256(entry)}
                    if entry.is_file() else None,
              "platform": sys.platform, "packages": packages, "missing": missing,
              "status": "DEPENDENCIES_MISSING" if missing else "DISCOVERED_NOT_IMPORTED",
              "vendor_launch": "NOT_RUN", "administrator_authority": "UNVERIFIED",
              "native_execution_authorized": False}
    if skill is not None:
        with Path(skill).open("rb") as f:
            data = f.read(MAX_BYTES + 1)
        if len(data) > MAX_BYTES:
            raise ValueError("skill input exceeds 4 MiB")
        result["skill_sha256"] = hashlib.sha256(data).hexdigest()
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--request", type=Path)
    parser.add_argument("--contract-copy", type=Path)
    parser.add_argument("--legacy-record", type=Path, action="append", default=[])
    parser.add_argument("--skill", type=Path)
    parser.add_argument("--require-discovery", action="store_true",
                        help="exit 2 if required packages or native entry are missing; not a live gate")
    args = parser.parse_args()
    if args.contract_copy is not None and args.request is None:
        parser.error("--contract-copy requires --request")
    if len(args.legacy_record) > 32:
        parser.error("at most 32 explicitly selected legacy records")
    try:
        output = {"schema": "pc10-readonly-diagnostic/1",
                  "deployment": deployment_report(args.skill),
                  "native_execution_authorized": False, "execution_performed": False}
        if args.request is not None:
            request, sha = read_copy(args.request)
            contract, contract_sha = (read_copy(args.contract_copy)
                                      if args.contract_copy is not None else (None, None))
            output["draft"] = inspect_draft(
                request, contract, now_ns=time.time_ns(),
                strict_runtime=(True if os.getenv("PAPER2SIMU_REQUIRE_A04_GATE") == "1" else None))
            output["draft"]["request_sha256"] = sha
            output["draft"]["contract_copy_sha256"] = contract_sha
        output["legacy"] = []
        for path in args.legacy_record:
            record, sha = read_copy(path)
            output["legacy"].append(dict(legacy_fields(record), sha256=sha))
        print(json.dumps(output, ensure_ascii=False, indent=2, allow_nan=False))
        # Successful diagnostics are not successful resource admission.
        if args.require_discovery and (output["deployment"]["missing"]
                                       or output["deployment"]["native_entry_on_disk"] is None):
            parser.exit(2)
    except (ValueError, OSError, RuntimeError) as exc:
        parser.exit(1, json.dumps({"status": "DIAGNOSTIC_ERROR", "error": str(exc),
                                  "native_execution_authorized": False}) + "\n")


if __name__ == "__main__":
    main()

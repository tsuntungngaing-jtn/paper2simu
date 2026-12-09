"""Prepare actual administrator-approved adoption using existing PC10 receipts.

No new authority, ledger, policy store or submission. A protected decision
from the actual resource administrator is required; this is not an AI-issued
approval. FIRST allocates new infrastructure only where actually authorized;
historical case/clock facts must come from retained evidence.
"""
import argparse
from copy import deepcopy
import hashlib
import json
import os
from pathlib import Path
import socket
import time

from . import pc10_enrollment as enrollment
from .pc10_native_policy import (ElevationRequired, canonical, durable, protected, read_ref, require,
                                 sha_file, windows_admin, register_policy)
from .review_authority import content_digest

DECISION_FIELDS = {"schema", "request_sha256", "host", "administrator_sid",
                   "resource_id", "roots", "disposition", "observations",
                   "allocation", "original_inventory", "clock_contract_ref"}
OPTIONAL = {"current_admission", "excluded_local_ports"}


def _ref(path):
    return {"path": str(path), "sha256": sha_file(path)}


def assemble_receipt(draft, decision, clock, *, request_sha, decision_ref, sid, host):
    """Build the existing receipt format without changing any original facts."""
    require(isinstance(draft, dict) and draft.get("schema") == "pc10-native-policy/1",
            "original unregistered request required")
    require(draft.get("resource_receipt") in (None, ""),
            "reuse original resource receipt; no replacement")
    require(draft.get("execution_profile") == "BASELINE_SINGLE_WRITER"
            and draft.get("execution_mode") == "UNATTENDED"
            and draft.get("strict_required") is False
            and draft.get("review_requirement") == "ADVISORY"
            and draft.get("human_hold") is False and draft.get("independent_veto") is False,
            "this adoption lane cannot change strict or mandatory task requirements")
    require(isinstance(decision, dict) and DECISION_FIELDS <= set(decision) <= DECISION_FIELDS | OPTIONAL
            and decision["schema"] == "pc10-adoption-decision/1"
            and decision["request_sha256"] == request_sha
            and decision["administrator_sid"] == sid
            and isinstance(decision["host"], str) and decision["host"].casefold() == host.casefold()
            and decision["disposition"] == "EXCLUSIVE_ADMITTED",
            "exact applicable actual administrator adoption decision required")
    require(isinstance(decision["roots"], list) and isinstance(draft.get("roots"), list)
            and set(decision["roots"]) == set(draft["roots"])
            and len(set(decision["roots"])) == len(decision["roots"]),
            "original complete resource roots differ")
    require(draft.get("host") in (None, "") or
            isinstance(draft["host"], str) and draft["host"].casefold() == host.casefold(),
            "original host conflict")
    require(draft.get("administrator_sid") in (None, "", sid), "original administrator conflict")
    require(isinstance(decision["allocation"], dict)
            and set(decision["allocation"]) == set(enrollment.BINDINGS),
            "exact approved FIRST/RESTORE infrastructure binding required")
    require(isinstance(clock, dict) and set(clock) == {"case_id", "budget_seconds", "contract_sha256", "history"}
            and isinstance(clock["case_id"], str) and clock["case_id"].strip(),
            "retained original complete native clock contract required")
    old_clock = draft.get("clock_contract")
    require(isinstance(old_clock, dict) and all(v is None or clock.get(k) == v
            for k, v in old_clock.items()), "original clock history/contract conflict")
    require(isinstance(draft.get("production"), dict)
            and draft["production"].get("case_id") in (None, "", clock["case_id"]),
            "original production case conflict")
    for key, value in {"resource_id": decision["resource_id"], **decision["allocation"]}.items():
        if key not in enrollment.MODES:
            require(draft.get(key) in (None, "", value), "original binding conflict: " + key)
    for k in ("observations", "original_inventory"):
        require(isinstance(decision[k], list) and bool(decision[k]), "actual retained evidence required: " + k)
    receipt = {k: deepcopy(decision[k]) for k in
               ("host", "administrator_sid", "resource_id", "roots", "disposition", *OPTIONAL)
               if k in decision}
    receipt["observations"] = deepcopy(decision["observations"]) + [decision_ref]
    receipt["enrollment_binding"] = {**deepcopy(decision["allocation"]),
        "case_id": clock["case_id"], "clock_contract_sha256": content_digest(clock),
        "clock_contract": deepcopy(clock),
        "original_inventory": deepcopy(decision["original_inventory"]) + [decision["clock_contract_ref"], decision_ref]}
    return receipt


def materialize(request, decision_path, target):
    """Actual elevated administrator materializes the existing receipt, never a grant from observations alone."""
    me = windows_admin()
    sid, host = me["sid"], socket.gethostname()
    require(os.getenv("PAPER2SIMU_REQUIRE_A04_GATE") != "1", "strict runtime cannot use local baseline")
    request = canonical(request)
    raw = request.read_bytes()
    draft = json.loads(raw)
    dp = protected(decision_path, sid)
    dr = _ref(dp)
    decision = read_ref(dr, sid)
    require(isinstance(decision, dict) and "clock_contract_ref" in decision, "actual clock reference required")
    clock = read_ref(decision["clock_contract_ref"], sid)
    receipt = assemble_receipt(draft, decision, clock,
                               request_sha=hashlib.sha256(raw).hexdigest(),
                               decision_ref=dr, sid=sid, host=host)
    # Use the existing authoritative validation, including complete original
    # inventory, exact history projection, protected references and paths.
    check = deepcopy(draft)
    check.update(host=host, administrator_sid=sid)
    binding = enrollment.resolve_binding(check, receipt, sid)
    check.update({k: binding[k] for k in ("resource_id", *enrollment.BINDINGS, "clock_contract")})
    check["production"]["case_id"] = binding["production.case_id"]
    enrollment.verify_enrollment_paths(check, sid)
    target = canonical(target, False)
    protected(target.parent, sid)
    roots = [canonical(x) for x in draft["roots"]]
    require(not any(path.is_relative_to(root) for root in roots for path in
                    (target, dp, canonical(decision["clock_contract_ref"]["path"]))),
            "decision, original clock contract and receipt must be outside original writable output roots")
    require(request.read_bytes() == raw and sha_file(dp) == dr["sha256"]
            and sha_file(protected(decision["clock_contract_ref"]["path"], sid)) ==
                decision["clock_contract_ref"]["sha256"],
            "original request, decision or clock contract changed")
    # No overwrite; no Coordinator/clock creation. Existing register rechecks.
    durable(target, receipt)
    return {"status": "RESOURCE_RECEIPT_MATERIALIZED", "receipt": _ref(target),
            "enrollment": binding["enrollment"], "clock_enrollment": binding["clock_enrollment"],
            "native_execution_authorized": False, "coordinator_initialized": False,
            "clock_initialized": False}


def plan(request, receipt=None, window=None):
    try:
        result = enrollment.prepare_registration(request, receipt, window_path=window)
    except ElevationRequired:
        if receipt is not None or window is not None:
            raise
        from .pc10_preflight import inspect_draft, read_copy
        draft, digest = read_copy(request)
        result = inspect_draft(draft, now_ns=time.time_ns(),
                               strict_runtime=True if os.getenv("PAPER2SIMU_REQUIRE_A04_GATE") == "1" else None)
        result.update(request_sha256=digest, management_window_request=None,
                      adoption_next="RESOLVE_ACTUAL_DEPENDENCIES")
        return result
    remaining = [x for x in result["blockers"] if x["field"] not in
                 {"submission_window_expires_ns", "window_authorization"}]
    p = result["draft"]
    expiry = p.get("submission_window_expires_ns")
    result["adoption_next"] = "REGISTER_EXISTING_ROUTE" if not result["blockers"] else "RESOLVE_ACTUAL_DEPENDENCIES"
    result["management_window_request"] = None
    if not remaining and result["blockers"] and type(expiry) is int and expiry > 0:
        result["management_window_request"] = {
            "schema": "pc10-submission-window/1",
            "scope_sha256": enrollment.window_scope(p),
            "previous_expires_ns": expiry,
            "expires_ns": None, "authorized_at_ns": None, "observations": None,
            "status": "REQUEST_ONLY_NOT_AUTHORIZATION"}
        result["adoption_next"] = "OBTAIN_ACTUAL_MANAGEMENT_WINDOW"
    if result["status"] == "REGISTRATION_DRAFT_READY":
        result["commissioning_sha256"] = commissioning_digest(result)
    return result


def commissioning_digest(prepared):
    """Bind an explicit approval to the original request and exact derived draft."""
    require(prepared["status"] == "REGISTRATION_DRAFT_READY" and not prepared["blockers"],
            "only a ready original registration draft can be approved")
    return content_digest({"request_sha256": prepared["request_sha256"],
                           "draft": prepared["draft"]})


def commission_registration(request, target, *, receipt=None, window=None, approved_sha256):
    """Consume a reviewed exact draft through the existing local registration gate.

    Historical baseline registration only. No solver, new grant scope, elevation,
    or strict production commissioning. The actual local administrator must
    explicitly approve the commissioning digest produced by plan.
    """
    from uuid import uuid4
    me = windows_admin()
    prepared = enrollment.prepare_registration(request, receipt, window_path=window)
    if prepared["status"] != "REGISTRATION_DRAFT_READY":
        return prepared
    require(commissioning_digest(prepared) == approved_sha256,
            "commissioning draft changed or approval digest differs; review actual prepared evidence")
    target = canonical(target, False)
    protected(target.parent, me["sid"])
    require(not target.exists(), "protected policy already exists; reuse original registration")
    stage = target.with_name(".commission-" + uuid4().hex + ".json")
    try:
        durable(stage, prepared["draft"])
        require(json.loads(protected(stage, me["sid"]).read_bytes()) == prepared["draft"],
                "prepared registration draft readback differs")
        result = register_policy(stage, target)
    finally:
        if stage.exists():
            stage.unlink()
    return {**result, "commissioning_sha256": approved_sha256,
            "native_execution_authorized": False, "native_execution": "NOT_RUN"}


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("command", choices=["plan", "materialize-resource", "commission-registration"])
    p.add_argument("--request", required=True, type=Path)
    p.add_argument("--resource-receipt", type=Path)
    p.add_argument("--window-receipt", type=Path)
    p.add_argument("--decision", type=Path)
    p.add_argument("--output", type=Path)
    p.add_argument("--approve", action="store_true")
    p.add_argument("--commissioning-sha256", help="exact reviewed ready draft digest from plan")
    a = p.parse_args()
    try:
        if a.command == "materialize-resource":
            if not (a.decision and a.output and a.approve) or a.resource_receipt or a.window_receipt or a.commissioning_sha256:
                p.error("actual approved decision, new output and explicit administrator approval required")
            result = materialize(a.request, a.decision, a.output)
        elif a.command == "commission-registration":
            if not (a.output and a.approve and a.commissioning_sha256) or a.decision:
                p.error("actual administrator approval of exact commissioning digest and new policy output required")
            result = commission_registration(a.request, a.output, receipt=a.resource_receipt,
                                             window=a.window_receipt, approved_sha256=a.commissioning_sha256)
        else:
            if a.decision or a.output or a.approve or a.commissioning_sha256:
                p.error("plan is read-only")
            result = plan(a.request, a.resource_receipt, a.window_receipt)
        print(json.dumps(result, ensure_ascii=False, indent=2, allow_nan=False))
        if result["status"] == "REGISTRATION_DRAFT_BLOCKED":
            p.exit(2)
    except (ValueError, PermissionError, OSError, RuntimeError, KeyError, TypeError) as exc:
        p.exit(1, json.dumps({"status": "BLOCKED", "error": str(exc),
                              "native_execution_authorized": False}) + "\n")


if __name__ == "__main__":
    main()

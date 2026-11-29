"""Opt-in host integration contract for Round 10, using the authoritative journal.

No provider is invented. Callbacks are enrolled by a trusted host, not a model.
Never calls a native solver, changes permissions or releases resource claims.
"""
import math
import json
from .dynamic_evidence import stage
from .review_authority import require_authority, require_verified, content_digest
from .artifact_dependencies import evaluate_carry
from .trace_evidence import replay_consumption
from .receipt_evidence import load_receipt, load_retained_bytes
from .readonly_dispatch import READ_ROLES
import hashlib


def dispatch_once(transaction, plan, event, *, host, append_context):
    """Persist one authenticated intent before invoking the enrolled host.

    An exception or lost reply is unresolved, not retryable. The actual host
    must implement idempotency by dispatch_id and real provider ACL. Its returned
    bytes are staged/reviewed separately; this function never certifies output.
    """
    authority = append_context["authority"]
    index = append_context["approved_index"]
    require_authority(plan, index, authority)
    node = next((n for n in plan["work_nodes"] if n["id"] == event.get("node_id")), None)
    if (event.get("event") != "dispatch_intent" or node is None
            or node["owner_role"] not in READ_ROLES
            or node["operation_scope"] not in {"read_only", "independent_review"}
            or node.get("requires_submission") or node.get("requires_idle_solver")):
        raise ValueError("only approved read-only specialist intent may dispatch")
    if host is None:
        return {"status": "BLOCKED_HOST_ADAPTER", "native_execution_authorized": False}
    if not callable(getattr(host, "invoke_readonly", None)):
        raise ValueError("enrolled host invocation interface required")
    binding = {k: event[k] for k in ("task_id", "node_id", "revision_binding",
               "resource_domain", "dispatch_id", "worker_id", "thread_id",
               "plan_sha256", "role", "operation_id")}
    binding["scope"] = node["operation_scope"]
    binding["host_id"] = getattr(host, "host_id", None)
    if not isinstance(binding["host_id"], str) or not binding["host_id"].strip():
        raise ValueError("actual enrolled host ID required")
    require_verified(authority, "round10_host_dispatch_permission", binding)
    result = transaction.append(plan, event, **append_context)
    if result["status"] != "RECORDED":
        return {"status": "RECONCILE_ORIGINAL_INTENT", "native_execution_authorized": False}
    # Do not replay even if a host raises before returning a receipt.
    try:
        require_verified(authority, "round10_host_dispatch_permission", binding)
        reply = host.invoke_readonly(dict(binding))
    except Exception:
        return {"status": "OUTCOME_UNKNOWN", "dispatch_id": binding["dispatch_id"],
                "native_execution_authorized": False}
    if not isinstance(reply, bytes) or not reply:
        return {"status": "OUTCOME_UNKNOWN", "dispatch_id": binding["dispatch_id"],
                "native_execution_authorized": False}
    try:
        receipt = json.loads(reply)
        if (not isinstance(receipt, dict) or receipt.get("host_binding") != binding
                or not isinstance(receipt.get("call_id"), str) or not receipt["call_id"].strip()):
            raise ValueError("unbound host reply")
        require_verified(authority, "round10_actual_host_reply", receipt)
        delta = stage(append_context["root"], receipt["receipt_id"], reply)
        if set(delta) & set(index):
            raise ValueError("reply receipt identity already approved")
    except Exception:
        return {"status": "OUTCOME_UNKNOWN", "dispatch_id": binding["dispatch_id"],
                "native_execution_authorized": False}
    return {"status": "HOST_REPLY_REQUIRES_STAGING_AND_REVIEW",
            "dispatch_id": binding["dispatch_id"], "call_id": receipt["call_id"],
            "staged_delta": delta, "completion_verified": False,
            "native_execution_authorized": False}


def rereview_candidates(old, new, manifest, review_nodes, *, root, index, authority):
    """Use the reviewed artifact dependency graph; no veto is cleared here."""
    require_verified(authority, "round10_review_node_mapping",
                     {"manifest_sha256": content_digest(manifest),
                      "mapping_sha256": content_digest(review_nodes)})
    impact = evaluate_carry(old, new, manifest, root=root, index=index, authority=authority)
    if not set(review_nodes).issubset(impact):
        raise ValueError("unmapped artifact")
    reviews = set()
    for artifact, node in review_nodes.items():
        if not isinstance(node, str) or not node.strip():
            raise ValueError("review node required")
        if impact[artifact]["status"] == "INVALIDATED":
            reviews.add(node)
    return {"invalidated": sorted(k for k, v in impact.items() if v["status"] == "INVALIDATED"),
            "review_nodes": sorted(reviews), "status": "NEW_REVISION_AND_REVIEW_REQUIRED",
            "veto_cleared": False, "native_execution_authorized": False}


def drain_ready(refresh, execute, *, max_actions=16):
    """Refresh the authoritative candidate view after each actual action.

    refresh must reread the same approved journal and current authority.
    execute must use the original dispatch/approval path. This is not a daemon.
    Stable business milestones, not timestamps, count as progress.
    """
    if type(max_actions) is not int or not 1 <= max_actions <= 100:
        raise ValueError("bounded action count required")
    seen = set()
    performed = []
    for _ in range(max_actions):
        view = refresh()
        if view.get("status") != "PROPOSED_ONLY":
            return {"status": "BLOCKED_VIEW", "performed": performed}
        ready = view["candidates"]
        if not ready:
            return {"status": "NO_READY_NODES", "performed": performed}
        node = ready[0]
        if node in seen:
            return {"status": "NO_VERIFIED_PROGRESS", "performed": performed}
        seen.add(node)
        before = view["journal_sha256"]
        outcome = execute(node, before)
        performed.append({"node_id": node, "status": outcome.get("status", "UNKNOWN")})
        if outcome.get("status") not in {"RECORDED", "HOST_REPLY_REQUIRES_STAGING_AND_REVIEW"}:
            return {"status": "RECONCILIATION_REQUIRED", "performed": performed}
        after = refresh()
        if after.get("journal_sha256") == before or node in after.get("candidates", []):
            return {"status": "NO_VERIFIED_PROGRESS", "performed": performed}
    return {"status": "ACTION_BUDGET_REACHED", "performed": performed}


def cross_host_review(original, target, *, authority):
    """Produce a transfer candidate only. A distributed fenced coordinator
    and original native terminal proof remain external requirements."""
    keys = ("task_id", "case_id", "resource_domain", "operation_id", "job_id",
            "deadline_at_unix", "case_started_at_unix", "input_sha256")
    if any(k not in original or original[k] is None or original[k] == "" for k in keys):
        raise ValueError("original identity incomplete")
    if any(target.get(k) != original[k] for k in keys):
        raise ValueError("transfer changes original identity or budget")
    start, deadline = original["case_started_at_unix"], original["deadline_at_unix"]
    if (type(start) not in (float, int) or type(deadline) not in (float, int)
            or not math.isfinite(start) or not math.isfinite(deadline)
            or not 0 < deadline - start <= 14400):
        raise ValueError("invalid case clock")
    require_verified(authority, "round10_original_native_observation", original)
    require_verified(authority, "round10_target_host_observation", target)
    if original.get("native_stop_verified") is not True or original.get("resource_released") is not True:
        return {"status": "BLOCKED_ORIGINAL_UNRESOLVED", "authorized": False}
    return {"status": "CANDIDATE_DISTRIBUTED_FENCING_REQUIRED", "authorized": False}


def verified_trace(events, *, root, index, authority, plan):
    """Authenticate retained event projections, then apply existing linkage checks.
    Cross-thread links remain subject to the separate reviewed handoff contract.
    """
    require_authority(plan, index, authority)
    events = list(events)
    for event in events:
        if event.get("event") not in {"artifact_observed", "consumer_disposition"}:
            raise ValueError("unmapped trace event")
        if event.get("task_id") != plan["task_id"]:
            raise ValueError("wrong task")
        receipt = load_receipt(root, index, event["source_receipt_id"])
        require_verified(authority, "round10_actual_trace_event", receipt)
        if event["event"] == "artifact_observed":
            actual = hashlib.sha256(load_retained_bytes(root, index, event["artifact_id"])).hexdigest()
            if actual != event["artifact_sha256"]:
                raise ValueError("trace artifact bytes differ")
    result = replay_consumption(events, root, index)
    result["trusted_event_verifier_passed"] = bool(events)
    return result

"""Conditional scientific planning for the existing case controller.

The case policy is a scientific planning choice, never a resource grant.
No native calls, new case clocks, simulated user approval or strict downgrade.
"""
import math
from .review_authority import content_digest
from .native_first import UA_CONTRACT

KINDS = {"paper_parameter", "paper_geometry", "paper_material", "paper_boundary", "paper_model_choice"}
UA_KINDS = KINDS | {"paper_initial_condition", "paper_mesh", "paper_solver_setting", "paper_postprocessing_setting"}
ORIGINS = {"digitized_estimate", "derived", "library", "documented_default", "assumption", "inferred", "fitted"}
TASKS = {"solve", "physics_binding", "material_assignment", "geometry", "model_build", "calibration"}
UA_TASKS = TASKS | {"mesh", "solver_configuration", "postprocessing"}
UA_CATEGORICAL_KINDS = {"paper_model_choice", "paper_mesh", "paper_solver_setting",
                        "paper_postprocessing_setting"}
FIELDS = {"quantity_id", "value", "unit", "origin", "range", "basis", "constraints",
          "evidence_refs", "falsifier", "calibration_refs", "validation_refs"}


def interaction_mode(spec):
    if "ua_contract" not in spec:
        return None
    if (spec["ua_contract"] != UA_CONTRACT
            or spec.get("interaction_mode") not in ("AI_ONLY", "HUMAN_PARTICIPATES")
            or spec.get("execution_profile") != "STRICT_MULTI_AGENT"
            or spec.get("review_requirement") != "INDEPENDENT_REQUIRED"):
        raise ValueError("explicit UA strict contract and interaction mode required")
    return spec["interaction_mode"]


def enabled(spec):
    mode = interaction_mode(spec)
    p = spec.get("exploration_policy")
    if mode == "AI_ONLY" and p is None:
        raise ValueError("AI_ONLY requires the actual scoped conditional-exploration policy")
    if p is None:
        return False
    if (not isinstance(p, dict) or set(p) != {"mode", "authorization_ref", "max_candidates"}
            or p["mode"] != "UNATTENDED_CONDITIONAL"
            or not isinstance(p["authorization_ref"], str) or not p["authorization_ref"].strip()
            or type(p["max_candidates"]) is not int or not 1 <= p["max_candidates"] <= 100):
        raise ValueError("explicit scoped conditional-exploration policy required")
    return True


def scientific_gap(item, spec=None):
    mode = interaction_mode(spec or {})
    if mode == "HUMAN_PARTICIPATES":
        return False
    if mode == "AI_ONLY":
        # A generic scientific-input request is not external authority.
        # Explicit mandatory decisions and non-scientific dependencies remain.
        return (item.get("kind") in UA_KINDS
                and item.get("mandatory_human_decision") is not True)
    return item.get("kind") in KINDS and item.get("requires_user") is not True


def _number(v):
    return type(v) in (int, float) and math.isfinite(v)


def validate_candidate(spec, assignments):
    if not enabled(spec):
        raise ValueError("conditional exploration not selected in original case policy")
    gaps = {m.get("quantity_id") or m["description"]: m for m in spec.get("missing_information", [])
            if not m.get("resolved") and scientific_gap(m, spec)}
    if not isinstance(assignments, list) or not assignments or len(assignments) > len(gaps):
        raise ValueError("bounded candidate assignments to actual scientific gaps required")
    seen = set()
    for a in assignments:
        if not isinstance(a, dict) or set(a) != FIELDS:
            raise ValueError("candidate requires provenance, bounds, physics basis and falsifier")
        q = a["quantity_id"]
        if q not in gaps or q in seen or a["origin"] not in ORIGINS:
            raise ValueError("cannot overwrite known facts, non-scientific gaps, or duplicate quantities")
        seen.add(q)
        if (not isinstance(a["unit"], str) or not a["unit"].strip()
                or not all(isinstance(a[k], str) and a[k].strip() for k in ("basis", "falsifier"))
                or not isinstance(a["constraints"], list) or not a["constraints"]
                or not all(isinstance(x, str) and x.strip() for x in a["constraints"])):
            raise ValueError("candidate must state units, physical constraints, basis and falsifier")
        expected_unit = gaps[q].get("unit")
        if expected_unit is not None and expected_unit != a["unit"]:
            raise ValueError("candidate units differ from declared quantity")
        bounds = a["range"]
        if _number(a["value"]):
            if (not isinstance(bounds, list) or len(bounds) != 2 or not all(_number(x) for x in bounds)
                    or not bounds[0] <= a["value"] <= bounds[1]):
                raise ValueError("finite physical hypothesis range required")
        else:
            categorical = (UA_CATEGORICAL_KINDS if interaction_mode(spec) == "AI_ONLY"
                           else {"paper_model_choice"})
            if (gaps[q].get("kind") not in categorical or not isinstance(a["value"], str)
                    or not a["value"].strip() or not isinstance(bounds, list)
                    or not all(isinstance(x, str) and x.strip() for x in bounds)
                    or a["value"] not in bounds):
                raise ValueError("explicit categorical alternatives or numeric range required")
            if interaction_mode(spec) == "AI_ONLY" and (len(bounds) < 2 or len(set(bounds)) != len(bounds)):
                raise ValueError("distinct categorical alternatives required for UA hypothesis")
        for k in ("evidence_refs", "calibration_refs", "validation_refs"):
            if not isinstance(a[k], list) or not all(isinstance(x, str) and x.strip() for x in a[k]):
                raise ValueError("explicit reference lists required")
        if not a["evidence_refs"]:
            raise ValueError("retain source/derivation/assumption evidence, not a bare guessed value")
        if interaction_mode(spec) == "AI_ONLY" and gaps[q].get("evidence_status") == "CONFLICTING":
            refs = gaps[q].get("conflict_refs")
            if (not isinstance(refs, list) or len(refs) < 2
                    or not all(isinstance(x, str) and x.strip() for x in refs)
                    or len(set(refs)) != len(refs)
                    or not set(refs).issubset(a["evidence_refs"])):
                raise ValueError("retain every distinct original conflicting source in candidate evidence")
        if a["origin"] == "fitted" and not a["calibration_refs"]:
            raise ValueError("fitted parameter requires original calibration data identity")
        if set(a["calibration_refs"]) & set(a["validation_refs"]):
            raise ValueError("calibration evidence cannot be reused as independent validation")
    ordered = sorted(assignments, key=lambda a:a["quantity_id"])
    return {"candidate_id": "hyp-" + content_digest(ordered)[:32],
            "assignments": ordered, "scientific_status": "CONDITIONAL",
            "native_execution_authorized": False}


def admission(spec, task, candidate):
    if not enabled(spec):
        return None
    assigned = {a["quantity_id"] for a in (candidate or {}).get("assignments", [])}
    blocked, conditional = [], []
    for m in spec.get("missing_information", []):
        if m.get("resolved") or task not in (m.get("affects") or []):
            continue
        q = m.get("quantity_id") or m["description"]
        tasks = UA_TASKS if interaction_mode(spec) == "AI_ONLY" else TASKS
        if scientific_gap(m, spec) and q in assigned and task in tasks:
            conditional.append(q)
        else:
            blocked.append({"task":task,"reason":m["description"],"quantity_id":q,
                            "next_action":"A01/A02/A03/A09 construct bounded candidate" if scientific_gap(m, spec)
                                          else "resolve original mandatory dependency"})
    return {"success":not blocked,"status":"BLOCKED" if blocked else "CONDITIONAL_READY" if conditional else "PASS",
            "task":task,"blockers":blocked,"conditional_quantities":conditional,
            "candidate_id":(candidate or {}).get("candidate_id"),"native_execution_authorized":False}

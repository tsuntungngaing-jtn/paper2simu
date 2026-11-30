"""Direct MPh saved-solution evaluation on a separately enrolled idle client.

No MCP, new client, solve, save, or process stop. MPh may create temporary
evaluation features in the in-memory model; never attach to production here.
"""
from pathlib import Path
import math
import re
import numpy as np

from .fluent_native_provider import _checked_file, _bound_read
from .review_authority import ReviewAuthority, require_verified, content_digest
from .native_first import digest

TAG = re.compile(r"[A-Za-z][A-Za-z0-9_]{0,127}")


def _one(nodes, tag):
    found = [node for node in nodes if node.tag() == tag]
    if len(found) != 1:
        raise ValueError("exact unique native tag required")
    return found[0]


def read_saved_scalar(client, *, model_path, manifest, expression, unit, dataset_tag,
                      solution_tag, inner, outer, authority, observe_client):
    """Evaluate one scalar at explicitly chosen saved-solution indices.

    The trusted host supplies the actual dedicated MPh client and an
    independently verified observation. No JSON flag can grant access.
    """
    if not isinstance(authority, ReviewAuthority) or not callable(observe_client):
        raise PermissionError("independent authority and client observer required")
    if not isinstance(manifest, dict) or set(manifest) != {"mph_sha256","solver_version","solver_build"}:
        raise ValueError("exact reviewed MPH identity required")
    if not all(isinstance(manifest[k], str) and manifest[k].strip() for k in ("solver_version","solver_build")):
        raise ValueError("reviewed version and build required")
    if not all(isinstance(t,str) and TAG.fullmatch(t) for t in (dataset_tag,solution_tag)):
        raise ValueError("explicit native dataset and solution tags required")
    if not all(type(i) is int and i >= 1 for i in (inner,outer)):
        raise ValueError("explicit one-based inner and outer indices required")
    if not all(isinstance(s,str) and s.strip() and len(s)<=1024 for s in (expression,unit)):
        raise ValueError("explicit reviewed expression and unit required")
    path = _checked_file(model_path, ".mph", manifest["mph_sha256"])
    if client.standalone is not True or client.version != manifest["solver_version"] or client.models():
        raise PermissionError("matching dedicated empty standalone client required")
    before = observe_client(client)
    if (not isinstance(before,dict) or before.get("isolated") is not True
            or before.get("solver_build") != manifest["solver_build"]
            or not isinstance(before.get("session_id"),str) or not before["session_id"]):
        raise PermissionError("verified isolated native session required")
    require_verified(authority,"native_first_comsol_session",before)
    request = {"manifest":manifest,"model_path":str(path),"expression":expression,"unit":unit,
               "dataset_tag":dataset_tag,"solution_tag":solution_tag,"inner":inner,"outer":outer,
               "session_sha256":content_digest(before)}
    require_verified(authority,"native_first_comsol_saved_read",request)
    with path.open("rb") as stream:
        _bound_read(stream,manifest["mph_sha256"])
        model = client.load(path)
        try:
            dataset = _one(model/"datasets",dataset_tag)
            solution = _one(model/"solutions",solution_tag)
            props = dataset.properties()
            key = "solution" if "solution" in props else "data" if "data" in props else None
            if key is None or dataset.property(key) != solution_tag or solution.java.isEmpty():
                raise ValueError("dataset is not bound to the requested nonempty solution")
            value = np.asarray(model.evaluate(expression,unit=unit,dataset=dataset,inner=[inner],outer=outer))
            if value.size != 1 or value.dtype.kind not in "fiu":
                raise ValueError("expected a single real scalar, not a field or sweep")
            scalar = float(value.item())
            if not math.isfinite(scalar):
                raise ValueError("nonfinite saved result")
        finally:
            client.remove(model)
        _bound_read(stream,manifest["mph_sha256"])
    with path.open("rb") as stream:
        _bound_read(stream,manifest["mph_sha256"])
    after = observe_client(client)
    if after != before or client.models():
        raise ValueError("native session changed or model cleanup failed")
    require_verified(authority,"native_first_comsol_session",after)
    receipt = {"request":request,"value":scalar,"after_sha256":content_digest(after)}
    require_verified(authority,"native_first_comsol_saved_readback",receipt)
    return {"provider":"comsol_saved_solution","status":"READ_ONLY_OBSERVED",
            "receipt":receipt,"value":scalar,"unit_requested":unit,
            "solver_iterations_requested":0,"solve_invoked":False,"mcp_used":False,
            "native_execution_authorized":False,"scientific_status":"NOT_RUN"}

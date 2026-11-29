"""Version-agnostic method admission. Tool discovery is not method proof.

Operator-pinned evidence is local deployment configuration, not a user tool
argument. No solver version (including the historical 6.4 fixture) is granted
implicitly. Native tests and operator approval remain external.
"""
import hashlib
import json
import os
from pathlib import Path
import re

HEX = re.compile(r"[0-9a-f]{64}\Z")
GEOMETRY_METHODS = frozenset(("accept_geometry","validate_selection","bind_selection","perturb","import_cad"))

def capability_policy(binding, method, evidence=None):
    result = {"status":"BLOCKED", "capability_status":"UNKNOWN",
              "method":method, "actual_version":binding.get("solver_build"),
              "native_execution_authorized":False}
    keys = ("solver_family","solver_build","instance_id","provider_id","provider_build","execution_mode")
    if (binding.get("solver_family") not in {"comsol","fluent"}
            or any(not isinstance(binding.get(k),str) or not binding[k].strip() for k in keys)):
        return dict(result, reason="INCOMPLETE_LIVE_BINDING")
    if not isinstance(evidence,dict):
        return dict(result, reason="METHOD_EVIDENCE_REQUIRED")
    if evidence.get("binding") != binding:
        return dict(result, reason="INSTALLATION_OR_PROVIDER_DRIFT")
    methods = evidence.get("methods")
    record = methods.get(method) if isinstance(methods,dict) else None
    if not isinstance(record,dict):
        return dict(result, reason="METHOD_EVIDENCE_REQUIRED")
    state = record.get("state")
    if state == "UNSUPPORTED":
        return dict(result, capability_status=state, reason="METHOD_UNSUPPORTED")
    if (state != "SUPPORTED" or not isinstance(record.get("manual"),str)
            or not record["manual"].strip()
            or not all(isinstance(record.get(k),str) and HEX.fullmatch(record[k])
                       for k in ("manual_sha256","native_probe_sha256","readback_sha256"))
            or record.get("native_probe") != "PASS" or record.get("readback") != "PASS"):
        return dict(result, reason="METHOD_EVIDENCE_INCOMPLETE")
    return dict(result, status="PASS", capability_status="SUPPORTED",
                reason=None, manual=record["manual"],
                evidence_sha256=hashlib.sha256(json.dumps(evidence,sort_keys=True,separators=(",",":")).encode()).hexdigest())

def load_pinned_evidence():
    path, digest = os.getenv("PAPER2SIMU_CAPABILITY_MANIFEST"), os.getenv("PAPER2SIMU_CAPABILITY_SHA256")
    if not path or not digest or not HEX.fullmatch(digest):
        return None
    p = Path(path)
    if not p.is_absolute():
        raise ValueError("absolute operator capability manifest required")
    data = p.read_bytes()
    if hashlib.sha256(data).hexdigest() != digest:
        raise ValueError("operator capability manifest changed")
    evidence = json.loads(data)
    if not isinstance(evidence,dict):
        raise ValueError("capability manifest must be an object")
    return evidence

def geometry_version_policy(version, method=None, *, binding=None, evidence=None):
    """Compatibility entry point; version labels alone never permit operations."""
    live = dict(binding or {})
    live["solver_build"] = str(version)
    if method not in GEOMETRY_METHODS or live.get("solver_family") != "comsol":
        return {"status":"BLOCKED","capability_status":"UNKNOWN",
                "version_status":"METHOD_EVIDENCE_REQUIRED","actual_version":str(version)}
    result = capability_policy(live,method,evidence)
    result["version_status"] = result["capability_status"]
    return result

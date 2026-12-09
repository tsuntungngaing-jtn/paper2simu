"""Concrete local administrator authority for BASELINE_SINGLE_WRITER.

This is not a generic verifier or an MCP tool. The Windows administrator runs
the fixed launcher with an ACL-protected, explicitly approved task policy.
A trusted local administrator and the pinned launcher/worker are the trust
boundary; no claim of same-account OS isolation or third-party approval.
"""
import hashlib
import json
import os
from pathlib import Path
import socket
import sys
import time

from .native_first import digest
from .review_authority import ReviewAuthority, content_digest

from .pc10_policy_contract import (BASELINE, MODE, PREPARATION, POLICY_FIELDS,
    FIXTURE_SCHEMA, PRODUCTION_FIELDS, OPTIONAL_POLICY_FIELDS, fixture_only,
    fixture_grant_digest, validate_policy)
from .pc10_host_primitives import (sha_file, source_digest, require, canonical,
    ElevationRequired, windows_admin, windows_identity, protected,
    read_ref as _read_protected_ref)


def deployment_identity():
    import importlib.metadata
    from uncertainty import sensitivity,parameter_belief
    from . import pc10_research,orchestrator
    modules={}
    for m in (pc10_research,orchestrator,sensitivity,parameter_belief):
        path=Path(m.__file__).resolve(strict=True)
        modules[m.__name__]={"path":str(path),"sha256":sha_file(path)}
    python=Path(sys.executable).resolve(strict=True)
    try:
        dist=importlib.metadata.distribution("paper2simu")
        package={"version":dist.version,"location":str(dist.locate_file(""))}
    except importlib.metadata.PackageNotFoundError:
        package={"version":"NOT_INSTALLED_METADATA","location":None}
    return {"python":str(python),"python_sha256":sha_file(python),
            "source_sha256":source_digest(),"loaded_modules":modules,"distribution":package,
            "production_mcp_registration":"NOT_OBSERVED"}


def read_ref(ref, sid):
    return _read_protected_ref(ref, sid, protect=protected)


class LocalPolicy:
    def __init__(self, path, *, observation_only=False):
        self.identity = windows_admin()
        self.sid = self.identity["sid"]
        self.path = protected(path, self.sid)
        protected(self.path.parent, self.sid)
        raw = self.path.read_bytes()
        self.sha = hashlib.sha256(raw).hexdigest()
        self.data = validate_policy(json.loads(raw))
        p = self.data
        require(p["administrator_sid"] == self.sid and p["host"].casefold() == socket.gethostname().casefold(),
                "policy does not belong to actual local administrator and host")
        self.audit = protected(p["audit_dir"], self.sid)
        self.roots = [canonical(x) for x in p["roots"]]
        require(self.audit.is_dir(), "existing private evidence directory required")
        private_paths = [self.path, self.audit, canonical(p["coordination_db"], False)]
        if not fixture_only(p):
            private_paths.append(canonical(p["production_clock"], False))
        for path in private_paths:
            require(not any(path.is_relative_to(root) for root in self.roots),
                    "private host state must be outside all writable output roots")
            protected(path if path.is_dir() else path.parent, self.sid)
        self.python = canonical(p["worker_python"])
        require(Path(sys.executable).resolve(strict=True) == self.python
                and sha_file(self.python) == p["worker_python_sha256"] and source_digest() == p["source_sha256"],
                "worker interpreter or loaded source fingerprint differs")
        # This is a real administrator resource disposition, not a proof
        # derived from an empty queue. It binds retained actual evidence.
        receipt = read_ref(p["resource_receipt"], self.sid)
        require(receipt.get("resource_id") == p["resource_id"]
                and receipt.get("host", "").casefold() == p["host"].casefold()
                and receipt.get("administrator_sid") == self.sid
                and set(receipt.get("roots", [])) == set(p["roots"])
                and receipt.get("disposition") == "EXCLUSIVE_ADMITTED"
                and isinstance(receipt.get("observations"), list) and receipt["observations"],
                "actual resource/license/other-entry disposition missing")
        if fixture_only(p):
            from .pc10_enrollment import verify_fixture_binding
            verify_fixture_binding(p, receipt, self.sid)
        self.receipt = receipt
        if p.get("window_authorization") is not None:
            from .pc10_enrollment import read_window
            read_window(p,p["window_authorization"],self.sid)
        if "research" in p:
            root = protected(p["research"]["controller_root"], self.sid)
            require(root.is_dir() and not any(root.is_relative_to(r) for r in self.roots),
                    "existing private single-writer case directory outside native output roots required")
        if observation_only:
            self.check_integrity()
        else:
            self.recheck()

    def check_integrity(self):
        p = self.data
        require(sha_file(self.path) == self.sha, "policy changed; stop and retain original evidence")
        ref = p["resource_receipt"]
        require(sha_file(protected(ref["path"], self.sid)) == ref["sha256"],
                "actual resource receipt changed")
        for ref in self.receipt["observations"]:
            # Retain actual original observation bytes; do not turn a bare
            # allow boolean or a search result into resource proof.
            path = protected(ref["path"], self.sid)
            require(digest(ref["sha256"]) and sha_file(path) == ref["sha256"], "resource observation drift")
        if p.get("window_authorization") is not None:
            window_ref=p["window_authorization"]
            require(sha_file(protected(window_ref["path"],self.sid))==window_ref["sha256"],
                    "actual window authorization changed")

    def recheck(self):
        self.check_integrity()
        p = self.data
        require(os.getenv("PAPER2SIMU_REQUIRE_A04_GATE") != "1", "strict runtime cannot use baseline")
        require(p["authorization_expires_ns"] is None or time.time_ns() < p["authorization_expires_ns"],
                "actual task authorization expired")
        # The administrator must maintain exclusion for uncoordinated clients;
        # a port probe is an additional negative control, not a licence test.
        for port in self.receipt.get("excluded_local_ports", []):
            require(type(port) is int and 0 < port < 65536, "invalid excluded endpoint")
            with socket.socket() as s:
                s.settimeout(.15)
                require(s.connect_ex(("127.0.0.1", port)) != 0,
                        "uncoordinated excluded endpoint still listening: " + str(port))

    def _window_attachment(self, previous):
        # Exact registered-policy hash prevents attachment reuse across grants.
        return self.audit / ("window-" + self.sha + "-" + str(previous) + ".json")

    def effective_submission_window_ns(self):
        """Validate the contiguous administrator-approved renewal chain.

        The immutable policy and original receipt remain unchanged. Historical
        renewal records are checked even after their own expiry. A damaged
        attachment blocks new submission rather than silently extending it.
        """
        from .pc10_enrollment import read_window
        p = self.data
        expiry = p["submission_window_expires_ns"]
        if fixture_only(p):
            return expiry
        protected(self.audit, self.sid)
        while True:
            path = self._window_attachment(expiry)
            if not path.exists() and not path.is_symlink():
                return expiry
            record = json.loads(protected(path, self.sid).read_bytes())
            require(isinstance(record, dict) and set(record) ==
                    {"policy_sha256", "previous_expires_ns", "window"}
                    and record["policy_sha256"] == self.sha
                    and record["previous_expires_ns"] == expiry,
                    "attached window does not bind original registered policy")
            receipt = read_window(p, record["window"], self.sid,
                                  previous=expiry, require_current=False)
            expiry = receipt["expires_ns"]

    def check_submission(self, rows):
        self.recheck()
        p = self.data
        require(time.time_ns() < self.effective_submission_window_ns(), "SUBMISSION_WINDOW_EXPIRED")
        count = p["historical_submission_count"] + sum(
            r["job_id"] not in p["counted_job_ids"] and r["kind"] in
            {"shared_job", "isolated", "native_solve", "native_fixture"} for r in rows)
        require(p["max_submissions"] is None or count < p["max_submissions"],
                "TOTAL_SUBMISSION_LIMIT_REACHED")
        return count

    def authority(self, contract):
        # Historical clock reads check retained exact event receipts, not
        # whether a past operation's authorization has since expired.
        def verify(kind, payload):
            if kind == "native_clock_initialize":
                return payload == contract
            if kind == "native_clock_event":
                if payload.get("contract_sha256") != contract["contract_sha256"]:
                    return False
                path = self.audit / ("clock-" + content_digest(payload) + ".json")
                try:
                    row = json.loads(protected(path, self.sid).read_bytes())
                    event = payload["event"]
                    observation = row.get("observation")
                    if "elapsed_mono_ns" in event:
                        from .persistent_native_clock import observed_duration
                        if (not isinstance(observation, dict) or payload["phase"] != "end"
                                or type(event["elapsed_mono_ns"]) is not int
                                or observed_duration(observation) != event["elapsed_mono_ns"]):
                            return False
                    if "call_start_ns" in event and not (
                            payload["phase"] == "end" and isinstance(observation, dict)
                            and observation.get("phase") == "call_return"
                            and type(event["call_start_ns"]) is int
                            and type(observation.get("call_start_ns")) is int
                            and event["call_start_ns"] == observation["call_start_ns"]
                            and event["at_ns"] == observation.get("call_end_ns")):
                        return False
                    return (row.get("kind") == kind and row.get("payload") == payload
                            and row.get("host", {}).get("sid") == self.sid
                            and content_digest(row.get("observation")) == payload["event"]["evidence_sha256"])
                except (OSError, ValueError):
                    return False
            return False
        return ReviewAuthority(contract["contract_sha256"], self.sha, verify)

    def clock_receipt(self, contract, phase, event, observation):
        payload = dict(contract_sha256=contract["contract_sha256"], phase=phase, event=event)
        path = self.audit / ("clock-" + content_digest(payload) + ".json")
        durable(path, dict(kind="native_clock_event", payload=payload, observation=observation,
                           host=self.identity, recorded_ns=time.time_ns()))


def durable(path, obj):
    """Create and fsync exact evidence; never overwrite an existing record."""
    with Path(path).open("x", encoding="utf-8", newline="\n") as f:
        json.dump(obj, f, ensure_ascii=False, sort_keys=True, allow_nan=False)
        f.write("\n")
        f.flush()
        os.fsync(f.fileno())

def attach_window(policy, receipt_path):
    """Publish one actual management authorization; no solver or ledger writes."""
    me = windows_admin()
    require(me["sid"] == policy.sid == policy.data["administrator_sid"],
            "original approving administrator required")
    require(not fixture_only(policy.data), "independent fixture grant cannot be renewed here")
    policy.recheck()
    previous = policy.effective_submission_window_ns()
    path = protected(receipt_path, policy.sid)
    ref = {"path": str(path), "sha256": sha_file(path)}
    from .pc10_enrollment import read_window
    receipt = read_window(policy.data, ref, policy.sid, previous=previous)
    target = policy._window_attachment(previous)
    protected(target.parent, policy.sid)
    record = {"policy_sha256": policy.sha, "previous_expires_ns": previous, "window": ref}
    # Stage in the same protected directory and publish without overwriting.
    from uuid import uuid4
    stage = target.with_name(".window-" + uuid4().hex + ".json")
    try:
        durable(stage, record)
        os.link(stage, target)
    finally:
        if stage.exists():
            stage.unlink()
    require(policy.effective_submission_window_ns() >= receipt["expires_ns"],
            "attached window could not be read back")
    return {"status": "WINDOW_AUTHORIZATION_ATTACHED", "policy_sha256": policy.sha,
            "previous_expires_ns": previous, "submission_window_expires_ns": receipt["expires_ns"],
            "native_execution_authorized": False, "native_execution": "NOT_RUN"}


def register_policy(request, target):
    """Actual administrator's explicit approval of exact local request.

    Only an existing protected private directory is used. No unrelated
    ACL changes, no credential creation, no overwritten grant.
    """
    me = windows_admin()
    p = validate_policy(json.loads(canonical(request).read_bytes()))
    from .pc10_enrollment import verify_registration_binding
    verify_registration_binding(p,me["sid"])
    require(p["administrator_sid"] == me["sid"]
            and p["host"].casefold() == socket.gethostname().casefold(),
            "request does not bind actual approving administrator/host")
    target = canonical(target, False)
    protected(target.parent, me["sid"])
    require(not target.exists(), "protected policy already exists; never overwrite an approval")
    # A real admin explicitly invoking this command is the local authority.
    # Retained actual resource observations and all source/clock bindings
    # are still independently checked by LocalPolicy and the resource guard.
    # Validate the complete ACL/source/resource/authorization policy on a
    # private staged file before publishing the exact approved bytes.
    # A failed registration must not strand a permanently invalid policy.
    from uuid import uuid4
    stage=target.with_name(".registration-"+uuid4().hex+".json")
    try:
        durable(stage,p)
        accepted=LocalPolicy(stage)
        require(time.time_ns()<p["submission_window_expires_ns"],"SUBMISSION_WINDOW_EXPIRED")
        # No replace: create exact new target only. Windows hardlink uses the
        # same private protected volume; remove staging before readback.
        os.link(stage,target)
    finally:
        if stage.exists():
            stage.unlink()
    accepted = LocalPolicy(target)
    return {"status": "LOCAL_POLICY_REGISTERED", "policy": str(target),
            "policy_sha256": accepted.sha, "administrator": me,
            "resource_id": p["resource_id"], "native_execution": "NOT_RUN"}

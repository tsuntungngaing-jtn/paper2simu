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

BASELINE = "BASELINE_SINGLE_WRITER"
MODE = "UNATTENDED"
PREPARATION = {"model_path", "mph_sha256", "study_tag", "output_root",
               "result_path", "version", "cores", "progress_path"}
POLICY_FIELDS = {"schema", "host", "administrator_sid", "execution_profile", "execution_mode",
                 "strict_required", "review_requirement", "human_hold", "independent_veto",
                 "resource_id", "executor_id", "endpoint_id", "coordination_db", "enrollment",
                 "roots", "output_root", "resource_receipt", "reconciliation_trust", "legacy_migration",
                 "worker_python", "worker_python_sha256", "source_sha256", "audit_dir",
                 "authorization_expires_ns", "submission_window_expires_ns", "max_submissions",
                 "historical_submission_count", "counted_job_ids", "production_clock",
                 "clock_enrollment", "clock_contract", "fixtures", "production", "phase_review"}


FIXTURE_SCHEMA = "pc10-independent-fixtures/1"
PRODUCTION_FIELDS = {"production_clock", "clock_enrollment", "clock_contract", "production", "phase_review"}


def fixture_only(policy):
    return policy.get("schema") == FIXTURE_SCHEMA


def fixture_grant_digest(p):
    """Bind the exact test grant without a circular digest of the resource receipt."""
    return content_digest({key: value for key, value in p.items() if key != "resource_receipt"})


OPTIONAL_POLICY_FIELDS = {"research", "window_authorization"}


def sha_file(path):
    h = hashlib.sha256()
    with Path(path).open("rb") as f:
        for block in iter(lambda: f.read(1024 * 1024), b""):
            h.update(block)
    return h.hexdigest()


def source_digest():
    h = hashlib.sha256()
    for p in sorted(Path(__file__).resolve().parent.glob("*.py")):
        h.update(p.name.encode() + b"\0" + p.read_bytes() + b"\0")
    # The actual loaded candidate planner is part of the native scope.
    # Fingerprint the imported module bytes, not a neighboring checkout.
    from uncertainty import sensitivity, parameter_belief
    for module in (sensitivity,parameter_belief):
        h.update(module.__name__.encode()+b"\0"+Path(module.__file__).read_bytes()+b"\0")
    return h.hexdigest()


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


def require(ok, message):
    if not ok:
        raise PermissionError(message)


def canonical(path, exists=True):
    from .a04_signed_build import _canonical_directory
    p = Path(path)
    require(p.is_absolute() and p.resolve(strict=exists) == p, "canonical absolute path required")
    _canonical_directory(p if p.is_dir() else p.parent)
    if p.exists() and not p.is_dir():
        require(p.is_file() and p.stat().st_nlink == 1
                and not getattr(p.lstat(), "st_file_attributes", 0) & 0x400,
                "regular single-link protected file required")
    return p


class ElevationRequired(PermissionError):
    """The current process cannot perform protected local registration."""


def windows_admin():
    require(os.name == "nt", "actual Windows administrator process required")
    import win32api, win32con, win32security
    from .a04_windows_peer import local_process_identity
    token = win32security.OpenProcessToken(win32api.GetCurrentProcess(), win32con.TOKEN_QUERY)
    try:
        sid = win32security.CreateWellKnownSid(win32security.WinBuiltinAdministratorsSid, None)
        if not (win32security.CheckTokenMembership(None, sid)
                and win32security.GetTokenInformation(token, win32security.TokenElevation)):
            raise ElevationRequired("run the approved local entry from an elevated administrator process")
    finally:
        token.Close()
    return local_process_identity(os.getpid())


def windows_identity():
    """Observe the actual current process, without granting native authority."""
    require(os.name == "nt", "actual Windows process required")
    import win32api, win32con, win32security
    from .a04_windows_peer import local_process_identity
    token = win32security.OpenProcessToken(win32api.GetCurrentProcess(), win32con.TOKEN_QUERY)
    try:
        elevated = bool(win32security.GetTokenInformation(token, win32security.TokenElevation))
        admin_sid = win32security.CreateWellKnownSid(win32security.WinBuiltinAdministratorsSid, None)
        administrator = bool(elevated and win32security.CheckTokenMembership(None, admin_sid))
    finally:
        token.Close()
    return dict(local_process_identity(os.getpid()), elevated=elevated, administrator=administrator)


def protected(path, sid):
    """Reject untrusted write ACEs on the existing private file/directory."""
    import win32security
    p = canonical(path)
    sd = win32security.GetNamedSecurityInfo(str(p), win32security.SE_FILE_OBJECT,
        win32security.OWNER_SECURITY_INFORMATION | win32security.DACL_SECURITY_INFORMATION)
    allowed = {sid, "S-1-5-18", "S-1-5-32-544"}
    require(win32security.ConvertSidToStringSid(sd.GetSecurityDescriptorOwner()) in allowed,
            "untrusted protected-state owner: " + str(p))
    dacl = sd.GetSecurityDescriptorDacl()
    require(dacl is not None, "null DACL denied")
    # FILE_WRITE_DATA/APPEND/EA/ATTRIBUTES/DELETE_CHILD, DELETE, WRITE_DAC,
    # WRITE_OWNER, GENERIC_WRITE/ALL. Ordinary read/synchronize is not write.
    write_mask = 0x00000156 | 0x000D0000 | 0x50000000
    for i in range(dacl.GetAceCount()):
        ace = dacl.GetAce(i)
        kind, _flags = ace[0]
        require(kind in (0, 1) and len(ace) == 3, "unsupported protected-state ACL")
        if kind == 0 and ace[1] & write_mask:
            require(win32security.ConvertSidToStringSid(ace[2]) in allowed,
                    "untrusted write permission on " + str(p))
    return p


def task_lifetime(p, receipt):
    """Interpret an explicitly issued lifetime in the existing protected receipt.

    No missing, old or expired window becomes a standing grant by inference.
    This helper consumes authenticated receipt data; it does not issue authority.
    """
    scope = receipt.get("current_admission") if isinstance(receipt, dict) else None
    explicit = isinstance(scope, dict) and "authorization_expires_ns" in scope
    if not explicit:
        require(p.get("submission_window_expires_ns") is not None,
                "separate window absent without actual task lifetime disposition")
        return False
    contract = p.get("clock_contract")
    binding = receipt.get("enrollment_binding")
    expiry = scope["authorization_expires_ns"]
    require(not fixture_only(p) and scope.get("schema") == "current-resource-admission/task/1"
            and isinstance(contract, dict) and isinstance(binding, dict)
            and contract.get("case_id") and binding.get("case_id") == contract["case_id"]
            and binding.get("clock_contract_sha256") == content_digest(contract)
            and scope.get("resource_id") == p.get("resource_id")
            and isinstance(scope.get("host"), str) and isinstance(p.get("host"), str)
            and scope["host"].casefold() == p["host"].casefold()
            and isinstance(scope.get("roots"), list) and isinstance(p.get("roots"), list)
            and set(scope["roots"]) == set(p["roots"])
            and "authorization_expires_ns" in p
            and (expiry is None or type(expiry) is int and expiry > 0)
            and type(expiry) is type(p["authorization_expires_ns"])
            and expiry == p["authorization_expires_ns"]
            and "submission_window_expires_ns" in p
            and p["submission_window_expires_ns"] is None
            and p.get("window_authorization") is None,
            "actual task lifetime disposition conflicts with original scope or expiry")
    return True


def valid_fixture_plan(fixtures, *, require_both):
    """Validate plan shape, not authority. The protected grant still binds its exact contents."""
    if not isinstance(fixtures, list) or not fixtures:
        return False
    if not all(isinstance(f, dict) and f.get("mode") in ("normal", "stop")
               for f in fixtures):
        return False
    return not require_both or {f["mode"] for f in fixtures} == {"normal", "stop"}


def validate_policy(p):
    require(isinstance(p, dict), "exact local task policy required")
    standalone = fixture_only(p)
    required = POLICY_FIELDS - PRODUCTION_FIELDS if standalone else POLICY_FIELDS
    optional = set() if standalone else OPTIONAL_POLICY_FIELDS
    require(required <= set(p) <= required | optional
            and p["schema"] in {"pc10-native-policy/1", FIXTURE_SCHEMA},
            "exact local task policy required")
    require(p["execution_profile"] == BASELINE and p["execution_mode"] == MODE
            and p["strict_required"] is False and p["review_requirement"] == "ADVISORY"
            and p["human_hold"] is False and p["independent_veto"] is False,
            "this entry requires an explicitly approved advisory baseline; preserve strict or mandatory review")
    require(p["enrollment"] in {"FIRST", "RESTORE"} and (standalone or p["clock_enrollment"] in {"FIRST", "RESTORE"}),
            "explicit first enrollment or restore required")
    require(all(isinstance(p[k], str) and p[k].strip() for k in
        ("host", "administrator_sid", "resource_id", "executor_id", "endpoint_id")),
        "actual host, administrator and resource identities required")
    require(type(p["legacy_migration"]) is bool
            and (not p["legacy_migration"] or p["reconciliation_trust"] is not None),
            "legacy migration requires existing trust")
    require((type(p["submission_window_expires_ns"]) is int and p["submission_window_expires_ns"] > 0
             or not standalone and p["submission_window_expires_ns"] is None)
            and (p["authorization_expires_ns"] is None or
                 type(p["authorization_expires_ns"]) is int and p["authorization_expires_ns"] > 0),
            "actual operational expiry required; no invented appointment")
    require((p["max_submissions"] is None or type(p["max_submissions"]) is int and p["max_submissions"] > 0)
            and type(p["historical_submission_count"]) is int and p["historical_submission_count"] >= 0
            and isinstance(p["counted_job_ids"], list)
            and len(set(p["counted_job_ids"])) == len(p["counted_job_ids"])
            and len(p["counted_job_ids"]) <= p["historical_submission_count"],
            "preserve original operational submission count/limit")
    require(digest(p["worker_python_sha256"]) and digest(p["source_sha256"]), "actual pinned worker and source required")
    require(isinstance(p["roots"], list) and p["roots"] and len(set(p["roots"])) == len(p["roots"])
            and p["output_root"] in p["roots"], "exact complete participating roots required")
    if not standalone:
        cc = p["clock_contract"]
        require(isinstance(cc, dict) and set(cc) == {"case_id", "budget_seconds", "contract_sha256", "history"}
                and cc["budget_seconds"] == 14400 and digest(cc["contract_sha256"])
                and isinstance(cc["history"], list), "original P044 cumulative native-time contract required")
    require(valid_fixture_plan(p["fixtures"], require_both=not standalone),
            "nonempty normal/stop fixture plan required; production phase evidence needs both modes")
    ops = p["fixtures"] if standalone else [*p["fixtures"], p["production"]]
    require(len({o["operation_id"] for o in ops}) == len(ops) and len({o["run_id"] for o in ops}) == len(ops),
            "distinct immutable operation/run IDs required")
    for o in ops:
        require(set(o) == {"mode", "operation_id", "run_id", "case_id", "preparation", "cap_seconds", "stop_seconds"}
                and all(isinstance(o[k], str) and 0 < len(o[k]) <= 128
                        and all(c.isalnum() or c in "_-:" for c in o[k])
                        for k in ("operation_id", "run_id", "case_id")),
                "exact bounded operation identifiers required")
        require(type(o["cap_seconds"]) is int and 0 < o["cap_seconds"] <= 86400,
                "bounded independent outer safety cap required")
        pr = o["preparation"]
        require(isinstance(pr, dict) and set(pr) == PREPARATION and digest(pr["mph_sha256"])
                and pr["output_root"] == p["output_root"], "exact approved model preparation required")
        if o["mode"] == "stop":
            require(type(o["stop_seconds"]) is int and 0 < o["stop_seconds"] < o["cap_seconds"],
                    "shorter independent stop budget required")
        else:
            require(o["stop_seconds"] is None, "unexpected stop fixture duration")
    require(all(f["case_id"].startswith("fixture:") and f["cap_seconds"] <= 1800
                for f in p["fixtures"]), "separate bounded fixture cases required")
    if standalone:
        require(type(p["authorization_expires_ns"]) is int
                and p["authorization_expires_ns"] > 0,
                "independent test authorization must expire")
    else:
        prod = p["production"]
        require(prod["mode"] == "production" and prod["case_id"] == cc["case_id"]
                and all(f["case_id"] != cc["case_id"]
                        and f["preparation"]["mph_sha256"] != prod["preparation"]["mph_sha256"]
                        for f in p["fixtures"]), "separate test cases/models/budgets required")
    require(len({o["preparation"]["result_path"] for o in ops}) == len(ops)
            and len({o["preparation"]["progress_path"] for o in ops}) == len(ops),
            "fresh distinct result and progress paths required")
    if "research" in p:
        from .pc10_research import planned_trials
        require(isinstance(p["research"],dict), "explicit research scope required")
        trials = planned_trials(p)
        generated = [x["operation"] for x in trials]
        require(len({o["operation_id"] for o in ops+generated}) == len(ops+generated)
                and len({o["run_id"] for o in ops+generated}) == len(ops+generated)
                and all(len({o["preparation"][k] for o in ops+generated}) == len(ops+generated)
                        for k in ("result_path","progress_path")), "candidate identities and output paths must be unique")
    return p


def read_ref(ref, sid):
    require(isinstance(ref, dict) and set(ref) == {"path", "sha256"} and digest(ref["sha256"]),
            "actual retained evidence reference required")
    path = protected(ref["path"], sid)
    raw = path.read_bytes()
    require(hashlib.sha256(raw).hexdigest() == ref["sha256"], "retained evidence hash mismatch")
    return json.loads(raw)


def approved_phase_method(p, receipt, sid):
    """Optional, explicitly pre-reviewed method; never infer from fixture success.

    The existing protected administrator receipt selects the independent method
    evidence. Its frozen scientific/technical interpretation must cover the
    exact original contract and execution method. This is not a new resource
    grant or an automatic claim of numerical equivalence.
    """
    ref = receipt.get("phase_method_review")
    if ref is None:
        return None
    require(not fixture_only(p), "fixture grant cannot qualify production")
    review = read_ref(ref, sid)
    fields = {"schema", "method", "decision", "contract_sha256", "production_mph_sha256",
              "source_sha256", "worker_python_sha256", "fixture_plan_sha256", "vendor_build",
              "production_solver_tag", "reviewer", "phase_observations"}
    if "research" in p:
        fields.add("research_sha256")
    require(isinstance(review, dict) and set(review) == fields
            and review["schema"] == "pc10-approved-phase-method/1"
            and review["method"] == "COMSOL_RUNALL_CALL"
            and review["decision"] == "ORIGINAL_CONTRACT_METHOD_APPROVED_FOR_QUALIFICATION"
            and review["contract_sha256"] == p["clock_contract"]["contract_sha256"]
            and review["production_mph_sha256"] == p["production"]["preparation"]["mph_sha256"]
            and review["source_sha256"] == p["source_sha256"]
            and review["worker_python_sha256"] == p["worker_python_sha256"]
            and review["fixture_plan_sha256"] == content_digest(p["fixtures"])
            and ("research" not in p or review["research_sha256"] == content_digest(p["research"]))
            and all(isinstance(review[k], str) and review[k].strip()
                    for k in ("vendor_build", "production_solver_tag", "reviewer"))
            and isinstance(review["phase_observations"], list) and review["phase_observations"],
            "actual independently reviewed phase method does not cover original task")
    for item in review["phase_observations"]:
        require(isinstance(item, dict) and set(item) == {"path", "sha256"}
                and digest(item["sha256"]), "actual method evidence reference required")
        path = protected(item["path"], sid)
        require(path.stat().st_size > 0 and sha_file(path) == item["sha256"],
                "original approved method evidence changed")
    return review


class DeploymentMismatch(RuntimeError):
    """The approved execution path cannot run with the observed deployment."""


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
        # The immutable policy retains historical deployment pins. Read-only
        # history inspection does not depend on being able to launch that
        # interpreter or on the currently installed source matching those pins.
        self.observation_only = observation_only
        self.python = Path(sys.executable).resolve(strict=True)
        self.deployment = {"status": "UNVERIFIED",
                           "expected_python": p["worker_python"],
                           "expected_python_sha256": p["worker_python_sha256"],
                           "expected_source_sha256": p["source_sha256"],
                           "actual_python": str(self.python)}
        try:
            self.deployment.update(actual_python_sha256=sha_file(self.python),
                                   actual_source_sha256=source_digest())
            expected = canonical(p["worker_python"])
            matches = (expected == self.python
                       and self.deployment["actual_python_sha256"] == p["worker_python_sha256"]
                       and self.deployment["actual_source_sha256"] == p["source_sha256"])
            self.deployment["status"] = "MATCH" if matches else "TECHNICAL_DEPLOYMENT_MISMATCH"
        except (OSError, ValueError, PermissionError) as exc:
            self.deployment.update(status="TECHNICAL_DEPLOYMENT_UNAVAILABLE", detail=str(exc))
        if not observation_only:
            self.check_deployment()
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
        task_lifetime(p, receipt)
        if not observation_only:
            approved_phase_method(p, receipt, self.sid)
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

    def check_deployment(self):
        if getattr(self, "deployment", {}).get("status", "MATCH") != "MATCH":
            raise DeploymentMismatch("worker interpreter or loaded source fingerprint differs; "
                                     "technical deployment mismatch, not a new resource authorization")

    def recheck(self):
        self.check_integrity()
        # An observation handle may inspect current admission, but cannot
        # launch or reserve through open_domain/run even when pins match.
        # check_submission remains usable for read-only diagnostics.
        self.check_deployment()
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
        if task_lifetime(p, getattr(self, "receipt", {})):
            return p["authorization_expires_ns"]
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

    def check_submission_window(self):
        expiry = self.effective_submission_window_ns()
        require(expiry is None or time.time_ns() < expiry, "SUBMISSION_WINDOW_EXPIRED")

    def check_submission(self, rows):
        self.recheck()
        p = self.data
        self.check_submission_window()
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
    require(not task_lifetime(policy.data, getattr(policy, "receipt", {})),
            "task lifetime has no separate window to renew")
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
        accepted.check_submission_window()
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

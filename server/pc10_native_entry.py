"""Actual local Windows native entry for the approved saved-model baseline.

Usage: python -I -m server.pc10_native_entry run --policy <protected JSON>
No generic Gateway or model-controlled verifier. First native tests are not
gated on their own future capability result. The production case is not
charged for these tests. Numerical phase equivalence is NOT inferred from
runAll or process exit. Strict/mandatory-review tasks are not downgraded.
"""
import argparse
import json
from pathlib import Path
from types import SimpleNamespace
from threading import Event, Lock, Thread, Timer
import time

from . import shared_guard
from .coordination import Coordinator, ResourceBusy, initialize
from .native_solve_accounting import NS
from .persistent_native_clock import PersistentNativeClock
from .pc10_comsol_host import OwnedComsolWorker
from .pc10_native_policy import (LocalPolicy, canonical, durable, protected, read_ref,
                                 require, sha_file, source_digest, windows_admin, register_policy, fixture_only, fixture_grant_digest,
                                 task_lifetime, DeploymentMismatch, approved_phase_method)
from .review_authority import content_digest


def bind_identity(policy, name, path, binding, *, read_only=False):
    pin = policy.audit / name
    st = path.stat()
    actual = dict(binding, path=str(path), device=st.st_dev, inode=st.st_ino)
    if pin.exists():
        require(json.loads(protected(pin, policy.sid).read_bytes()) == actual,
                "original protected " + name + " identity changed")
    else:
        require(not read_only, "original protected identity pin unavailable; diagnostic does not create it")
        durable(pin, actual)
    return actual


def open_domain(policy, *, read_only=False):
    p = policy.data
    path = canonical(p["coordination_db"], False)
    if read_only:
        policy.check_integrity()
    else:
        require(not getattr(policy, "observation_only", False), "observation-only policy cannot open a writable domain")
        policy.recheck()
    if not path.exists():
        require(not read_only, "original Coordinator unavailable; diagnostic does not initialize it")
        require(p["enrollment"] == "FIRST" and not (policy.audit / "domain.json").exists()
                and not any(policy.audit.glob("run-*")),
                "original Coordinator unavailable; no replacement")
        initialize(path, p["resource_id"], roots=policy.roots)
    protected(path, policy.sid)
    c = Coordinator(path, p["resource_id"], read_only=read_only)
    require(set(c.roots()) == set(policy.roots), "actual original resource roots differ")
    bind_identity(policy, "domain.json", c.path,
                  {"resource_id": c.resource_id, "roots": sorted(str(x) for x in c.roots())},
                  read_only=read_only)
    # Domain identity is not write admission. Check history only for a
    # concrete operation inside its original Coordinator reservation.
    runtime = SimpleNamespace(reconciliation_trust=p["reconciliation_trust"],
                              legacy_isolated_migration=p["legacy_migration"])
    if runtime.reconciliation_trust:
        protected(runtime.reconciliation_trust, policy.sid)
    def check(roots, rows, operation_id):
        require(set(roots) == set(policy.roots), "resource membership changed")
        from .current_resource_admission import current_records
        current = current_records(policy, roots, operation_id)
        shared_guard.admit_history(runtime, c, roots, rows, operation_id,
                                   current_records=None if current is None else current["records"])
        return None if current is None else {
            "observation": current["observation"],
            "records": [dict(v, path=str(k)) for k, v in current["records"].items()],
            "historical_disposition_changed": False}
    return c, check


class RunAudit:
    """Actual private per-operation, append-only diagnostic and call clock."""
    def __init__(self, root, operation, host, policy_sha):
        self.folder = root / ("run-" + content_digest(operation))
        self.folder.mkdir(exist_ok=False)
        self.seq = 0
        self.lock = Lock()
        self.host = host
        self.policy_sha = policy_sha

    def record(self, kind, payload):
        with self.lock:
            self.seq += 1
            event = dict(kind=kind, payload=payload, host=self.host, policy_sha256=self.policy_sha,
                         observed_ns=time.time_ns(), observed_mono_ns=time.perf_counter_ns())
            path = self.folder / ("%06d.json" % self.seq)
            durable(path, event)
            return dict(path=str(path), sha256=sha_file(path))


def scope_for(policy, op):
    p = policy.data
    expiry = time.time_ns() + op["cap_seconds"] * NS
    if p["authorization_expires_ns"] is not None:
        expiry = min(expiry, p["authorization_expires_ns"])
    return dict(resource_id=p["resource_id"], case_id=op["case_id"],
        operation_id=op["operation_id"], solver="comsol", route="comsol_java_mph", operation="solve",
        model_sha256=op["preparation"]["mph_sha256"], output_root=p["output_root"],
        actor_id=p["executor_id"], session_id=str(policy.identity["pid"]),
        plan_sha256=fixture_grant_digest(p) if fixture_only(p) else p["clock_contract"]["contract_sha256"], expires_ns=expiry, endpoint_id=p["endpoint_id"])


def open_clock(policy, c):
    p = policy.data
    st = c.path.stat()
    contract = dict(p["clock_contract"], resource_id=p["resource_id"],
        coordinator_identity=content_digest(dict(path=str(c.path), device=st.st_dev,
                                                inode=st.st_ino, resource_id=c.resource_id)))
    path = canonical(p["production_clock"], False)
    authority = policy.authority(contract)
    clock = PersistentNativeClock(path, authority)
    require(c.case(contract["case_id"]) is None, "legacy wall-clock case cannot be rebound")
    if not path.exists():
        require(p["clock_enrollment"] == "FIRST" and not (policy.audit / "production-clock.json").exists()
                and not any(r["request"].get("case_id") == contract["case_id"] for r in c.inspect()),
                "original production clock unavailable; no reset")
        clock.initialize(contract)
    protected(path, policy.sid)
    loaded, _ = clock.attempt(p["production"]["operation_id"])
    require(loaded == contract, "original immutable case clock contract differs")
    bind_identity(policy, "production-clock.json", path,
                  {"contract_sha256": content_digest(contract), "resource_id": c.resource_id})
    return clock, contract


def prior_fixture(policy, c, op):
    row = c.get(operation_id=op["operation_id"])
    if row is None:
        return None
    if fixture_only(policy.data):
        require(row["request"].get("policy_sha256") == policy.sha,
                "retained fixture belongs to a different grant")
    path = policy.audit / ("run-" + content_digest(op["operation_id"])) / "summary.json"
    require(row["released"] and path.is_file(), "original fixture unresolved; reconcile, never relaunch")
    result = json.loads(protected(path, policy.sid).read_bytes())
    require(result.get("job_id") == row["job_id"] and result.get("operation_id") == op["operation_id"]
            and result.get("native_run_id") == op["run_id"] and result.get("mode") == op["mode"]
            and result.get("operation") == op
            and result.get("resource_id") == c.resource_id
            and result.get("coordinator_identity") == json.loads((policy.audit / "domain.json").read_bytes())
            and result.get("preparation") == op["preparation"]
            and result.get("worker_python_sha256") == policy.data["worker_python_sha256"]
            and result.get("source_sha256") == policy.data["source_sha256"]
            and result.get("status") == "OBSERVATION_COMPLETE",
            "retained fixture result is not applicable")
    for ref in result["evidence"]:
        require(sha_file(protected(ref["path"], policy.sid)) == ref["sha256"], "fixture observation drift")
    for ref in result["artifacts"]:
        require(sha_file(canonical(ref["path"])) == ref["sha256"], "fixture artifact drift")
    return result


def phase_reference(policy):
    """Retained review can arrive after first fixture run, without editing the
    immutable approved policy or starting a new domain/clock.
    """
    original=policy.data["phase_review"]
    path=policy.audit/"attached-phase-review.json"
    if not path.exists():
        return original
    require(original is None,"cannot override original phase reference")
    record=json.loads(protected(path,policy.sid).read_bytes())
    require(set(record)=={"policy_sha256","resource_id","case_id","review"}
            and record["policy_sha256"]==policy.sha
            and record["resource_id"]==policy.data["resource_id"]
            and record["case_id"]==policy.data["clock_contract"]["case_id"],
            "attached review does not bind original registered policy")
    return record["review"]


def production_phase_review(policy, results, *, supplied_ref=None):
    """Consume an actual retained, independently reviewed phase classification.

    This entry measures the COMSOL native invocation. The frozen scientific
    contract must authorize that precise interval, including the observed
    internal preparation and interruption semantics. The first test never
    emits this review or a VERIFIED capability by itself.
    """
    ref = phase_reference(policy) if supplied_ref is None else supplied_ref
    if ref is None:
        return None
    review = read_ref(ref, policy.sid)
    return validate_phase_review(policy, results, review)


def validate_phase_review(policy, results, review):
    expected = [content_digest(r) for r in results]
    if "research" in policy.data:
        require(review.get("research_sha256") == content_digest(policy.data["research"]),
                "actual phase review must cover approved bounded parameter research scope")
    require(review.get("method") == "COMSOL_RUNALL_CALL"
            and review.get("decision") == "ORIGINAL_CONTRACT_PHASE_VERIFIED"
            and review.get("contract_sha256") == policy.data["clock_contract"]["contract_sha256"]
            and review.get("production_mph_sha256") == policy.data["production"]["preparation"]["mph_sha256"]
            and review.get("source_sha256") == policy.data["source_sha256"]
            and review.get("worker_python_sha256") == policy.data["worker_python_sha256"]
            and review.get("fixture_digests") == expected
            and review.get("vendor_build") and review.get("production_solver_tag")
            and all(r.get("prepared") and r["prepared"].get("vendor_build") == review["vendor_build"]
                    and r["prepared"].get("comsol_version") == policy.data["production"]["preparation"]["version"]
                    for r in results)
            and review.get("reviewer") and review.get("phase_observations"),
            "actual installed-method phase evidence/review does not match frozen contract")
    for item in review["phase_observations"]:
        require(sha_file(protected(item["path"], policy.sid)) == item["sha256"],
                "native phase observation changed")
    return review


def qualify_preapproved_phase(policy, c, results):
    """Re-use a genuine pre-reviewed method plus fresh retained observations.

    An administrator's original protected receipt must explicitly reference
    independent method evidence. The actual vendor interpretation is not
    inferred from runAll/exit or substituted by a test. The trusted native
    host deterministically verifies the qualification observations and
    records their derived decision in the existing operation audit.
    """
    method = approved_phase_method(policy.data, getattr(policy, "receipt", {}), policy.sid)
    if method is None:
        return None
    require(len(results) == len(policy.data["fixtures"])
            and {r.get("mode") for r in results} == {"normal", "stop"},
            "both approved phase observation modes required")
    observations = list(method["phase_observations"])
    for result in results:
        op = result["operation"]
        require(op in policy.data["fixtures"] and prior_fixture(policy, c, op) == result,
                "qualification requires exact original fixture evidence")
        row = c.get(operation_id=op["operation_id"])
        terminal = result.get("terminal") or {}
        require(row and row["released"] and row["request"].get("policy_sha256") == policy.sha
                and result.get("resource_released") is True
                and (row.get("proof") or {}).get("evidence") == terminal
                and terminal.get("active_processes") == 0
                and type(result.get("call_window_ns")) is int and result["call_window_ns"] > 0,
                "original fixture ownership, clock or release not established")
        settlements = []
        for ref in result["evidence"]:
            event = read_ref(ref, policy.sid)
            require(event.get("policy_sha256") == policy.sha,
                    "original qualification evidence belongs to another policy")
            if event.get("kind") == "call_clock_settlement":
                settlements.append((ref, event["payload"]))
        require(len(settlements) == 1, "exact original call settlement required")
        ref, settlement = settlements[0]
        require(settlement.get("basis") == "CALL_BOUNDARY_OBSERVATION"
                and settlement.get("armed") and settlement.get("started")
                and settlement.get("terminal") == terminal
                and settlement.get("call_window_ns") == result["call_window_ns"],
                "original phase boundary evidence differs")
        if op["mode"] == "normal":
            saved = result.get("saved") or {}
            require(terminal.get("exit_code") == 0 and not result.get("error")
                    and settlement.get("returned") and saved.get("reopened_nonempty") is True
                    and any(a["path"] == saved.get("result_path")
                            and a["sha256"] == saved.get("result_sha256") for a in result["artifacts"]),
                    "normal method qualification lacks completed reopened result")
        else:
            require(terminal.get("exit_code") == 124 and not settlement.get("returned")
                    and (settlement.get("stop") or {}).get("reason") == "SOLVE_BUDGET"
                    and (result.get("stop") or {}).get("reason") == "SOLVE_BUDGET",
                    "stop method qualification lacks original controlled cutoff")
        observations.append(ref)
    review = {k: v for k, v in method.items() if k not in {"schema", "fixture_plan_sha256"}}
    review.update(decision="ORIGINAL_CONTRACT_PHASE_VERIFIED",
                  fixture_digests=[content_digest(r) for r in results],
                  phase_observations=observations,
                  qualification_basis="PREAPPROVED_METHOD_AND_ORIGINAL_FIXTURE_OBSERVATIONS",
                  method_review=getattr(policy, "receipt")["phase_method_review"])
    return validate_phase_review(policy, results, review)


def _observe_busy_worker(expected):
    from .a04_windows_peer import local_process_identity
    return local_process_identity(expected["pid"])


def wait_for_known_claim(policy, c):
    """Wait for a proven live cooperating native claim, never release it.

    Unknown/unobserved, expired or differently owned claims still require
    original recovery evidence. The Coordinator remains the sole allocator.
    No native clock time is charged to the waiting operation.
    """
    policy.recheck()
    policy.check_submission_window()
    active = [row for row in c.inspect() if not row["released"]]
    if not active:
        return None
    require(len(active) == 1, "resource ownership is ambiguous; retain original claims")
    row = active[0]
    details = row.get("details") or {}
    expected = details.get("worker") if isinstance(details, dict) else None
    scope = row["request"].get("scope") or {}
    require(row["kind"] in {"native_fixture", "native_solve"}
            and row["state"] in {"reserved", "launching", "running", "stopping"}
            and isinstance(scope, dict) and scope.get("resource_id") == c.resource_id
            and type(scope.get("expires_ns")) is int and time.time_ns() < scope["expires_ns"],
            "unreleased resource claim has no verified live local owner; recover original claim")
    # A cooperating reservation may be observed before the Worker identity
    # is published, or after its stopping transition. Wait only for a bounded
    # observed transition/release. Never infer release or renew a claim.
    if row["state"] in {"reserved", "launching"} or (row["state"] == "stopping" and expected is None):
        for _ in range(10):
            policy.recheck()
            policy.check_submission_window()
            time.sleep(.2)
            latest = c.get(job_id=row["job_id"])
            require(latest is not None, "original claim disappeared")
            if latest["released"] or latest["state"] != row["state"] or latest.get("details") != row.get("details"):
                return row["job_id"]
        raise PermissionError("original native transition not confirmed; recover original claim")
    require(isinstance(expected, dict) and set(expected) == {"pid", "birth_ns", "sid"}
            and type(expected["pid"]) is int and expected["pid"] > 0
            and type(expected["birth_ns"]) is int and expected["birth_ns"] > 0
            and expected["sid"] == policy.sid,
            "unreleased resource claim has no verified live local owner; recover original claim")
    try:
        actual = _observe_busy_worker(expected)
    except Exception:
        actual = None
    if actual != expected:
        # A normal exit may race the release transaction. Give the already
        # observed claim a short settlement opportunity, never infer release.
        for _ in range(10):
            policy.recheck()
            policy.check_submission_window()
            if c.get(job_id=row["job_id"])["released"]:
                return row["job_id"]
            time.sleep(.2)
        raise PermissionError("original native process not confirmed live or released; recover original claim")
    time.sleep(.2)
    return row["job_id"]


def run_one(policy, c, history_check, op, *, clock=None, contract=None, phase_review=None,
            worker_factory=OwnedComsolWorker):
    require(not getattr(policy, "observation_only", False), "observation-only policy cannot run native operations")
    p = policy.data
    production = op["mode"] == "production"
    if fixture_only(p) or not production:
        require(op in p["fixtures"] and op["mode"] in {"normal", "stop"},
                "operation outside approved fixture scope")
    require(production == (clock is not None and contract is not None and phase_review is not None),
            "wrong independent clock domain or missing production phase review")
    if production:
        if "research" in p:
            from .pc10_research import planned_trials
            require(any(t["operation"] == op for t in planned_trials(p)),
                    "operation outside original approved candidate scope")
        else:
            require(op == p["production"], "operation outside original approved production scope")
        state = clock.status()
        require(state["can_reserve"] and state["remaining_settled_ns"] > 0, "original native clock not admissible")
        remaining = state["remaining_settled_ns"]
    else:
        previous = prior_fixture(policy, c, op)
        if previous is not None:
            return previous
        remaining = (op["stop_seconds"] or op["cap_seconds"]) * NS
    prep = op["preparation"]
    require(sha_file(canonical(prep["model_path"])) == prep["mph_sha256"], "verified input MPH changed")
    for key in ("result_path", "progress_path"):
        path = canonical(prep[key], False)
        require(path.is_relative_to(Path(p["output_root"])) and not path.exists(), "fresh scoped output required")
    audit_path = policy.audit / ("run-" + content_digest(op["operation_id"]))
    require(not audit_path.exists(), "original operation evidence already exists; reconcile")
    refs = []
    def record(kind, data):
        ref = audit.record(kind, data)
        refs.append(ref)
        return ref
    current_observation = {}
    def admit(roots, rows):
        observation = history_check(roots, rows, op["operation_id"])
        if observation is not None:
            current_observation.update(observation)
        policy.check_submission(rows)
        if production:
            for j in rows:
                q = j["request"]
                if q.get("case_id") == op["case_id"] or q.get("task_case_id") == op["case_id"]:
                    require(j["kind"] == "native_solve" and q.get("clock_path") == p["production_clock"],
                            "incompatible prior case/clock binding")
    waited = set()
    while True:
        # Re-observe budget and create the operation cap only at each actual
        # reservation attempt; queue wait does not renew a task deadline.
        if production:
            state = clock.status()
            require(state["can_reserve"] and state["remaining_settled_ns"] > 0,
                    "original native clock not admissible")
            remaining = state["remaining_settled_ns"]
        scope = scope_for(policy, op)
        require(scope["expires_ns"] > time.time_ns(), "no current grant time")
        request = dict(scope=scope, case_id=op["case_id"], output_root=p["output_root"],
                       native_run_id=op["run_id"], clock_path=p["production_clock"] if production else str(audit_path),
                       policy_sha256=policy.sha, preparation=prep, mode=op["mode"])
        if production and phase_review.get("qualification_basis"):
            request["phase_review_sha256"] = content_digest(phase_review)
        try:
            row = c.reserve(op["operation_id"], request, p["executor_id"],
                            "native_solve" if production else "native_fixture", check_history=admit)
            break
        except ResourceBusy:
            claim_id = wait_for_known_claim(policy, c)
            if claim_id is not None:
                waited.add(claim_id)
    require(not row["existing"], "original operation already reserved; no duplicate")
    audit = RunAudit(policy.audit, op["operation_id"], policy.identity, policy.sha)
    record("reservation", row)
    if production and phase_review.get("qualification_basis"):
        record("phase_qualification", phase_review)
    if waited:
        record("resource_wait", {"original_claim_ids": sorted(waited)})
    if current_observation:
        record("current_resource_admission", current_observation)
    worker = worker_factory(python=policy.python, scope=scope, row=row, run_id=op["run_id"],
                            preparation=prep, recheck=policy.recheck)
    stop_lock = Lock()
    finished = Event()
    solve_timer = None
    stop_errors = []
    stop_state = {}
    armed = {}
    started_event = {}
    returned_event = {}
    outer_deadline = time.perf_counter_ns() + max(0, scope["expires_ns"] - time.time_ns())
    def terminate(reason):
        with stop_lock:
            if not stop_state:
                stop_state.update(reason=reason, requested_ns=time.time_ns(), requested_mono_ns=time.perf_counter_ns())
            try:
                if worker.controller is not None and worker.job.active():
                    worker.controller.owned_stop(row["job_id"], op["run_id"])
            except Exception as exc:
                stop_errors.append(repr(exc))
                # Keep the resource unresolved and retry only the original
                # owned handle. Never search/kill processes by name.
    def solve_deadline():
        if not returned_event:
            terminate("SOLVE_BUDGET")
    def watchdog():
        # The actual deadline Timers do not depend on this policy/disk
        # observer, nor on the agent, journal or a remote approval callback.
        while not finished.is_set():
            try:
                policy.recheck()
            except Exception as exc:
                stop_errors.append(repr(exc))
                terminate("POLICY_OR_RESOURCE_CHANGED")
            if stop_state:
                terminate(stop_state["reason"])
            finished.wait(.2)
    def verify_launch():
        policy.recheck()
        require(not stop_state and time.perf_counter_ns() < outer_deadline, "owned operation stopped/expired")
        actual = c.get(job_id=row["job_id"])
        require(actual and not actual["released"] and actual["owner"] == row["owner"],
                "original claim lost")
        if current_observation:
            from .current_resource_admission import current_records
            live = current_records(policy, policy.roots, op["operation_id"], idle=False)
            record("current_resource_recheck", live["observation"])
    worker.recheck = verify_launch
    def clock_event(phase, event, observation):
        if production:
            policy.clock_receipt(contract, phase, event, observation)
            return clock.append(phase, event)
    def native_event(at, proof):
        return dict(operation_id=op["operation_id"], native_run_id=op["run_id"],
                    at_ns=at, evidence_sha256=content_digest(proof))
    if production:
        grant = content_digest(request)
        event = dict(native_event(time.time_ns(), row), provider=scope["route"],
                     claim_id=row["job_id"], owner=row["owner"], resource_id=c.resource_id,
                     case_id=op["case_id"], grant_sha256=grant)
        clock_event("reserve", event, row)
    watch = Thread(target=watchdog, daemon=True, name="owned-native-policy-observer")
    outer_timer = Timer(max(0, outer_deadline - time.perf_counter_ns()) / NS,
                        lambda: terminate("OUTER_CAP_OR_AUTHORIZATION"))
    outer_timer.daemon = True
    outer_timer.start()
    watch.start()
    error = None
    proof = None
    saved = None
    prepared = None
    exit_mono = None
    try:
        c.transition(row["job_id"], row["owner"], "launching")
        identity = worker.launch()
        record("owned_worker", identity)
        hello = worker.hello(record)
        require(hello.get("source_sha256") == p["source_sha256"]
                and Path(hello.get("python", "")) == policy.python,
                "actual worker source/interpreter differs before native preparation")
        c.transition(row["job_id"], row["owner"], "running", details={"worker": identity})
        prepared = worker.prepare_held(record)
        if "parameter_updates" in prep:
            require(prepared.get("parameter_readback") == prep["parameter_updates"],
                    "native candidate parameters not actually read back")
        if production:
            require(prepared.get("vendor_build") == phase_review["vendor_build"]
                    and prepared.get("solver_tag") == phase_review["production_solver_tag"]
                    and prepared.get("comsol_version") == prep["version"],
                    "actual production solver/build differs from phase review")
        verify_launch()
        def arm(ready):
            nonlocal solve_timer
            require(not armed and not stop_state, "duplicate/expired barrier")
            now = time.perf_counter_ns()
            # Before the release message, arm an independent conservative
            # stop boundary. Never extend it using a later worker timestamp.
            data = dict(ready=ready, armed_ns=time.time_ns(), armed_mono_ns=now,
                        deadline_mono_ns=min(outer_deadline, now + remaining))
            record("watchdog_armed_before_release", data)
            armed.update(data)
            solve_timer = Timer(max(0, armed["deadline_mono_ns"] - time.perf_counter_ns()) / NS,
                                solve_deadline)
            solve_timer.daemon = True
            solve_timer.start()
            require(time.perf_counter_ns() < armed["deadline_mono_ns"] and not stop_state,
                    "budget expired before solver release")
        def started(obs):
            require(armed and not started_event, "unexpected start without barrier")
            started_event.update(obs)
            clock_event("start", native_event(obs["at_ns"], obs), obs)
        def returned(obs):
            require(started_event and not returned_event, "unbound return")
            if solve_timer is not None:
                solve_timer.cancel()
            if production:
                require(type(obs.get("call_start_ns")) is int
                        and started_event["at_ns"] <= obs["call_start_ns"] <= obs["call_end_ns"],
                        "native call interval outside observed boundaries")
                event = dict(native_event(obs["call_end_ns"], obs), call_start_ns=obs["call_start_ns"])
                from .persistent_native_clock import observed_duration
                event["elapsed_mono_ns"] = observed_duration(obs)
                clock_event("end", event, obs)
            returned_event.update(obs)
        worker.solve_once(arm=arm, started=started, returned=returned, record=record)
        if op["mode"] == "stop":
            raise RuntimeError("fixture returned before forced stop; deadline NOT_VERIFIED")
        require(not stop_state, "owned stop requested during call")
        saved = worker.save_and_close(record)
        target = Path(prep["result_path"])
        require(isinstance(saved, dict) and saved.get("reopened_nonempty") is True
                and saved.get("result_path") == str(target)
                and target.is_file() and target.stat().st_size > 0
                and saved.get("result_sha256") == sha_file(target),
                "saved solution reopen or original output digest unverified")
    except BaseException as exc:
        # Preserve the causal source frames before cleanup changes the active
        # exception. No locals, credentials, source-file contents or new
        # permission are collected. The original summary retains this error.
        from traceback import extract_tb
        frames = extract_tb(exc.__traceback__)
        error = {"type": type(exc).__name__, "message": str(exc)[:8192],
                 "frames": [{"file": frame.filename, "line": frame.lineno,
                             "function": frame.name} for frame in frames[-64:]]}
        record("error", error)
        terminate("EXECUTION_ERROR")
    finally:
        try:
            if worker.job is not None:
                if error is not None:
                    terminate("EXECUTION_ERROR")
                until = time.monotonic() + 10
                while worker.job.active() and time.monotonic() < until:
                    time.sleep(.01)
                if worker.job.active():
                    terminate("EXIT_UNCONFIRMED")
                    raise RuntimeError("owned process exit not confirmed")
                proof = worker.controller.verify_terminal(scope, row, op["run_id"])
                exit_mono = time.perf_counter_ns()
                record("owned_terminal", dict(proof, exit_observed_mono_ns=exit_mono))
        finally:
            finished.set()
            outer_timer.cancel()
            outer_timer.join()
            if solve_timer is not None:
                solve_timer.cancel()
                solve_timer.join()
            # Do not let the policy observer touch handles after closure.
            watch.join()
            worker.close()
    artifacts = []
    for key in ("progress_path", "result_path"):
        path = Path(prep[key])
        if path.is_file():
            artifacts.append({"path": str(path), "sha256": sha_file(path)})
    elapsed = None
    if armed:
        end_mono = returned_event.get("call_end_mono_ns") if returned_event else exit_mono
        require(type(end_mono) is int, "owned call-end/exit observation unavailable")
        elapsed = max(0, end_mono - armed["armed_mono_ns"])
    # This is a persisted independent call-window measurement (upper bound
    # on forced exit), not a replacement for the original numerical clock.
    record("call_clock_settlement", dict(armed=armed, started=started_event, returned=returned_event,
                stop=stop_state, stop_errors=stop_errors, terminal=proof, call_window_ns=elapsed,
                basis="CALL_BOUNDARY_OBSERVATION"))
    complete = bool(proof and started_event and armed and (
        (op["mode"] == "normal" and not error and saved and saved.get("reopened_nonempty") is True and proof["exit_code"] == 0)
        or (op["mode"] == "stop" and stop_state.get("reason") == "SOLVE_BUDGET"
            and not returned_event and proof["exit_code"] == 124)
        or (production and returned_event and proof["exit_code"] == 0 and saved and not error)))
    released = False
    if proof:
        actual = c.get(job_id=row["job_id"])
        if production:
            # Never use a process exit timestamp as an invented phase end.
            # Even a failed call with a real end can be settled and released.
            if started_event and returned_event:
                clock_event("terminal", native_event(proof["exit_observed_ns"], proof), proof)
                c.release(row["job_id"], row["owner"], {"native_stopped": True, "evidence": proof})
                released = True
        elif actual["state"] in ("running", "stopping"):
            c.release(row["job_id"], row["owner"], {"native_stopped": True, "evidence": proof})
            released = True
    result = dict(mode=op["mode"], operation=op, resource_id=c.resource_id,
                  coordinator_identity=json.loads((policy.audit / "domain.json").read_bytes()),
                  operation_id=op["operation_id"], native_run_id=op["run_id"],
                  job_id=row["job_id"], preparation=prep, worker_python_sha256=p["worker_python_sha256"],
                  source_sha256=p["source_sha256"], status="OBSERVATION_COMPLETE" if complete else "BLOCKED_OR_FAILED",
                  native_phase_verified=False, scientific_status="NOT_EVALUATED",
                  prepared=prepared, saved=saved, terminal=proof, error=error, stop=stop_state,
                  stop_errors=stop_errors,
                  call_window_ns=elapsed, resource_released=released, evidence=refs, artifacts=artifacts)
    if production:
        result["case_clock"] = clock.status()
    durable(audit.folder / "summary.json", result)
    return result


def attach_phase_review(policy, review_path):
    """Attach actual retained phase classification to the original policy.
    No native submission, new clock or synthesized review.
    """
    require(not fixture_only(policy.data), "fixture grant cannot attach production review")
    policy.recheck()
    require(policy.data["phase_review"] is None,"original phase reference already set")
    path=protected(review_path,policy.sid)
    ref={"path":str(path),"sha256":sha_file(path)}
    target=policy.audit/"attached-phase-review.json"
    record={"policy_sha256":policy.sha,"resource_id":policy.data["resource_id"],
            "case_id":policy.data["clock_contract"]["case_id"],"review":ref}
    # Never initialize a missing domain merely to attach a later review.
    require((policy.audit/"domain.json").is_file()
            and Path(policy.data["coordination_db"]).is_file(),
            "original fixture Coordinator unavailable")
    c,_=open_domain(policy)
    results=[]
    for op in sorted(policy.data["fixtures"],key=lambda x:x["mode"]!="normal"):
        result=prior_fixture(policy,c,op)
        require(result is not None,"original completed fixture observations required")
        results.append(result)
    production_phase_review(policy,results,supplied_ref=ref)
    if target.exists():
        require(json.loads(protected(target,policy.sid).read_bytes())==record,
                "conflicting phase attachment; preserve original")
    else:
        durable(target,record)
    return {"status":"PHASE_REVIEW_ATTACHED","review":ref,"policy_sha256":policy.sha,
            "native_execution_authorized":False}


def _run_fixtures(policy, c, check):
    results = []
    for op in sorted(policy.data["fixtures"], key=lambda x: x["mode"] != "normal"):
        require(op["mode"] in {"normal", "stop"}, "fixture scope only")
        result = run_one(policy, c, check, op)
        results.append(result)
        if result["status"] != "OBSERVATION_COMPLETE":
            return {"status": "FIXTURE_NOT_COMPLETE", "fixtures": results, "production": "NOT_RUN"}
    return {"status": "FIXTURE_OBSERVATIONS_COMPLETE", "fixtures": results, "production": "NOT_RUN"}


def run_fixtures(policy):
    """Run only the original registered fixtures, never open the production clock."""
    c, check = open_domain(policy)
    return _run_fixtures(policy, c, check)


def run(policy):
    require(not fixture_only(policy.data), "fixture grant cannot enter production")
    c, check = open_domain(policy)
    fixtures = _run_fixtures(policy, c, check)
    if fixtures["status"] != "FIXTURE_OBSERVATIONS_COMPLETE":
        return fixtures
    results = fixtures["fixtures"]
    review = production_phase_review(policy, results)
    if review is None:
        review = qualify_preapproved_phase(policy, c, results)
    if review is None:
        return {"status": "PHASE_CONTRACT_UNVERIFIED", "fixtures": results, "production": "NOT_RUN",
                "next_action": "Review retained actual vendor phase/stop observations against original contract; no inferred VERIFIED."}
    clock, contract = open_clock(policy, c)
    if "research" in policy.data:
        from .pc10_research import execute_research
        result = execute_research(policy,c,check,clock,contract,review,runner=run_one)
    else:
        from .pc10_research import consume_summary
        operation = policy.data["production"]
        retained = consume_summary(policy, c, clock, operation)
        if retained is None:
            result = run_one(policy, c, check, operation, clock=clock, contract=contract,
                             phase_review=review)
        else:
            result, _ = retained
    return {"status": result["status"], "fixtures": results, "production": result}


def run_queue(path):
    """Consume an actual administrator-approved ordered set of original policies.

    Every distinct case has its original clock. A final archived case is
    replayed from retained evidence; unresolved native work stops this domain.
    """
    sid=windows_admin()["sid"]
    queue_path=protected(path,sid)
    raw=queue_path.read_bytes()
    queue=json.loads(raw)
    require(isinstance(queue,dict) and set(queue)=={"schema","policies"}
            and queue["schema"]=="pc10-research-queue/1"
            and isinstance(queue["policies"],list) and queue["policies"],
            "exact protected queue of existing policies required")
    policies=[]
    for ref in queue["policies"]:
        read_ref(ref,sid)
        # Validate the entire immutable queue structurally, without letting
        # a later task's expired grant or deployment pin prevent an earlier
        # eligible task from starting. Writable checks occur at dispatch.
        p=LocalPolicy(ref["path"], observation_only=True)
        require(p.sha==ref["sha256"] and "research" in p.data,
                "exact original research policy required")
        policies.append(p)
    original=policies[0].data
    keys=("host","administrator_sid","resource_id","coordination_db","roots",
          "historical_submission_count","counted_job_ids","max_submissions",
          "submission_window_expires_ns","executor_id","endpoint_id",
          "worker_python","worker_python_sha256","source_sha256")
    require(all(all(p.data[k]==original[k] for k in keys) for p in policies),
            "queue cannot change resource, submission contract or executor")
    require(len({p.data["clock_contract"]["case_id"] for p in policies})==len(policies)
            and len({p.data["production_clock"] for p in policies})==len(policies)
            and len({p.data["audit_dir"] for p in policies})==len(policies),
            "one original clock/audit domain for each distinct physical case")
    from .pc10_research import operation_ids, planned_trials
    ops=set()
    paths=set()
    for p in policies:
        ids=operation_ids(p.data)
        require(not ops.intersection(ids),"duplicate operation across physical cases")
        ops.update(ids)
        for op in [*p.data["fixtures"],p.data["production"],*[t["operation"] for t in planned_trials(p.data)]]:
            for key in ("result_path","progress_path"):
                output=op["preparation"][key]
                require(output not in paths,"duplicate output across physical cases")
                paths.add(output)
    # Legacy queue policies shared one management window. Independently
    # authorized task lifetimes need not end at the same instant; each task
    # is checked under its own protected lifetime immediately before dispatch.
    lifetime_queue = all(task_lifetime(p.data, getattr(p, "receipt", {})) for p in policies)
    reports=[]
    for p in policies:
        require(protected(queue_path,sid).read_bytes()==raw,"approved queue changed")
        if not lifetime_queue:
            require(len({p.effective_submission_window_ns() for p in policies})==1,
                    "queue effective management windows differ")
        try:
            active = LocalPolicy(p.path)
            require(active.sha == p.sha, "approved queue policy changed")
            active.recheck()
        except (PermissionError, DeploymentMismatch) as exc:
            return {"status":"QUEUE_HOLD","cases":reports,
                    "next_case":p.data["clock_contract"]["case_id"],
                    "reason":str(exc),"blocked_before_dispatch":True}
        result=run(active)
        reports.append({"case_id":p.data["clock_contract"]["case_id"],"result":result})
        if not isinstance(result.get("production"),dict) or result["production"].get("handoff") is not True:
            return {"status":"QUEUE_HOLD","cases":reports,"next_case":None,
                    "reason":"original case/resource not safely settled; no overlapping next submission"}
    return {"status":"QUEUE_COMPLETE","cases":reports}


def request_registered_run(policy_sha256):
    """Request the existing local fixed action; Task Scheduler enforces ACL."""
    from .local_execution_entry import request_fixed_action
    return request_fixed_action(policy_sha256)


def recover_native_operation(request_path, trust_path, trust_sha256):
    """Recovery-only entry using existing independently signed reconciliation
    trust. It verifies exact retained events and original resource identity;
    it cannot issue a new operation, grant, clock or reviewer identity.

    The actual resource administrator and independent reviewer must attest
    original evidence, including launcher fencing where applicable. A signed
    packet is never generated by this entry. Expired submission scope is not
    a restriction on this narrowly approved historical settlement.
    """
    import socket
    from cryptography.exceptions import InvalidSignature
    from .historical_evidence import _signer
    from .native_first import digest
    from .review_authority import ReviewAuthority
    from .native_execution_bridge import reconcile_reserved, reconcile_terminal

    sid=windows_admin()["sid"]
    request_path=protected(request_path,sid)
    trust_path=protected(trust_path,sid)
    protected(request_path.parent,sid)
    protected(trust_path.parent,sid)
    require(digest(trust_sha256) and sha_file(trust_path)==trust_sha256,
            "original enrolled reconciliation trust digest required")
    packet=json.loads(request_path.read_bytes())
    trust=json.loads(trust_path.read_bytes())
    require(isinstance(packet,dict) and set(packet)=={"statement","review","approval"},
            "exact independently signed recovery packet required")
    s=packet["statement"]
    require(isinstance(s,dict) and set(s)=={
        "purpose","host_id","administrator_sid","resource_id","coordination_db","clock_path",
        "state_sid","plan_sha256","index_sha256","contract","events","operation_id","recovery",
        "evidence","observed_at"} and s["purpose"]=="UA_NATIVE_RECOVERY"
        and s["host_id"]==socket.gethostname().casefold()
        and s["administrator_sid"]==sid
        and isinstance(s["state_sid"],str) and s["state_sid"].strip()
        and digest(s["plan_sha256"]) and digest(s["index_sha256"])
        and isinstance(trust,dict) and set(trust)=={"host_id","resource_id","principals"}
        and trust["host_id"]==s["host_id"] and trust["resource_id"]==s["resource_id"],
        "original local recovery scope/trust differs")
    try:
        reviewer=_signer(packet["review"],"independent_reviewer",trust,s)
        approver=_signer(packet["approval"],"resource_admin",trust,s,packet["review"])
    except (KeyError, TypeError, ValueError, InvalidSignature) as exc:
        raise PermissionError("actual independent recovery signatures rejected") from exc
    require(reviewer!=approver and packet["review"]["principal"]!=packet["approval"]["principal"]
            and type(s["observed_at"]) in (int,float)
            and 0<s["observed_at"]<=packet["review"]["signed_at"]<=packet["approval"]["signed_at"],
            "independent actual recovery evidence/chronology required")
    state_sid=s["state_sid"]
    db=protected(s["coordination_db"],state_sid)
    clock_path=protected(s["clock_path"],state_sid)
    protected(db.parent,state_sid)
    protected(clock_path.parent,state_sid)
    c=Coordinator(db,s["resource_id"],read_only=True)
    roots=c.roots()
    require(not any(p.is_relative_to(root) for root in roots
                    for p in (db,clock_path,request_path,trust_path)),
            "original private recovery state required")
    require(isinstance(s["contract"],dict) and s["contract"].get("resource_id")==c.resource_id
            and s["contract"].get("budget_seconds")==14400,
            "original four-hour recovery contract required")
    row=c.get(operation_id=s["operation_id"])
    require(row is not None and row["kind"]=="native_solve"
            and row["request"].get("ua_contract")=="UA-20261208"
            and row["request"].get("clock_path")==str(clock_path)
            and row["request"]["scope"]["plan_sha256"]==s["plan_sha256"]
            and row["request"].get("recovery_trust")=={"path":str(trust_path),"sha256":trust_sha256},
            "original strict native claim and enrolled recovery trust required")
    rec=s["recovery"]
    require(isinstance(rec,dict) and set(rec)=={"kind","payload"}
            and rec["kind"] in {"native_solve_reserved_reconciliation","native_solve_terminal_reconciliation"},
            "recovery-only proof required")
    payload=rec["payload"]
    expected={"original_request","job_id","proof"}
    expected|={"reserve","never_started"} if rec["kind"]=="native_solve_reserved_reconciliation" else {"end","terminal"}
    require(isinstance(payload,dict) and set(payload)==expected
            and payload["original_request"]==row["request"] and payload["job_id"]==row["job_id"],
            "original claim and recovery decision differ")
    require(isinstance(s["evidence"],list) and s["evidence"],"actual original recovery artifacts required")
    evidence_hashes=set()
    for item in s["evidence"]:
        require(isinstance(item,dict) and set(item)=={"path","sha256"} and digest(item["sha256"]),
                "exact original recovery evidence reference required")
        p=protected(item["path"],state_sid)
        require(not any(p.is_relative_to(root) for root in roots)
                and p.stat().st_size>0 and sha_file(p)==item["sha256"],"original recovery evidence changed")
        evidence_hashes.add(item["sha256"])
    require(payload["proof"].get("evidence_sha256") in evidence_hashes,
            "terminal/never-started proof bytes absent")
    if "end" in payload:
        require(payload["end"].get("evidence_sha256") in evidence_hashes,
                "actual native-end evidence bytes absent")
    require(isinstance(s["events"],list) and s["events"] and all(
        isinstance(e,dict) and set(e)=={"contract_sha256","phase","event"}
        and e["contract_sha256"]==s["contract"]["contract_sha256"]
        and e["phase"] in {"reserve","start","end","terminal","never_started"} for e in s["events"]),
        "exact independently approved original clock event inventory required")
    event_digests={content_digest(e) for e in s["events"]}
    require(len(event_digests)==len(s["events"]),"duplicate original recovery event")
    # The signed packet is an exact, recovery-only ReviewAuthority backend.
    # It cannot authenticate any new write, resource grant or AI dispatch.
    def verify(kind,value):
        if sha_file(protected(trust_path,sid))!=trust_sha256:
            return False
        if kind=="native_clock_initialize":
            return value==s["contract"]
        if kind=="native_clock_event":
            return content_digest(value) in event_digests
        return kind==rec["kind"] and value==payload
    authority=ReviewAuthority(s["plan_sha256"],s["index_sha256"],verify)
    runtime=SimpleNamespace(coordination_path=str(db),resource_id=c.resource_id,
                            reconciliation_trust=None,legacy_isolated_migration=False)
    clock=PersistentNativeClock(clock_path,authority)
    if rec["kind"]=="native_solve_reserved_reconciliation":
        result=reconcile_reserved(runtime=runtime,clock=clock,authority=authority,
            operation_id=s["operation_id"],reserve_event=payload["reserve"],
            never_started_event=payload["never_started"],proof=payload["proof"])
    else:
        result=reconcile_terminal(runtime=runtime,clock=clock,authority=authority,
            operation_id=s["operation_id"],end_event=payload["end"],
            terminal_event=payload["terminal"],proof=payload["proof"])
    return dict(status="ORIGINAL_OPERATION_SETTLED",operation_id=s["operation_id"],
                native_execution="NOT_RUN",new_submission_authorized=False,clock=result)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", choices=["identity", "prepare-registration", "register", "attach-phase-review", "attach-window", "check", "progress", "run", "run-fixtures", "run-queue", "discover-run", "request-run", "run-registered", "recover-native"])
    parser.add_argument("--policy-sha256", help="digest bound to the registered fixed action")
    parser.add_argument("--policy", type=Path)
    parser.add_argument("--request", type=Path)
    parser.add_argument("--resource-receipt",type=Path,help="existing actual protected resource disposition")
    parser.add_argument("--window-receipt",type=Path,help="existing protected management window authorization for draft or registered policy")
    parser.add_argument("--output-draft",type=Path,help="new private output draft; never overwrite original")
    parser.add_argument("--phase-review",type=Path,help="existing actual reviewed phase evidence")
    parser.add_argument("--queue",type=Path,help="protected ordered queue of already approved policies")
    parser.add_argument("--skill",type=Path,help="readback exact installed Skill file identity")
    parser.add_argument("--operation-id", help="read-only diagnostic for one exact policy operation")
    parser.add_argument("--recovery-trust",type=Path,help="original protected reconciliation trust")
    parser.add_argument("--recovery-trust-sha256",help="exact originally enrolled trust digest")
    parser.add_argument("--approve", action="store_true", help="explicit local administrator approval of exact request")
    args = parser.parse_args()
    try:
        if args.command == "identity":
            from .pc10_native_policy import deployment_identity, windows_identity
            result = dict(host=windows_identity(), **deployment_identity(), native_execution_authorized=False)
            from .local_execution_entry import package_entry_inventory
            result["local_entry_components"] = package_entry_inventory()
            if args.skill is not None:
                path=canonical(args.skill)
                require(path.is_file(),"exact installed Skill file required")
                result["skill"]={"path":str(path),"sha256":sha_file(path)}
            if args.policy is not None:
                if not result["host"]["administrator"]:
                    result["policy"]={"status":"NOT_INSPECTED_REQUIRES_ADMIN",
                                      "native_execution_authorized":False}
                else:
                    policy=LocalPolicy(args.policy, observation_only=True)
                    result["policy"]={"path":str(policy.path),"sha256":policy.sha,
                                      "resource_id":policy.data["resource_id"],
                                      "deployment":policy.deployment,
                                      "native_execution_authorized":False}
        elif args.command == "recover-native":
            if not (args.request and args.recovery_trust and args.recovery_trust_sha256 and args.approve):
                parser.error("recover-native requires --request --recovery-trust --recovery-trust-sha256 --approve")
            result=recover_native_operation(args.request,args.recovery_trust,args.recovery_trust_sha256)
        elif args.command == "discover-run":
            from .local_execution_entry import discover_fixed_action
            result = discover_fixed_action(args.policy_sha256)
        elif args.command == "request-run":
            result = request_registered_run(args.policy_sha256)
        elif args.command == "run-registered":
            if args.policy is None or args.policy_sha256 is None:
                parser.error("run-registered requires --policy and --policy-sha256")
            policy = LocalPolicy(args.policy)
            require(policy.sha == args.policy_sha256 and not fixture_only(policy.data),
                    "fixed action does not match registered production policy")
            result = run(policy)
        elif args.command == "prepare-registration":
            if args.request is None:
                parser.error("prepare-registration requires --request")
            from .pc10_enrollment import prepare_registration
            result=prepare_registration(args.request,args.resource_receipt,window_path=args.window_receipt)
            if args.output_draft is not None:
                path=canonical(args.output_draft,False)
                protected(path.parent,windows_admin()["sid"])
                durable(path,result["draft"])
                result["output_draft"]={"path":str(path),"sha256":sha_file(path)}
        elif args.command == "attach-phase-review":
            if args.policy is None or args.phase_review is None or not args.approve:
                parser.error("attach-phase-review requires --policy --phase-review --approve")
            result=attach_phase_review(LocalPolicy(args.policy),args.phase_review)
        elif args.command == "attach-window":
            if args.policy is None or args.window_receipt is None or not args.approve:
                parser.error("attach-window requires --policy --window-receipt --approve")
            from .pc10_native_policy import attach_window
            result=attach_window(LocalPolicy(args.policy),args.window_receipt)
        elif args.command == "run-queue":
            if args.queue is None:
                parser.error("run-queue requires --queue")
            result=run_queue(args.queue)
        elif args.command == "register":
            if args.policy is None or args.request is None or not args.approve:
                parser.error("register requires --request, --policy and --approve")
            result = register_policy(args.request, args.policy)
        else:
            if args.policy is None:
                parser.error("--policy required")
            policy = LocalPolicy(args.policy, observation_only=args.command in {"progress", "check"})
            if fixture_only(policy.data):
                require(args.command in {"check", "run-fixtures"},
                        "independent grant permits only fixture checks and execution")
            if args.command == "progress":
                from .pc10_progress import progress
                result=progress(policy)
            elif args.command == "run-fixtures":
                result = run_fixtures(policy)
            elif args.command == "check":
                c, check = open_domain(policy, read_only=True)
                result = dict(status="DOMAIN_CHECKED", roots=[str(x) for x in c.roots()],
                              active=[x for x in c.inspect() if not x["released"]],
                              native_execution_authorized=False, operation_admission="NOT_EVALUATED",
                              deployment=policy.deployment)
                if args.operation_id:
                    from .pc10_research import operation_ids
                    ids = ({op["operation_id"] for op in policy.data["fixtures"]}
                           if fixture_only(policy.data) else operation_ids(policy.data))
                    require(args.operation_id in ids,
                            "unknown original policy operation")
                    with c.history_snapshot() as (roots, rows):
                        require(not any(not row["released"] for row in rows), "original resource is claimed")
                        observation = check(roots, rows, args.operation_id)
                        policy.check_submission(rows)
                    result.update(operation_admission="HISTORY_AND_SUBMISSION_CHECKED_NOT_RESERVED",
                                  current_resource_admission=observation)
            else:
                result = run(policy)
                from .pc10_progress import progress
                result["production_progress"]=progress(policy)
        print(json.dumps(result, indent=2, ensure_ascii=False, allow_nan=False))
        if args.command=="prepare-registration" and result["status"]=="REGISTRATION_DRAFT_BLOCKED":
            parser.exit(2)
    except (ValueError, PermissionError, OSError, RuntimeError) as exc:
        result = {"status": "BLOCKED", "error": str(exc)}
        if getattr(exc, "entry_discovery", None) is not None:
            result["entry_discovery"] = exc.entry_discovery
        parser.exit(1, json.dumps(result, ensure_ascii=False) + "\n")


if __name__ == "__main__":
    main()

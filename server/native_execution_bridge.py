"""S05-S07 common native endpoint and independent per-solve watchdog.

A trusted host supplies enrolled vendor-specific phase instrumentation and an
owned process controller. No generic Journal parser, OS ACL issuer, or
unverified solver launcher is installed here. Both solver families use the
canonical Coordinator and persistent Native Clock. A lost event/host retains
the original claim; no speculative release or replacement submission.
"""
import sqlite3
from threading import Lock, Timer
import time
from pathlib import Path
from .a04_resource_gate import FIELDS, PEER, require_write
from .execution_continuity import BASELINE, plan_continuity
from .native_first import digest
from .review_authority import ReviewAuthority, require_verified, content_digest
from . import shared_guard
from .coordination import CoordinationError
from .native_solve_accounting import NS

class NativeExecutionBridge:
    def __init__(self,*,runtime,clock,authority,observe_peer,observe_phase,owned_stop,
                 verify_terminal,now_ns=time.time_ns,timer_factory=Timer, observe_baseline=None,
                 ua_review_bundle=None, record_clock_event=None, resource_recheck=None,
                 recovery_trust=None):
        self.runtime=runtime; self.clock=clock; self.authority=authority
        self.observe_peer=observe_peer; self.observe_phase=observe_phase
        self.observe_baseline=observe_baseline
        self.ua_review_bundle=ua_review_bundle
        self._ua_scope=None
        if ua_review_bundle is not None and (not callable(ua_review_bundle) or observe_baseline is not None):
            raise ValueError("UA reviews require a trusted strict host, never baseline")
        self.owned_stop=owned_stop; self.verify_terminal=verify_terminal
        self.now_ns=now_ns; self.timer_factory=timer_factory
        if not all(callable(fn) for fn in (observe_peer,observe_phase,owned_stop,verify_terminal)):
            raise ValueError("trusted endpoint and native observer/stop callbacks required")
        self._lock=Lock(); self._timer=None; self._stop_attempted=False
        self._scope=None; self._row=None; self._run=None; self._gate=None
        self._deferred_start=False; self._barrier_at_ns=None
        if record_clock_event is not None and not callable(record_clock_event):
            raise ValueError("trusted clock evidence writer required")
        self.record_clock_event=record_clock_event
        if resource_recheck is not None and not callable(resource_recheck):
            raise ValueError("trusted original resource observer required")
        self.resource_recheck=resource_recheck
        if recovery_trust is not None and (not isinstance(recovery_trust,dict)
                or set(recovery_trust)!={"path","sha256"} or not digest(recovery_trust["sha256"])
                or not Path(recovery_trust["path"]).is_absolute() or ua_review_bundle is None):
            raise PermissionError("strict original recovery trust reference required")
        self.recovery_trust=dict(recovery_trust) if recovery_trust is not None else None

    def _clock_append(self, phase, event, observation=None):
        if self.record_clock_event is not None:
            self.record_clock_event(phase,event,observation)
        return self.clock.append(phase,event)

    def _write_gate(self, scope):
        # Explicit enrollment only: missing strict configuration does not select baseline.
        if self.observe_baseline is None:
            if getattr(self.runtime, "require_a04_gate", None) is not True:
                raise PermissionError("strict A04 endpoint configuration required")
            return require_write(scope=scope, authority=self.authority,
                                 observe_peer=self.observe_peer, now_ns=self.now_ns)
        if (getattr(self.runtime, "require_a04_gate", None) is not False
                or getattr(self.runtime, "tool_role", None) != "operator"
                or not callable(self.observe_baseline)):
            raise PermissionError("incompatible baseline endpoint")
        if (not isinstance(self.authority, ReviewAuthority) or not isinstance(scope, dict)
                or set(scope) != FIELDS or any(not isinstance(scope[k], str) or not scope[k].strip()
                                               for k in FIELDS - {"expires_ns"})
                or not digest(scope["model_sha256"]) or not digest(scope["plan_sha256"])
                or scope["plan_sha256"] != self.authority.plan_sha256
                or type(scope["expires_ns"]) is not int or self.now_ns() >= scope["expires_ns"]):
            raise PermissionError("invalid or expired baseline solve scope")
        root = Path(scope["output_root"])
        if not root.is_absolute() or root.resolve(strict=True) != root or not root.is_dir():
            raise PermissionError("canonical enrolled output root required")
        peer = self.observe_peer()
        if (not isinstance(peer, dict) or set(peer) != PEER or peer["role"] != "SINGLE_EXECUTOR"
                or any(peer[k] != scope[k] for k in ("actor_id", "session_id", "endpoint_id"))
                or not isinstance(peer["os_identity"], str) or not peer["os_identity"].strip()
                or type(peer["process_id"]) is not int or peer["process_id"] <= 0
                or type(peer["process_created_ns"]) is not int
                or not 0 < peer["process_created_ns"] <= self.now_ns()):
            raise PermissionError("actual bound single-writer identity required")
        # original_job_state describes the *prior* operation, not this
        # bridge's already verified reservation. _claim checks the latter.
        observation = self.observe_baseline(dict(scope), dict(peer))
        if (not isinstance(observation, dict) or observation.get("execution_profile") != BASELINE
                or observation.get("solver") != scope["solver"] or observation.get("operation") != scope["operation"]
                or observation.get("require_hard_deadline") is not True
                or observation.get("budget_mode") != "NATIVE_SOLVE_TIME"):
            raise PermissionError("scoped baseline solve authorization required")
        decision = plan_continuity(observation)
        if decision["status"] != "CANDIDATE" or decision["route"] != scope["route"]:
            raise PermissionError("baseline continuity denied: " + str(decision["reason"]))
        binding = {"scope": scope, "peer": peer, "profile": BASELINE}
        require_verified(self.authority, "native_baseline_solve_grant",
                         {"binding": binding, "observation": observation})
        if self.now_ns() >= scope["expires_ns"]:
            raise PermissionError("baseline grant expired during verification")
        return {"binding_sha256": content_digest(binding), "binding": binding}

    def _verify_ua_reviews(self, scope):
        if self.ua_review_bundle is not None:
            from .ua_native_review import verify_native_reviews
            return verify_native_reviews(self.authority,scope,self.ua_review_bundle,self.now_ns)

    def reserve(self,scope,*,native_run_id,capability_receipt):
        if self._row is not None: raise ValueError("bridge already bound to original operation")
        gate=self._write_gate(scope)
        if scope["operation"] not in {"solve","replay"} or not isinstance(native_run_id,str) or not native_run_id.strip():
            raise ValueError("one actual solve operation/run identity required")
        if scope["resource_id"]!=self.runtime.resource_id or Path(scope["output_root"])!=self.runtime.output_root:
            raise PermissionError("resource or output scope mismatch")
        if (not isinstance(capability_receipt,dict) or capability_receipt.get("route")!=scope["route"]
                or capability_receipt.get("phase_barrier")!="VERIFIED"
                or capability_receipt.get("owned_stop")!="VERIFIED"
                or capability_receipt.get("independent_watchdog")!="VERIFIED"
                or capability_receipt.get("budget_mode")!="NATIVE_SOLVE_TIME"
                or not digest(capability_receipt.get("evidence_sha256"))):
            raise PermissionError("deployment-specific phase/owned-stop capability required")
        require_verified(self.authority,"native_solve_route_enrollment",{"scope":scope,"capability":capability_receipt})
        if capability_receipt.get("ua_contract") is not None and (
                capability_receipt["ua_contract"] != "UA-20261208" or self.ua_review_bundle is None):
            raise PermissionError("UA native operation requires strict independent review host")
        ua_scope = None
        ua_review = None
        if self.ua_review_bundle is not None:
            if self.observe_baseline is not None:
                raise PermissionError("UA native operation cannot use baseline")
            ua_scope = dict(scope,native_run_id=native_run_id,
                            capability_sha256=content_digest(capability_receipt),
                            native_peer=gate["binding"]["peer"])
            ua_review = self._verify_ua_reviews(ua_scope)
            fresh = self._write_gate(scope)
            if fresh["binding_sha256"] != gate["binding_sha256"]:
                raise PermissionError("original peer changed during independent review")
        c=shared_guard.coordinator(self.runtime,required=True,enroll=True)
        if any(self.clock.path.is_relative_to(root) for root in c.roots()):
            raise PermissionError('native clock must be outside writable output roots')
        view=self.clock.status()
        if not view["can_reserve"] or view["case_id"]!=scope["case_id"] or view["resource_id"]!=scope["resource_id"]:
            raise ValueError("native clock not admissible")
        contract,_=self.clock.attempt(scope["operation_id"])
        st=c.path.stat()
        expected=content_digest({"path":str(c.path),"device":st.st_dev,"inode":st.st_ino,"resource_id":c.resource_id})
        if contract["coordinator_identity"]!=expected or c.case(scope["case_id"]) is not None:
            raise ValueError("clock belongs to another ledger or legacy wall-clock case")
        request={"scope":scope,"output_root":scope["output_root"],"case_id":scope["case_id"],
                 "native_run_id":native_run_id,"clock_path":str(self.clock.path),"grant_sha256":gate["binding_sha256"]}
        if ua_review is not None:
            request["ua_contract"]="UA-20261208"
            request["initial_native_review"]=ua_review
            if self.recovery_trust is not None:
                require_verified(self.authority,"ua_native_recovery_trust_binding",
                                 {"scope":scope,"reference":self.recovery_trust})
                request["recovery_trust"]=dict(self.recovery_trust)
        def admit(roots,jobs):
            if self.resource_recheck is not None:
                try:
                    self.resource_recheck(scope,roots,True)
                except PermissionError as exc:
                    # Coordinator wraps OS errors as database errors. Preserve
                    # actual scoped denial without changing its transaction.
                    raise CoordinationError("CURRENT_RESOURCE_ADMISSION_DENIED: "+str(exc)) from exc
            receipts, legacy = shared_guard.admit_history(
                self.runtime, c, roots, jobs, scope["operation_id"])
            # Canonical resource stores all native reservations; refuse use of
            # another clock path for the same physical case.
            for j in jobs:
                q=j["request"]
                if (q.get("case_id")==scope["case_id"] or q.get("task_case_id")==scope["case_id"]) and (
                        j["kind"]!="native_solve" or q.get("clock_path")!=str(self.clock.path)):
                    raise ValueError("original case has incompatible clock/operation history")
            budget=self.runtime.submission_budget(0,coordinated_jobs=jobs,receipts=receipts,legacy_receipts=legacy)
            if not budget["can_submit"]: raise ValueError("operational submission budget blocked")
        row=c.reserve(scope["operation_id"],request,scope["actor_id"],"native_solve",check_history=admit)
        if row["existing"]:
            raise ValueError("original operation already reserved; reconcile, never re-launch")
        self._scope=dict(scope); self._row=row; self._run=native_run_id; self._gate=gate; self.c=c
        self._ua_scope=ua_scope
        event=dict(operation_id=scope["operation_id"],native_run_id=native_run_id,at_ns=self.now_ns(),
                   evidence_sha256=gate["binding_sha256"],provider=scope["route"],claim_id=row["job_id"],
                   owner=row["owner"],resource_id=scope["resource_id"],case_id=scope["case_id"],grant_sha256=gate["binding_sha256"])
        self._clock_append("reserve",event,gate["binding"])
        return {"job_id":row["job_id"],"operation_id":scope["operation_id"],"state":"RESERVED",
                "execution_performed":False,"native_validation":"NOT_RUN"}

    def _claim(self,phase):
        if self._row is None: raise ValueError("original claim required")
        row=self.c.get(job_id=self._row["job_id"])
        if not row or row["released"] or row["owner"]!=self._row["owner"] or row["state"]!=phase:
            raise ValueError("original resource claim unavailable")
        return row

    def begin_preparation(self):
        self._claim("reserved")
        gate=self._write_gate(self._scope)
        if gate["binding_sha256"]!=self._gate["binding_sha256"]: raise PermissionError("original peer changed")
        if self._ua_scope is not None:
            self._verify_ua_reviews(self._ua_scope)
            fresh=self._write_gate(self._scope)
            if fresh["binding_sha256"]!=self._gate["binding_sha256"]:
                raise PermissionError("original peer changed during independent review")
        if self.resource_recheck is not None:
            self.resource_recheck(self._scope,self.c.roots(),True)
        self.c.transition(self._row["job_id"],self._row["owner"],"launching")

    def _stop(self):
        # The timer never waits for the database or a remote Agent. The enrolled
        # resource-side callback controls only this owned run.
        with self._lock:
            if self._stop_attempted: return
            self._stop_attempted=True
        self.owned_stop(self._row["job_id"],self._run)

    def before_native_solve(self, *, deferred_start=False):
        """Called at verified native start barrier, before releasing the solver.

        The trusted adapter must keep the native solve held until this method
        returns. Timestamp source/precision and startup barrier are deployment
        validation requirements, not inferred from process launch.
        """
        self._claim("launching")
        gate=self._write_gate(self._scope)
        if gate["binding_sha256"]!=self._gate["binding_sha256"]: raise PermissionError("original peer changed")
        if self._ua_scope is not None:
            self._verify_ua_reviews(self._ua_scope)
            fresh=self._write_gate(self._scope)
            if fresh["binding_sha256"]!=self._gate["binding_sha256"]:
                raise PermissionError("original peer changed during independent review")
        if self.resource_recheck is not None:
            self.resource_recheck(self._scope,self.c.roots(),False)
        view=self.clock.status()
        remaining=view["remaining_settled_ns"]
        if remaining is None or remaining<=0: raise ValueError("native solve budget unavailable")
        self._deferred_start=deferred_start
        self._barrier_at_ns=self.now_ns()
        if not deferred_start:
            event=self.observe_phase("start",self._scope,self._run)
            self._clock_append("start",event)
            remaining-=max(0,self.now_ns()-event["at_ns"])
        remaining=min(remaining,self._scope["expires_ns"]-self.now_ns())
        if remaining<=0:
            self._stop()
            raise ValueError("native budget/grant exhausted before solver release")
        self._deadline_mono_ns=time.monotonic_ns()+remaining
        self._timer=self.timer_factory(remaining/NS,self._stop)
        self._timer.daemon=True
        self._timer.start()
        if not deferred_start:
            self.commit_native_release()
        return {"remaining_at_barrier_ns":remaining,"watchdog_armed":True}

    def commit_native_release(self):
        """Last durable transition before sending the one-time release to the Worker."""
        self._check_release_deadline()
        try:
            self.c.transition(self._row["job_id"],self._row["owner"],"running")
        except BaseException:
            self._stop()
            raise
        self._check_release_deadline()

    def _check_release_deadline(self):
        if (self._timer is None or self._stop_attempted or self.now_ns()>=self._scope["expires_ns"]
                or time.monotonic_ns()>=self._deadline_mono_ns):
            self._stop()
            raise ValueError("watchdog or grant expired before native solve release")

    def observed_native_start(self):
        """Record actual worker start after release, never infer from ready."""
        self._claim("running")
        if not self._deferred_start or self._timer is None:
            raise ValueError("original observed-call barrier required")
        event=self.observe_phase("start",self._scope,self._run)
        if event["at_ns"]<self._barrier_at_ns:
            raise ValueError("native start precedes held barrier")
        return self._clock_append("start",event)

    def native_solve_ended(self):
        """Actual native phase-end evidence; saving is not charged afterwards."""
        # The enrolled adapter calls this after its bound solver return. The
        # outer supervisor remains active while accounting verifies the evidence.
        if self._timer is not None:
            self._timer.cancel()
            self._timer.join()
        self._claim("running")
        event=self.observe_phase("end",self._scope,self._run)
        return self._clock_append("end",event)

    def finalize(self):
        """Only verified owned process termination can release canonical claim."""
        self._claim("running")
        _contract,attempt=self.clock.attempt(self._scope["operation_id"])
        if not attempt or "end" not in attempt: raise ValueError("native solve end unresolved")
        proof=self.verify_terminal(self._scope,self._row,self._run)
        if (not isinstance(proof,dict) or proof.get("job_id")!=self._row["job_id"]
                or proof.get("native_run_id")!=self._run or type(proof.get("active_processes")) is not int
                or proof["active_processes"]!=0 or not digest(proof.get("evidence_sha256"))):
            raise ValueError("original owned termination not established")
        require_verified(self.authority,"native_solve_terminal",{"scope":self._scope,"proof":proof})
        event=self.observe_phase("terminal",self._scope,self._run)
        if event["evidence_sha256"]!=proof["evidence_sha256"]: raise ValueError("terminal evidence mismatch")
        result=self._clock_append("terminal",event)
        try:
            self.c.release(self._row["job_id"], self._row["owner"],
                           {"native_stopped": True, "evidence": proof})
        except (sqlite3.OperationalError, shared_guard.CoordinationError) as error:
            if isinstance(error, shared_guard.CoordinationError) and not isinstance(
                    error.__cause__, sqlite3.OperationalError):
                raise
            # The transaction may have committed before its response was lost.
            # Reconcile the original claim once, using fresh termination evidence.
            proof = self.verify_terminal(self._scope, self._row, self._run)
            result = reconcile_terminal(
                runtime=self.runtime, clock=self.clock, authority=self.authority,
                operation_id=self._scope["operation_id"], end_event=attempt["end"],
                terminal_event=event, proof=proof)
        return dict(result,resource_retained=False,scientific_status="NOT_RUN",
                    stop_requested=self._stop_attempted)


def reconcile_terminal(*, runtime, clock, authority, operation_id, end_event, terminal_event, proof):
    """Independently adjudicate an original terminal run after host restart.

    No new execution or peer substitution; a stopped process with unknown
    solve-end cannot be settled by merely claiming its budget was zero.
    """
    c=shared_guard.coordinator(runtime,required=True)
    row=c.get(operation_id=operation_id)
    if not row or row["kind"]!="native_solve":
        raise ValueError("original native claim missing")
    request=row["request"]
    contract,attempt=clock.attempt(operation_id)
    st=c.path.stat()
    expected=content_digest({"path":str(c.path),"device":st.st_dev,"inode":st.st_ino,"resource_id":c.resource_id})
    if (request["clock_path"]!=str(clock.path) or contract["coordinator_identity"]!=expected
            or not attempt or attempt["reserve"]["claim_id"]!=row["job_id"]
            or attempt["reserve"]["owner"]!=row["owner"] or "start" not in attempt):
        raise ValueError("original clock/claim binding unresolved")
    run=request["native_run_id"]
    if (not isinstance(proof,dict) or proof.get("job_id")!=row["job_id"]
            or proof.get("native_run_id")!=run or type(proof.get("active_processes")) is not int
            or proof["active_processes"]!=0 or not digest(proof.get("evidence_sha256"))
            or terminal_event.get("evidence_sha256")!=proof["evidence_sha256"]):
        raise ValueError("verified original process termination required")
    require_verified(authority,"native_solve_terminal_reconciliation",{"original_request":request,
                "job_id":row["job_id"],"proof":proof,"end":end_event,"terminal":terminal_event})
    if row["released"]:
        if (attempt.get("end")!=end_event or attempt.get("terminal")!=terminal_event
                or row["proof"]!={"native_stopped": True, "evidence": proof}):
            raise ValueError("released operation evidence conflict")
        return dict(clock.status(),resource_retained=False,existing=True)
    if row["state"] not in {"running","stopping"}:
        raise ValueError("original claim phase unresolved")
    for event in (end_event,terminal_event):
        if event.get("operation_id")!=operation_id or event.get("native_run_id")!=run:
            raise ValueError("terminal event belongs to another operation")
    result=clock.settle_terminal(end_event,terminal_event)
    c.release(row["job_id"],row["owner"],{"native_stopped":True,"evidence":proof})
    return dict(result,resource_retained=False,existing=False)


def reconcile_reserved(*, runtime, clock, authority, operation_id, reserve_event, never_started_event, proof):
    """Recover a reserved or proven never-started launching native claim.

    A trusted independent observer must establish that no native solve began,
    no owned process survives, and the original launcher is fenced. Launching
    additionally requires the original clock reserve and a phase-bound proof.
    Running/stopping and unknown execution are not eligible for this path.
    Original clock settlement precedes release; replay uses identical evidence.
    """
    c=shared_guard.coordinator(runtime,required=True)
    row=c.get(operation_id=operation_id)
    if not row or row["kind"]!="native_solve" or row["state"] not in {"reserved","launching"}:
        raise ValueError("original pre-start claim required")
    request=row["request"]
    contract,attempt=clock.attempt(operation_id)
    st=c.path.stat()
    expected=content_digest(dict(path=str(c.path),device=st.st_dev,inode=st.st_ino,resource_id=c.resource_id))
    run=request["native_run_id"]
    scope=request["scope"]
    if (request["clock_path"]!=str(clock.path) or contract["coordinator_identity"]!=expected
            or contract["resource_id"]!=c.resource_id or contract["case_id"]!=scope["case_id"]
            or scope["operation_id"]!=operation_id or scope["resource_id"]!=c.resource_id
            or not isinstance(reserve_event,dict) or not isinstance(never_started_event,dict)
            or not isinstance(proof,dict)
            or set(attempt or {})-{"reserve","never_started"}):
        raise ValueError("original reserved clock/claim binding unresolved")
    if row["state"]=="launching" and (
            (attempt or {}).get("reserve")!=reserve_event or proof.get("claim_phase")!="launching"):
        raise ValueError("launching recovery requires original clock reserve and phase-bound proof")
    if row["state"]=="reserved" and proof.get("claim_phase","reserved")!="reserved":
        raise ValueError("pre-start recovery proof phase mismatch")
    required=dict(operation_id=operation_id,native_run_id=run,claim_id=row["job_id"],
                  owner=row["owner"],case_id=scope["case_id"],resource_id=c.resource_id,
                  grant_sha256=request["grant_sha256"],provider=scope["route"],
                  evidence_sha256=request["grant_sha256"])
    if (any(reserve_event.get(k)!=v for k,v in required.items())
            or never_started_event.get("operation_id")!=operation_id
            or never_started_event.get("native_run_id")!=run
            or proof.get("job_id")!=row["job_id"] or proof.get("native_run_id")!=run
            or proof.get("never_started") is not True or proof.get("original_launcher_fenced") is not True
            or type(proof.get("active_processes")) is not int or proof["active_processes"]!=0
            or not digest(proof.get("evidence_sha256"))
            or never_started_event.get("evidence_sha256")!=proof["evidence_sha256"]):
        raise ValueError("actual original never-started proof required")
    require_verified(authority,"native_solve_reserved_reconciliation",
                     {"original_request":request,"job_id":row["job_id"],"proof":proof,
                      "reserve":reserve_event,"never_started":never_started_event})
    if row["released"]:
        if ((attempt or {}).get("reserve")!=reserve_event
                or (attempt or {}).get("never_started")!=never_started_event
                or row["proof"]!={"never_started":True,"evidence":proof}):
            raise ValueError("released reserved operation evidence conflict")
        return dict(clock.status(),resource_retained=False,existing=True)
    # The independent verifier must establish that the original launcher
    # cannot resume. The Coordinator checks the phase during release;
    # this function does not create a fence or infer it from missing logs.
    clock.append("reserve",reserve_event)
    result=clock.append("never_started",never_started_event)
    c.release(row["job_id"],row["owner"],{"never_started":True,"evidence":proof})
    return dict(result,resource_retained=False,existing=False)


def execute_enrolled(bridge,scope,*,native_run_id,capability_receipt,adapter):
    """Host-side adapter protocol: preparation -> held solve -> save -> terminal.

    The adapter is a trusted, independently enrolled implementation, not a
    user-supplied executable or script. Its preparation must not run a solve;
    only the guarded call below may release a verified native phase barrier.
    Failures retain the original claim for reconciliation. This entrypoint
    does not claim a vendor implementation is installed.
    """
    if getattr(adapter,"route",None)!=scope["route"]:
        raise ValueError("adapter route does not match scope")
    if not all(callable(getattr(adapter,k,None)) for k in ("prepare_held","solve_once","save_and_close")):
        raise ValueError("enrolled adapter protocol incomplete")
    held=capability_receipt.get("phase_protocol")=="OBSERVED_HELD_CALL"
    if held and (bridge.ua_review_bundle is None or not callable(getattr(adapter,"solve_held",None))
                 or not callable(getattr(adapter,"close",None))):
        raise PermissionError("enrolled strict observed-call adapter required")
    if not held and callable(getattr(adapter,"solve_held",None)):
        raise PermissionError("actual held-call adapter requires approved phase protocol")
    require_verified(bridge.authority,"native_solve_adapter_instance",{"scope":scope,"capability":capability_receipt})
    # Failures before reservation do not own an operation. Once reserved,
    # an exception in preparation or review must stop only the original owned
    # run and retain its claim for independent reconciliation.
    bridge.reserve(scope,native_run_id=native_run_id,capability_receipt=capability_receipt)
    try:
        bridge.begin_preparation()
        adapter.prepare_held()
        if held:
            adapter.solve_held(arm=lambda:bridge.before_native_solve(deferred_start=True),
                               before_release=bridge.commit_native_release,
                               started=bridge.observed_native_start,returned=bridge.native_solve_ended)
        else:
            bridge.before_native_solve()
            adapter.solve_once()
            bridge.native_solve_ended()
        adapter.save_and_close()
        return bridge.finalize()
    except BaseException:
        # No clock reset or automatic release, including on a lost response.
        # The resource-side controller is independent of the Codex chat.
        bridge._stop()
        raise
    finally:
        if held:
            if bridge._timer is not None:
                bridge._timer.cancel()
                bridge._timer.join()
            adapter.close()


def execute_ua_enrolled(bridge,scope,*,native_run_id,capability_receipt,adapter):
    """Strict host entry, using the existing Coordinator and native clock.

    A host must install the actual protected review loader and enrolled
    adapter. This function does not provision either or grant resource access.
    """
    if (bridge.ua_review_bundle is None or bridge.observe_baseline is not None
            or capability_receipt.get("ua_contract") != "UA-20261208"):
        raise PermissionError("strict UA host, marked capability and independent reviews required")
    return execute_enrolled(bridge,scope,native_run_id=native_run_id,
                            capability_receipt=capability_receipt,adapter=adapter)

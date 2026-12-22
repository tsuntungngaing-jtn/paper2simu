"""Round-one Fluent host extension. No new registration or shared clock mode."""
from pathlib import Path
import json
import math
import os
import socket
import subprocess
import sys
import threading
import time

from .fluent_held_cht import _hash
from .native_owned_controller import NativeOwnedController
from .review_authority import content_digest, require_verified

FOUR_HOURS_NS = 14400 * 10**9


def publish(path, data):
    tmp = path.with_suffix(".tmp")
    with tmp.open("x", encoding="utf8") as file:
        json.dump(data, file, allow_nan=False)
        file.flush()
        os.fsync(file.fileno())
    os.replace(tmp, path)


def read(path):
    return json.loads(path.read_bytes())


def command(mode):
    root = str(Path(__file__).resolve().parents[1])
    return [sys.executable, "-I", "-B", "-c",
            "import sys;sys.path.insert(0,sys.argv[1]);"
            "from server.fluent_round import worker;worker(sys.argv[2])", root, mode]


def _read_receipt(path, row=None):
    """A visible rename can still deny sharing until the publisher returns.
    Retry only the read, never the action. The external Job clock stays armed.
    """
    for attempt in range(6):
        try:
            return read(path)
        except PermissionError:
            if attempt == 5:
                raise
            if row is not None:
                counts = row.setdefault("receipt_read_retries", {})
                counts[path.name] = counts.get(path.name, 0) + 1
            time.sleep(.01)


def wait_for(path):
    while not path.exists():
        time.sleep(.02)
    return _read_receipt(path)


def launch(duct=False):
    import ansys.fluent.core as api
    if api.__version__ != "0.37.0":
        raise RuntimeError("different PyFluent API from reviewed 23.1 launch")
    return api.launch_fluent(product_version="23.1.0" if duct else "23.1", mode="solver", dimension=3,
                             precision="double", processor_count=1, ui_mode="hidden_gui",
                             start_watchdog=False, **({"start_timeout": 90} if duct else {}), cwd=str(Path.cwd()))


def iteration_count(session, observations=None, checkpoint_read=False):
    """Optional observation. Never convert missing vendor telemetry to a measured zero."""
    try:
        count = session.rp_vars("iteration")
    except Exception as exc:
        count, reason = None, type(exc).__name__
    else:
        reason = "MEASURED" if type(count) is int and count >= 0 else "UNAVAILABLE_OR_INVALID"
    value = count if reason == "MEASURED" else None
    if observations is not None:
        observations.append(dict(source="rp_vars(iteration)", value=value, status=reason))
    if value is None and hasattr(session,"monitors") and (checkpoint_read or (Path.cwd()/"saved.json").is_file()):
        # PyFluent receives residual history asynchronously after read_case_data.
        # Require the complete x-axis up to the saved native solution point.
        import re
        try:
            point=session.scheme_eval.string_eval("(rpgetvar 'autosave/solution-points)")
            expected=int(re.match(r"\s*\(\((\d+)\s",point)[1])
            end=time.monotonic()+6
            while time.monotonic()<end:
                try:
                    steps,curves=session.monitors.get_monitor_set_data("residual")
                except KeyError:
                    reason="MONITOR_PENDING"
                    time.sleep(.1)
                    continue
                if ({"continuity","energy"}<=set(curves) and len(steps)==expected>0
                    and list(steps)==list(range(1,expected+1))):
                    value,reason=expected,"MEASURED"
                    break
                time.sleep(.1)
        except Exception as exc:
            reason=type(exc).__name__
        if observations is not None:
            observations.append(dict(source="residual-history",value=value,status=reason))
    return value


def worker(mode):
    """No executable or Journal is accepted from the model or CLI."""
    from .windows_job import lock_input
    root = Path.cwd()
    plan = read(root/"plan.json")
    from . import duct231
    duct = plan.get("profile") == duct231.PROFILE
    session = launch(duct)
    try:
        settings = session.settings
        from .clinic_urf import ALIASES,release as canonical_release
        observed=session.get_fluent_version()
        version=str(observed)
        identity=dict(pid=os.getpid(),version=version)
        vendor_231=canonical_release(observed)!=version
        if canonical_release(observed) not in ALIASES["23.1.0"]:
            raise ValueError("unexpected Fluent version")
        publish(root/(mode+"-session.json"), identity)
        case = root/"result.cas.h5"
        data = root/"result.dat.h5"
        if mode == "reopen":
            if vendor_231:
                identity.update(version_display=identity["version"], version="23.1.0")
            pair = _read_receipt(root/"saved.json")
            with lock_input(case), lock_input(data):
                if pair != {p.name: _hash(p) for p in (case, data)}:
                    raise ValueError("checkpoint changed")
                post_start = time.monotonic_ns()
                settings.file.read_case_data(file_name=str(case))
                observation = []
                before = iteration_count(session, observation)
                if duct:
                    duct231.endpoint_reports(settings)
                from .native_reports import verify
                verify(settings,plan)
                values = settings.solution.report_definitions.compute(report_defs=plan["reports"])
                from .fluent_trace import extraction
                extraction(root, plan, pair, values)
                if not values:
                    raise ValueError("empty result reports")
                if duct:
                    identity["endpoints"] = duct231.endpoints(values, plan["duct"])
                after = iteration_count(session, observation)
                delta = None if None in (before, after) else after - before
                from .round_events import elapsed
                elapsed(root,"post-time.json",plan,post_start)
                publish(root/"readback.json", dict(raw=values, additional_iterations=delta,
                        counter_observations=observation, iterations_before=before, iterations_after=after, **identity))
                wait_for(root/"observed.json")
            return
        if mode != "solve":
            raise ValueError("unknown phase")
        with lock_input(root/"current.cas.h5"):
            if _hash(root/"current.cas.h5") != plan["case_sha256"]:
                raise ValueError("new case changed")
            if duct:
                session.tui.file.read_case(str(root/"current.cas.h5"))
            else:
                settings.file.read_case(file_name=str(root/"current.cas.h5"))
            from .native_reports import verify
            verify(settings,plan)
        if "urf" in plan:
            from .clinic_urf import verify_loaded
            import ansys.fluent.core as api
            identity.update(verify_loaded(session,plan,api.__version__))
        if duct:
            session.tui.mesh.check()
            init_start = time.monotonic_ns()
            duct231.initialize(session, plan)
        else:
            settings.mesh.check()
            init_start = time.monotonic_ns()
            settings.solution.initialization.hybrid_initialize()
        from .round_events import elapsed
        elapsed(root, "initialization-time.json", plan, init_start)
        publish(root/"ready.json", identity)
        release = wait_for(root/"release.json")
        if release["operation_id"] != plan["operation_id"] or time.time_ns() >= release["deadline_ns"]:
            raise TimeoutError("release unavailable")
        from .round_events import iterate, save231
        iterate(session, plan, root)
        save231(session, case, duct)
        publish(root/"saved.json", {p.name: _hash(p) for p in (case, data)})
        # Checkpoint immediately. Accounting failure must not trigger a new session.
        if not wait_for(root/"settled.json")["recorded"]:
            return
    finally:
        session.exit()
    # New interpreter and session, automatically within the same non-breakaway Job.
    subprocess.run(command("reopen"), check=True)


def validate(scope, current):
    if (scope["route"] != "fluent_pyfluent" or scope["operation"] != "solve"
            or scope["solver"] != "fluent"
            or current["operation_id"] != scope["operation_id"]
            or current["case_sha256"] != scope["model_sha256"]):
        raise ValueError("current operation mismatch")
    return validate_input(current, scope["output_root"])


def validate_input(current, output_root=None):
    if (current["round"] != 1 or current["origin"] != "NEW_FROM_PAPER"
            or current["case_sha256"] in current.get("historical_case_hashes", ())
            or type(current["iterations"]) is not int or current["iterations"] <= 0
            or not isinstance(current["reports"], list) or not current["reports"]
            or not all(isinstance(x, str) and x.strip() for x in current["reports"])):
        raise ValueError("expected current paper build and matching operation")
    if "profile" in current:
        from .duct231 import PROFILE, REPORTS
        if current["profile"] != PROFILE or current["reports"] != REPORTS:
            raise ValueError("unexpected reviewed case profile or report mapping")
        for key in ("Dh_m","Re","rho","mu","U_m_s","xi_out"):
            if not math.isfinite(current["duct"][key]) or current["duct"][key] <= 0:
                raise ValueError("invalid duct input")
    case = Path(current["case"])
    if (not case.is_absolute() or case.is_symlink() or not case.name.endswith(".cas.h5")
            or (output_root is not None and not case.resolve().is_relative_to(Path(output_root).resolve()))
            or _hash(case) != current["case_sha256"]):
        raise ValueError("current build mismatch")
    return case


def observe_reopen(job, folder, solve_pid):
    """Read once while the independent Python worker is live in the original Job."""
    from .windows_job import process_identity
    data = _read_receipt(folder/"readback.json")
    pid = data["pid"]
    if type(pid) is not int or pid <= 0 or pid in (solve_pid, job.pid) or pid not in job.member_pids():
        raise ValueError("unverified independent readback worker")
    birth = process_identity(pid)
    if birth is None or birth < job.created_at or not data["raw"]:
        raise ValueError("missing live readback identity or results")
    before, after = data["iterations_before"], data["iterations_after"]
    if any(n is not None and (type(n) is not int or n < 0) for n in (before, after)):
        raise ValueError("invalid iteration count")
    delta = None if None in (before, after) else after - before
    if delta not in (0, None) or data["additional_iterations"] != delta:
        raise ValueError("reopen changed iterations")
    return dict(data, created_at=birth, iteration_evidence="UNKNOWN" if delta is None else "MEASURED_ZERO")


def _wall_clock():
    """UTC nanoseconds for both deadline sampling and the actual stop receipt."""
    import sys
    if sys.platform != "win32" or sys.version_info >= (3, 13):
        return time.time_ns
    # Older Windows Python uses a tick-quantized wall clock. Pairing it
    # with QPC can misdate a stop even when QPC measured the full interval.
    import ctypes
    read = ctypes.WinDLL("kernel32").GetSystemTimePreciseAsFileTime
    read.argtypes = [ctypes.POINTER(ctypes.c_uint64)]
    read.restype = None

    def utc_ns():
        ticks = ctypes.c_uint64()
        read(ctypes.byref(ticks))
        return (ticks.value - 116444736000000000) * 100

    return utc_ns


def supervise(bridge, scope, run, job, folder, record, binding):
    """External to the solver. Native timer ends on return. Wall timer does not."""
    utc_ns = _wall_clock()
    owner = NativeOwnedController(job, job_id=binding["job_id"], now_ns=utc_ns,
                                  operation_id=scope["operation_id"], native_run_id=run)
    bridge.owned_stop = owner.owned_stop
    bridge.verify_terminal = owner.verify_terminal
    observe = bridge.observe_phase

    def phase_event(phase, original, run_id):
        if phase == "terminal":
            return dict(operation_id=original["operation_id"], native_run_id=run_id,
                        at_ns=bridge.now_ns(), evidence_sha256=owner.proof["evidence_sha256"])
        return observe(phase, original, run_id)

    bridge.observe_phase = phase_event
    stop = threading.Event()
    limit = scope["expires_ns"]
    # On Windows before Python 3.13 monotonic_ns can tick in ~16 ms
    # steps. Sample wall time first so pairing the clocks cannot shorten
    # the interval. The independent absolute limit remains in force.
    def ceiling(deadline):
        remaining = deadline - utc_ns()
        return time.perf_counter_ns() + remaining

    monotonic_limit = ceiling(limit)

    def expire():
        while not stop.is_set():
            left = min(limit-utc_ns(), monotonic_limit-time.perf_counter_ns())
            if left <= 0:
                owner.owned_stop(binding["job_id"], run)
                return
            stop.wait(min(.025, left/1e9))

    watchdog = threading.Thread(target=expire, daemon=True)
    watchdog.start()
    started = ended = False
    fresh = None
    settlement_error = None
    try:
        job.resume()
        while True:
            active = job.active()
            if active and not started and (folder/"ready.json").exists():
                # A Windows venv launcher may host a separate Python worker.
                solve_pid = read(folder/"ready.json")["pid"]
                if type(solve_pid) is not int or solve_pid not in job.member_pids():
                    raise ValueError("ready worker outside original job")
                binding["solve_worker_pid"] = solve_pid
                bridge.before_native_solve()
                _, attempt = bridge.clock.attempt(scope["operation_id"])
                first = attempt["start"]["at_ns"]
                limit = min(limit, first + FOUR_HOURS_NS)
                monotonic_limit = min(monotonic_limit, ceiling(limit))
                binding.update(first_submit_ns=first, deadline_ns=limit)
                binding["state"] = "SUBMISSION_BARRIER"
                publish(record, binding)
                if utc_ns() >= limit or owner.stop_requested_ns is not None:
                    raise TimeoutError("expired at start barrier")
                publish(folder/"release.json", dict(operation_id=scope["operation_id"], deadline_ns=limit))
                started = True
            if started and not ended and settlement_error is None and (folder/"returned.json").exists():
                binding["solve_return"] = read(folder/"returned.json")
                try:
                    bridge.native_solve_ended()
                    ended = True
                except Exception as error:
                    # Keep both existing watchdogs effective, wait only for owned exit.
                    settlement_error = error
                publish(folder/"settled.json", dict(operation_id=scope["operation_id"], recorded=ended))
            if ended and fresh is None and (folder/"readback.json").exists():
                fresh = observe_reopen(job, folder, solve_pid)
                binding["reopen"] = {k: fresh[k] for k in
                                     ("pid", "created_at", "additional_iterations", "iteration_evidence")}
                publish(folder/"observed.json", binding["reopen"])
            if not active:
                break
            time.sleep(.02)
        if settlement_error is not None:
            raise settlement_error
        if (not ended or job.exit_code() != 0 or owner.stop_requested_ns is not None
                or utc_ns() >= limit or time.perf_counter_ns() >= monotonic_limit):
            raise RuntimeError("owned job stopped or incomplete; reconcile original operation")
        saved = read(folder/"saved.json")
        if (fresh is None or saved != {n: _hash(folder/n) for n in ("result.cas.h5","result.dat.h5")}):
            raise ValueError("unverified independent readback")
        terminal = bridge.finalize()
        binding.update(state="CLOSED", terminal=terminal, proof=owner.proof)
        publish(record, binding)
        return dict(binding=binding, saved=saved, readback=fresh)
    except BaseException:
        bridge._stop()
        until = time.monotonic()+5
        while job.active() and time.monotonic() < until:
            time.sleep(.02)
        binding.update(state="RECONCILE", stop_requested_ns=owner.stop_requested_ns,
                       active=job.active(), solve_returned="solve_return" in binding,
                       end_recorded=ended, save_receipt_present=(folder/"saved.json").exists())
        publish(record, binding)
        raise
    finally:
        stop.set()
        watchdog.join()


def execute_round(*, bridge, scope, native_run_id, capability_receipt, current_round):
    """Installed resource host supplies the new case and its original operation."""
    from .windows_job import OwnedJob, lock_input
    import shutil
    op = scope["operation_id"]
    # The first operation owns this case even if a reconnect supplies a new run ID.
    key = content_digest([scope["resource_id"], scope["case_id"]])
    record = bridge.clock.path.with_name("round1-"+key+".json")
    if record.exists():
        previous = read(record)
        if previous["operation_id"] != op or previous["case_id"] != scope["case_id"]:
            raise ValueError("different original operation")
        if previous["case_sha256"] != scope["model_sha256"]:
            raise ValueError("case changed under existing operation")
        return dict(existing=True, execution_performed=False, binding=previous)
    case = validate(scope, current_round)
    require_verified(bridge.authority, "native_solve_adapter_instance",
                     {"scope": scope, "capability": capability_receipt, "current_round": current_round})
    import tempfile
    folder = None

    def stage():
        nonlocal folder
        folder = Path(tempfile.mkdtemp(prefix="round1-", dir=scope["output_root"]))
        target = folder/"current.cas.h5"
        with lock_input(case):
            shutil.copyfile(case, target)
        if _hash(target) != current_round["case_sha256"]:
            raise ValueError("changed staged input")
        publish(folder/"plan.json", current_round)

    try:
        claim = bridge.reserve(scope, native_run_id=native_run_id, capability_receipt=capability_receipt,
                               round_launch=True, stage_inputs=stage)
    except BaseException:
        if folder is not None:
            shutil.rmtree(folder)
        raise
    # Keep the claim reserved until the suspended Job exists. No automatic replay.
    try:
        job = OwnedJob(command("solve"), str(folder), before_create=lambda: None)
    except BaseException:
        publish(record, dict(operation_id=op, case_id=scope["case_id"], native_run_id=native_run_id,
                             job_id=claim["job_id"], case_sha256=current_round["case_sha256"],
                             folder=str(folder), state="RECONCILE", phase="CREATE_JOB"))
        raise
    try:
        binding = dict(operation_id=op, case_id=scope["case_id"], native_run_id=native_run_id,
                       host=socket.gethostname(), job_id=claim["job_id"], job_root_pid=job.pid,
                       created_at=job.created_at, supervisor_pid=os.getpid(), state="BOUND",
                       launch_sha256=capability_receipt["launch_sha256"],
                       case_sha256=current_round["case_sha256"], folder=str(folder))
        publish(record, binding)
        bridge.begin_preparation()
        return supervise(bridge, scope, native_run_id, job, folder, record, binding)
    finally:
        job.close()

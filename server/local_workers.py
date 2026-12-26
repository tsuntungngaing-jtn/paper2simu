"""Fixed ordinary workers. No CLI command strings or plugin callbacks in case data."""
import os
from pathlib import Path
import subprocess
import sys
import time

from . import fluent_round as fr
from .comsol_java import JavaWorker


def command(mode):
    root = str(Path(__file__).resolve().parents[1])
    return [sys.executable, "-I", "-B", "-c",
            "import sys;sys.path.insert(0,sys.argv[1]);"
            "from server.local_workers import worker;worker(sys.argv[2])", root, mode]


def release(plan, **identity):
    fr.publish(Path("ready.json"), dict(pid=os.getpid(), **identity))
    record = fr.wait_for(Path("release.json"))
    if record["operation_id"] != plan["operation_id"] or time.time_ns() >= record["deadline_ns"]:
        raise TimeoutError("missing or expired local release")
    return record["deadline_ns"]


def returned(start):
    fr.publish(Path("returned.json"), dict(at_ns=time.time_ns(),
                                         iterate_elapsed_ns=time.monotonic_ns()-start))


class LocalJava(JavaWorker):
    """Reuse R3's native protocol under the supervising process's entire Job."""
    def send(self,command):
        c=getattr(self,"transient",None)
        if command=="PREPARE" and c:
            kind = "PREPARE_PHASE" if "phase" in c else "PREPARE_TIME"
            super().send("PREPARE_ADAPT" if "in_segment" in c else kind)
            from .numerical import wire
            data=wire(c)
            if "phase" in c:
                from .phase_restart import wire as phase_wire
                data+="\n"+phase_wire(c)
            elif "in_segment" in c:
                trial=c["in_segment"]
                data+=f"\n{trial['collapse_s']} {trial['retry_initial_s']}"
            self.process.stdin.write((data+"\n").encode("utf8"))
            self.process.stdin.flush()
            return
        super().send(command)

    def claim(self, phase):
        self.record(phase.upper())

    def bind_child(self):
        import win32job
        return bool(win32job.IsProcessInJob(int(self.process._handle), None))

    def now_ns(self):
        return time.monotonic_ns()

    def stop(self):
        if self.process is not None and self.process.poll() is None:
            self.process.kill()

    def recheck(self):
        if self.now_ns() >= self.scope["expires_ns"]:
            raise TimeoutError("local case deadline")


def comsol(plan, *, independent=False):
    c=plan.get("transient",{})
    if "phase" in c:
        from .windows_job import lock_input
        from .phase_restart import source
        with lock_input(Path(c["phase"]["file"])):
            source(plan)
            return _comsol(plan,independent)
    return _comsol(plan,independent)


def _comsol(plan,independent):
    from .local_research import discover, recipe_files
    from .fluent_round import FOUR_HOURS_NS
    # Preparation has its own guard. It does not consume the case's submission window.
    scope = dict(operation_id=plan["operation_id"], output_root=str(Path.cwd()),
                 expires_ns=time.monotonic_ns()+FOUR_HOURS_NS)
    recipe = Path("NativeRecipe.java")
    if fr._hash(recipe) != plan["case_sha256"]:
        raise ValueError("recipe changed")
    native = LocalJava(None,scope,Path.cwd().name,discover(plan.get("root")),1,
                       recipe_files(recipe),None)
    try:
        if "transient" in plan:
            from .transient import contract
            native.transient=contract(plan)
        native.prepare_held()
        if independent:
            from .managed_job import compile_reader
            compile_reader(native)
        native.deadline.cancel()
        native.deadline.join()
        deadline = release(plan,java_pid=native.process.pid,folder=str(native.folder))
        if independent:
            native.record("RELEASE_OBSERVED")
        native.scope["expires_ns"] = time.monotonic_ns()+deadline-time.time_ns()
        start = time.monotonic_ns()
        if "transient" in plan:
            from .transient import advance
            if native.phase!="held":
                raise RuntimeError("held study required")
            native.claim("running")
            native.phase="solving"
            last=advance(native,plan,deadline)
            fr.publish(Path("returned.json"),dict(at_ns=time.time_ns(),transient=last,
                iterate_elapsed_ns=time.monotonic_ns()-start))
        else:
            native.solve_once()
            returned(start)
        from .round_events import elapsed
        post_start = time.monotonic_ns()
        native.save_and_close()
        if independent:
            native.record("MODEL_SAVED")
            from .managed_job import reopen
            reopen(native)
            native.record("READER_RETURNED")
        elapsed(Path.cwd(),"post-time.json",plan,post_start)
        fr.wait_for(Path("settled.json"))
    finally:
        native.close_pipes()


def fluent_modern(plan, mode):
    import ansys.fluent.core as pf
    from .windows_job import lock_input
    root = Path.cwd()
    output = root/"result.cas.h5"
    target = plan["version"]
    from .clinic_urf import PROFILES
    if target=="25.2" and getattr(pf,"__version__",None)!=PROFILES[target][1]:
        raise ValueError("Fluent 25.2 requires the reviewed PyFluent 0.40.1 environment")
    session = pf.launch_fluent(product_version=target, mode="solver", dimension=3,
        precision="double", processor_count=1, ui_mode="no_gui", cwd=str(root),
        start_timeout=90, start_watchdog=False)
    try:
        settings = session.settings
        from .clinic_urf import ALIASES,release as canonical_release
        observed=session.get_fluent_version()
        version=str(observed)
        vendor_label=canonical_release(observed)!=version
        if canonical_release(observed) not in ALIASES[target]:
            raise ValueError("unexpected Fluent version")
        if mode == "reopen":
            with lock_input(output), lock_input(root/"result.dat.h5"):
                pair = fr._read_receipt(root/"saved.json")
                if pair != {n:fr._hash(root/n) for n in ("result.cas.h5","result.dat.h5")}:
                    raise ValueError("checkpoint changed")
                post_start = time.monotonic_ns()
                settings.file.read_case_data(file_name=str(output))
                observation = []
                before = fr.iteration_count(session, observation)
                from .native_reports import verify
                verify(settings,plan)
                values = settings.solution.report_definitions.compute(report_defs=plan["reports"])
                from .fluent_trace import extraction
                extraction(root, plan, pair, values)
                after = fr.iteration_count(session, observation)
                delta = None if None in (before,after) else after-before
                from .round_events import elapsed
                elapsed(root,"post-time.json",plan,post_start)
                identity = dict(version=canonical_release(observed),version_display=version) if vendor_label else dict(version=version)
                fr.publish(root/"readback.json", dict(pid=os.getpid(),**identity,raw=values,
                           counter_observations=observation, iterations_before=before,iterations_after=after,additional_iterations=delta))
                fr.wait_for(root/"observed.json")
            return
        case = root/"current.cas.h5"
        with lock_input(case):
            if fr._hash(case) != plan["case_sha256"]:
                raise ValueError("case changed")
            settings.file.read_case(file_name=str(case))
            from .native_reports import verify
            verify(settings,plan)
        from .clinic_urf import verify_loaded
        urf=verify_loaded(session,plan,getattr(pf,"__version__",None))
        settings.solution.initialization.hybrid_initialize()
        release(plan,version=version,**urf)
        from .round_events import iterate
        iterate(session, plan, root)
        settings.file.write_case_data(file_name=str(output))
        fr.publish(root/"saved.json",{n:fr._hash(root/n) for n in ("result.cas.h5","result.dat.h5")})
        fr.wait_for(root/"settled.json")
    finally:
        session.exit()
    subprocess.run(command("reopen"),check=True)


def worker(mode):
    plan = fr.read(Path.cwd()/"plan.json")
    try:
        if plan["solver"] == "comsol":
            if mode == "independent":
                comsol(plan, independent=True)
            else:
                comsol(plan)
        elif plan["version"] in ("24.2","25.2"):
            fluent_modern(plan,mode)
        else:
            fr.worker(mode)
    except BaseException:
        import traceback
        Path(mode+"-error.log").write_text(traceback.format_exc(), encoding="utf8")
        raise

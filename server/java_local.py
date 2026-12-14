"""One-shot Windows endpoint for an independently allocated, fresh baseline test.

The local administrator is the trust boundary. Never adopt a production case,
existing job, strict task or occupied allocation through this endpoint.
"""
import json
import os
from pathlib import Path
import socket
import sys
import time

from scripts.check_comsol_java import sources, fingerprint, tools, java_environment
from .comsol_java import execute_java, ROUTE, file_hash
from .coordination import Coordinator

from .native_execution_bridge import NativeExecutionBridge
from .native_owned_controller import NativeOwnedController
from .pc10_native_policy import protected, windows_admin, read_ref, durable, require
from .persistent_native_clock import PersistentNativeClock
from .review_authority import ReviewAuthority, content_digest
from .runtime import Runtime

NS = 10**9


def identity(root):
    java = tools(root)
    return dict(host=socket.gethostname(), python=str(Path(sys.executable).resolve()),
                java_sha256=file_hash(java/"java.exe"), javac_sha256=file_hash(java/"javac.exe"),
                source_sha256=fingerprint(sources()), root=str(Path(root).resolve(strict=True)))


def validate(p, machine, peer, now):
    required = {"schema","identity","owner_sid","operation_id","resource_id","case_id",
                "coordination_db","audit_dir","output_root","cores","expires_ns","budget_seconds",
                "profile","mode","review","history","independent_veto","human_hold","strict_required",
                "license_evidence","allocation_evidence","capability_evidence"}
    require(set(p)==required and p["schema"]=="independent-java-test/1","exact independent test policy required")
    require(p["identity"]==machine and p["owner_sid"]==peer["sid"],"wrong device, sources or owner")
    require(p["profile"]=="BASELINE_SINGLE_WRITER" and p["mode"]=="SUPERVISED"
            and p["review"]=="ADVISORY" and p["strict_required"] is False
            and p["independent_veto"] is False and p["human_hold"] is False
            and p["history"]==[], "only a fresh separately approved baseline test is supported")
    for k in ("operation_id","resource_id","case_id"):
        require(isinstance(p[k],str) and p[k].strip(), "original identity required")
    require(type(p["expires_ns"]) is int and now < p["expires_ns"]
            and type(p["budget_seconds"]) is int and p["budget_seconds"]>0,
            "expired or missing original budget")
    java_environment(machine["root"],p["cores"])


def evidence(p, sid):
    for kind, state in (("license_evidence","COMMERCIAL_ENTITLEMENT_VERIFIED"),
                        ("allocation_evidence","DEDICATED_NEW_TEST_ONLY"),
                        ("capability_evidence","OWNED_JAVA_PHASE_STOP_VERIFIED")):
        row = read_ref(p[kind],sid)
        require(row.get("decision")==state and row.get("expires_ns")==p["expires_ns"]
                and row.get("binding_sha256")==content_digest({k:v for k,v in p.items()
                      if k not in {"license_evidence","allocation_evidence","capability_evidence"}})
                and isinstance(row.get("records"),list) and row["records"],
                "original administrator evidence required for "+kind)
        for ref in row["records"]:
            require(file_hash(protected(ref["path"],sid))==ref["sha256"], "evidence changed")


class Job:
    """Assign only the new held JVM. Never attach to an existing COMSOL session."""
    def __init__(self, child):
        import win32job as jobs
        from .a04_windows_peer import local_process_identity
        self.child = child
        self.pid = child.pid
        self.created_at = local_process_identity(child.pid)["birth_ns"]
        self.handle = jobs.CreateJobObject(None,None)
        level = jobs.JobObjectExtendedLimitInformation
        info = jobs.QueryInformationJobObject(self.handle,level)
        info["BasicLimitInformation"]["LimitFlags"] |= jobs.JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
        jobs.SetInformationJobObject(self.handle,level,info)
        jobs.AssignProcessToJobObject(self.handle,int(child._handle))
        require(self.active()==1, "expected exactly the held JVM")

    def active(self):
        import win32job as jobs
        return jobs.QueryInformationJobObject(self.handle,jobs.JobObjectBasicAccountingInformation)["ActiveProcesses"]

    def terminate(self):
        import win32job
        win32job.TerminateJobObject(self.handle,1)

    def exit_code(self):
        return self.child.poll()


def observe_local():
    from .current_resource_admission import observe_local as observe
    return observe()


def idle():
    processes = observe_local()["processes"]
    require(isinstance(processes,list) and processes, "actual process inventory unavailable")
    for process in processes:
        name = process["Name"].lower()
        if name.startswith("comsol") or name in ("java.exe","javaw.exe") and (
                "nativecomsol" in (process.get("CommandLine") or "").lower()
                or "comsol" in (process.get("ExecutablePath") or "").lower()):
            raise PermissionError("dedicated allocation occupied; no attach or termination")


def run(path):
    peer = windows_admin()
    sid = peer["sid"]
    path = protected(path,sid)
    original = path.read_bytes()
    p = json.loads(original)
    root = p["identity"]["root"]
    machine = identity(root)
    validate(p,machine,peer,time.time_ns())
    evidence(p,sid)
    idle()
    output = protected(p["output_root"],sid)
    audit = protected(p["audit_dir"],sid)
    db = protected(p["coordination_db"],sid)
    require(output.is_dir() and audit.is_dir() and not any(output.iterdir()) and not any(audit.iterdir())
            and not output.is_relative_to(audit) and not audit.is_relative_to(output),
            "empty, distinct, dedicated output and audit directories required")
    runtime = Runtime(output_root=output)
    require(not runtime.require_a04_gate and runtime.tool_role=="operator"
            and not runtime.case_clock_required and not runtime.legacy_isolated_migration
            and not runtime.reconciliation_trust and runtime.resource_id in (None,p["resource_id"])
            and runtime.coordination_path in (None,str(db)),
            "existing runtime requirements cannot be replaced")
    runtime.resource_id, runtime.coordination_path = p["resource_id"],str(db)
    c = Coordinator(db,runtime.resource_id)
    require(set(c.roots())=={output} and not c.inspect() and c.case(p["case_id"]) is None,
            "original empty, already registered test allocation required")
    plan = content_digest(p)
    run_id = p["operation_id"]
    actor = dict(actor_id=sid,session_id=str(peer["pid"]),endpoint_id=machine["host"])
    scope = dict(**actor,operation_id=run_id,case_id=p["case_id"],resource_id=p["resource_id"],
                 operation="solve",solver="comsol",route=ROUTE,output_root=str(output),
                 model_sha256=machine["source_sha256"],plan_sha256=plan,expires_ns=p["expires_ns"])
    observed = dict(**actor,os_identity=sid,process_id=peer["pid"],process_created_ns=peer["birth_ns"],
                    role="SINGLE_EXECUTOR")
    cap = dict(route=ROUTE,phase_barrier="VERIFIED",owned_stop="VERIFIED",independent_watchdog="VERIFIED",
               budget_mode="NATIVE_SOLVE_TIME",lifecycle_sha256=machine["source_sha256"],
               host_binding_sha256=plan,evidence_sha256=p["capability_evidence"]["sha256"])
    st = db.stat()
    contract = dict(resource_id=p["resource_id"],case_id=p["case_id"],budget_seconds=p["budget_seconds"],
                    contract_sha256=plan,history=p["history"],coordinator_identity=content_digest(
                        dict(path=str(db),device=st.st_dev,inode=st.st_ino,resource_id=p["resource_id"])))
    controller = None
    recorded = {}
    last_observation = None

    def live():
        require(protected(path,sid).read_bytes()==original and windows_admin()==peer
                and time.time_ns()<p["expires_ns"],"original approval expired or changed")
        evidence(p,sid)

    def observe(s, actual_peer):
        nonlocal last_observation
        live()
        require(s==scope and actual_peer==observed, "unbound local request")
        last_observation = dict(solver="comsol",operation="solve",execution_profile=p["profile"],
            execution_mode=p["mode"],profile_authorization="VERIFIED",strict_required=False,
            strict_runtime=False,writer="SINGLE_EXECUTOR",writer_isolation="VERIFIED_SINGLE_WRITER",
            task_open=True,human_hold=False,independent_veto=False,review_requirement=p["review"],
            original_job_state="VERIFIED_NOT_SUBMITTED",resource_admission="VERIFIED",clock_phase="OPEN",
            remaining_seconds=clock.status()["remaining_settled_ns"]/NS,require_hard_deadline=True,
            budget_mode="NATIVE_SOLVE_TIME",routes={ROUTE:dict(cap,state="VERIFIED",operations=["solve"],
                native_solve_clock="VERIFIED_PERSISTENT_PHASE_STOP",hard_deadline="VERIFIED_ISOLATED")})
        return dict(last_observation)

    def verify(kind,data):
        if kind=="native_clock_initialize":
            return data==contract
        if kind=="native_clock_event":
            phase = data["phase"]
            if data["contract_sha256"]!=plan:
                return False
            if phase=="reserve" and phase not in recorded:
                row=c.get(operation_id=run_id)
                event=data["event"]
                if not row or row["state"]!="reserved" or row["request"]["scope"]!=scope or row["job_id"]!=event["claim_id"]:
                    return False
                recorded[phase]=dict(event)
                durable(audit/"reserve.json",event)
            return recorded.get(phase)==data["event"]
        if kind=="native_solve_terminal":
            return controller is not None and data=={"scope":scope,"proof":controller.proof}
        live()
        if kind=="native_baseline_solve_grant":
            return data==dict(binding=dict(scope=scope,peer=observed,profile=p["profile"]),
                              observation=last_observation)
        if kind in ("native_solve_route_enrollment","native_solve_adapter_instance"):
            return data==dict(scope=scope,capability=cap)
        if kind=="comsol_java_lifecycle":
            if controller is None:
                idle()
            return data==dict(scope=scope,root=root,cores=p["cores"],source_sha256=machine["source_sha256"])
        return False

    def bind(child,row,native_run):
        nonlocal controller
        require(controller is None and row["operation_id"]==run_id==native_run,"single launch only")
        controller=NativeOwnedController(Job(child),job_id=row["job_id"],operation_id=run_id,native_run_id=run_id)
        durable(audit/"child.json",dict(pid=child.pid,created=controller.job.created_at))
        return True

    def stop(job,native_run):
        if controller is not None:
            controller.owned_stop(job,native_run)

    def terminal(s,row,native_run):
        proof=controller.verify_terminal(s,row,native_run)
        require(proof["exit_code"]==0 and proof["stop_requested_ns"] is None,"owned worker failed")
        return proof

    def phase(name,s,native_run):
        require(s==scope and native_run==run_id and name not in recorded,"unexpected native phase")
        at=time.time_ns()
        if name=="terminal":
            obs=controller.proof
            sha=obs["evidence_sha256"]
        else:
            require(controller.job.active()>0,"JVM exited before phase observation")
            obs=dict(phase=name,pid=controller.job.pid,at_ns=at,run=run_id)
            sha=content_digest(obs)
        event=dict(operation_id=run_id,native_run_id=run_id,at_ns=at,evidence_sha256=sha)
        durable(audit/(name+".json"),dict(observation=obs,event=event))
        recorded[name]=dict(event)
        return event

    live()
    durable(audit/"original.json",p)
    auth=ReviewAuthority(plan,plan,verify)
    clock=PersistentNativeClock(audit/"native-clock.sqlite3",auth)
    clock.initialize(contract)
    bridge=NativeExecutionBridge(runtime=runtime,clock=clock,authority=auth,observe_peer=lambda:dict(observed),
        observe_phase=phase,observe_baseline=observe,owned_stop=stop,verify_terminal=terminal)
    try:
        return execute_java(bridge=bridge,scope=scope,native_run_id=run_id,capability_receipt=cap,
                            root=root,cores=p["cores"],bind_owned=bind)
    finally:
        runtime.executor.shutdown()
        if controller is not None:
            controller.job.handle.Close()

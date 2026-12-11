"""Production composition entry with real ledgers/crypto, controlled OS/provider/vendor."""
import base64
import hashlib
import json
import os
import socket
from datetime import datetime, timezone
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import time
from unittest import TestCase
from unittest.mock import patch

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat

from server import ua_production_host as host
from server.a04_pipe_host import audit_event
from server.autonomous_a04_review import KINDS, NATIVE_SCHEMA, review_and_sign
from server.coordination import Coordinator, CoordinationError, initialize
from server.historical_evidence import canonical
from server.host_gateway import HostGateway
from server.native_owned_controller import NativeOwnedController
from server.native_solve_accounting import NS
from server.orchestrator import ClosedLoopController
from server.pc10_host_primitives import sha_file, source_digest
from server.persistent_native_clock import PersistentNativeClock
from server.review_authority import ReviewAuthority, content_digest
from server.runtime import Runtime
from server.ua_case_cycle import SCHEMA

H="a"*64
# Retain actual wall time even when controlled native solver time is patched.
WALL_TIME_NS=time.time_ns


class ProductionComposition(TestCase):
    def setUp(self):
        temp=TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root=Path(temp.name).resolve()
        self.out=self.root/"out";self.out.mkdir()
        self.audit=self.root/"audit";self.audit.mkdir()
        self.clock_audit=self.root/"clock-evidence";self.clock_audit.mkdir()
        self.cases=self.root/"cases";self.cases.mkdir()
        self.reviews={r:self.root/r for r in KINDS}
        for p in self.reviews.values(): p.mkdir()
        self.c=Coordinator(self.root/"coord.sqlite3","resource")
        initialize(self.c.path,self.c.resource_id,[self.out])
        env=patch.dict(os.environ,{"PAPER2SIMU_COORDINATION_DB":str(self.c.path),
            "PAPER2SIMU_RESOURCE_ID":"resource","COMSOL_TOOL_ROLE":"operator",
            "PAPER2SIMU_REQUIRE_A04_GATE":"1","PAPER2SIMU_LEGACY_ISOLATED_MIGRATION":"0",
            "COMSOL_MAX_SUBMISSIONS":"unlimited"},clear=False)
        env.start();self.addCleanup(env.stop)
        self.runtime=Runtime(output_root=self.out)
        self.addCleanup(self.runtime.executor.shutdown)
        self.now=time.time_ns()
        self.admin="S-1-5-21-500"
        self.identity=dict(sid="S-1-5-21-1004",pid=os.getpid(),birth_ns=self.now-NS)
        self.peer=dict(role="A04",actor_id="writer",session_id="session",endpoint_id="endpoint",
                       os_identity=self.identity["sid"],process_id=self.identity["pid"],
                       process_created_ns=self.identity["birth_ns"])
        self.started_calls=[]; self.waits=[]; self.workers=[]; self.authority_checks=[]
        self.gateway_opened=[]
        self.pending_rosters={}
        self.deny_project=False;self.deny_role=None;self.missing_signer=None;self.force_stop=False
        self.deny_index=False
        self.commissioning_ref=None
        self.live_exchange=None
        self.deny_live_project=False
        self.preparation_ns=20*NS
        self.live_resource_change=False
        self.authority=ReviewAuthority(H,H,self.verify)
        model=self.root/"original.mph";model.write_bytes(b"controlled original model")
        self.python=Path(sys.executable).resolve(strict=True)
        self.source=source_digest()
        self.scope=dict(resource_id="resource",case_id="case",operation_id="op",solver="comsol",
                        route="comsol_java_mph",operation="solve",model_sha256=sha_file(model),
                        output_root=str(self.out),actor_id="writer",session_id="session",plan_sha256=H,
                        expires_ns=self.now+1000*NS,endpoint_id="endpoint")
        self.cap=dict(route=self.scope["route"],phase_barrier="VERIFIED",owned_stop="VERIFIED",
                      independent_watchdog="VERIFIED",budget_mode="NATIVE_SOLVE_TIME",
                      evidence_sha256=H,ua_contract="UA-20261208",phase_protocol="OBSERVED_HELD_CALL")
        self.review_scope=dict(self.scope,native_run_id="run",capability_sha256=content_digest(self.cap),
                               native_peer=self.peer)
        self.policy=dict(schema=NATIVE_SCHEMA,execution_mode="UNATTENDED",human_hold=False,
            resource_id="resource",endpoint_id="endpoint",case_id="case",plan_sha256=H,
            output_root=str(self.out),a04_peer=dict(role="A04",worker_id="writer",session_id="session",
                endpoint_id="endpoint",**self.identity),
            reviewer_sids={"A05":"S-1-5-21-1005","A07":"S-1-5-21-1007"},
            service_sids={"A05":"S-1-5-21-2005","A07":"S-1-5-21-2007"},
            principals={"A05":"review5","A07":"review7"},expires_ns=self.scope["expires_ns"],
            max_grant_ns=300*NS,scopes=[content_digest(self.review_scope)])
        self.keys={r:Ed25519PrivateKey.generate() for r in KINDS}
        trust=dict(resource_id="resource",endpoint_id="endpoint",
            reviewers={self.policy["principals"][r]:dict(kind=KINDS[r],public_key=base64.b64encode(
                self.keys[r].public_key().public_bytes(Encoding.Raw,PublicFormat.Raw)).decode()) for r in KINDS})
        policy_path=self.write("policy.json",self.policy);trust_path=self.write("trust.json",trust)
        registry=self.write("a04.json",[dict(self.policy["a04_peer"],expires_ns=self.scope["expires_ns"])])
        self.ids=("condensation_rate","total_heat","sensible_heat","latent_ratio","remaining_potential","latent_heat")
        spec=dict(ua_contract="UA-20261208",execution_profile="STRICT_MULTI_AGENT",
            review_requirement="INDEPENDENT_REQUIRED",interaction_mode="AI_ONLY",current_task="solve",
            exploration_policy=dict(mode="UNATTENDED_CONDITIONAL",authorization_ref="controlled",max_candidates=1),
            missing_information=[dict(quantity_id="T",description="unknown boundary",kind="paper_boundary",
                unit="K",affects=["solve","claim_validation"])],
            acceptance_spec=dict(criteria=[dict(id=q,metric="relative_error",reference=100,tolerance=.15,unit="1")
                                           for q in self.ids]))
        assignment=dict(quantity_id="T",value=100,unit="K",origin="assumption",range=[80,100],
            basis="controlled hypothesis",constraints=["positive"],evidence_refs=["controlled"],
            falsifier="temperature mismatch",calibration_refs=[],validation_refs=[])
        self.summary=self.root/"summary.json"
        trial=dict(scope=self.scope,capability=self.cap,native_run_id="run",assignments=[assignment],
                   summary_path=str(self.summary))
        self.clock=PersistentNativeClock(self.root/"clock.sqlite3",self.authority,now_ns=lambda:self.now)
        st=self.c.path.stat()
        self.contract=dict(case_id="case",resource_id="resource",budget_seconds=14400,
            contract_sha256=H,history=[],coordinator_identity=content_digest(dict(path=str(self.c.path),
                  device=st.st_dev,inode=st.st_ino,resource_id="resource")))
        self.clock.initialize(self.contract)
        self.project=dict(schema=SCHEMA,project_id="controlled",plan_sha256=H,resource_id="resource",
            controller_root=str(self.cases),expires_ns=self.scope["expires_ns"],cases=[dict(case_id="case",
            spec=spec,clock_path=str(self.clock.path),clock_contract_sha256=H,trials=[trial])])
        raw_phase=self.write("phase-observation.json",{"controlled":True})
        phase=self.write("phase.json",dict(method="COMSOL_RUNALL_CALL",decision="ORIGINAL_CONTRACT_PHASE_VERIFIED",
            production_mph_sha256=self.scope["model_sha256"],contract_sha256=H,source_sha256=self.source,
            worker_python_sha256=sha_file(self.python),fixture_digests=[H,H],vendor_build="controlled-build",
            production_solver_tag="sol1",reviewer="controlled-reviewer",
            phase_observations=[dict(path=str(raw_phase),sha256=sha_file(raw_phase))]))
        self.gateways={};bindings={};renewal={}
        for role in KINDS:
            work=self.root/("work-"+role);work.mkdir()
            enrollment=dict(host_id="host-"+role,provider_id="codex-app-server",provider_instance="p-"+role,
                roles=[role],native_writes=False,provider_acl="READ_ONLY_ENFORCED",expires_at=time.time()+1000)
            b=dict(task_id="task",plan_sha256=H,dispatch_id="dispatch-"+role,operation_id="op",
                   host_id=enrollment["host_id"],host_enrollment_sha256=content_digest(enrollment),
                   role=role,scope="independent_review")
            b["idempotency_key"]=content_digest({k:b[k] for k in ("task_id","plan_sha256","dispatch_id","operation_id","host_id")})
            prompt=role+" Review exact scope and submit through a04_submit_independent_review: "+canonical(self.review_scope).decode()
            bindings[role]=b
            b2=dict(b,dispatch_id="renewal-"+role)
            b2["idempotency_key"]=content_digest({k:b2[k] for k in ("task_id","plan_sha256","dispatch_id","operation_id","host_id")})
            renewal[role]=b2
            prompt2=prompt+" independently re-review before release"
            client=self.provider(role,prompt,prompt2)
            self.gateways[role]=HostGateway(self.root/("gateway-"+role+".db"),enrollment=enrollment,
                roster={b["idempotency_key"]:dict(binding=b,prompt=prompt),
                        b2["idempotency_key"]:dict(binding=b2,prompt=prompt2)},authority=self.authority,
                client=client,cwd=work,receipt_key=role.encode()*16)
        prep=dict(model_path=str(model),mph_sha256=self.scope["model_sha256"],study_tag="std1",
            output_root=str(self.out),result_path=str(self.out/"result.mph"),version="6.4",cores=1,
            progress_path=str(self.out/"progress.log"),parameter_updates={"T0":"100[K]"},
            qoi_readbacks={q:dict(expression=q,unit="1",dataset_tag="dset1",solution_tag="sol1",inner=1,outer=1)
                           for q in self.ids})
        evidence=dict(path=str(raw_phase),sha256=sha_file(raw_phase))
        self.resource_observation=dict(boot=datetime.fromtimestamp(1000,timezone.utc).isoformat(),
            processes=[dict(ProcessId=999999,Name="System")],
            services=[dict(Name="Legacy",State="Stopped",StartMode="Disabled")],tasks=[])
        self.resource=self.write("resource.json",dict(resource_id="resource",host=socket.gethostname(),
            administrator_sid=self.admin,disposition="EXCLUSIVE_ADMITTED",roots=[str(self.out)],
            observations=[evidence],current_admission=dict(schema="current-resource-admission/1",
                epoch_id="controlled",resource_id="resource",host=socket.gethostname(),roots=[str(self.out)],
                operation_ids=["op"],license_type="CPU_LOCKED",license_evidence=[evidence],
                coverage_evidence=[evidence],excluded_entries=[dict(entry_id="legacy",kind="WINDOWS_SERVICE",
                    name="Legacy",command_fragments=["legacy.py"],evidence=[evidence])],records=[])))
        recovery_keys={r:Ed25519PrivateKey.generate() for r in ("independent_reviewer","resource_admin")}
        recovery=self.write("recovery-trust.json",dict(host_id=socket.gethostname().casefold(),
            resource_id="resource",principals={r:dict(role=r,public_key=base64.b64encode(
                k.public_key().public_bytes(Encoding.Raw,PublicFormat.Raw)).decode()) for r,k in recovery_keys.items()}))
        self.config=dict(schema=host.SCHEMA,project=self.project,worker_python=str(self.python),
            recovery_trust=dict(path=str(recovery),sha256=sha_file(recovery)),
            resource_receipt=dict(path=str(self.resource),sha256=sha_file(self.resource)),
            worker_python_sha256=sha_file(self.python),source_sha256=self.source,a04_registry=str(registry),
            operations={"op":dict(preparation=prep,parameter_bindings={"T":{"name":"T0","unit":"K"}},
                phase_review=dict(path=str(phase),sha256=sha_file(phase)),review_policy=str(policy_path),
                review_trust=str(trust_path),review_audits={k:str(v) for k,v in self.reviews.items()},
                review_bindings=[bindings,renewal],audit_root=str(self.audit),clock_evidence_root=str(self.clock_audit))})
        self.config_path=self.write("host.json",self.config)

    def write(self,name,data):
        path=self.root/name
        path.write_bytes(canonical(data))
        return path

    def verify(self,kind,payload):
        self.authority_checks.append(kind)
        if kind=="native_solve_terminal" and getattr(self,"deny_terminal",False):
            return False
        if kind=="ua_original_native_result" and (
                {"save_failure","solve_failure"} & payload["summary"].keys()):
            summary=payload["summary"]
            owned=summary["owned_terminal"]
            terminal=payload["terminal"]
            expected_exit=124 if "solve_failure" in summary else 1
            return (summary["saved"] is None and summary["observations"]=={}
                    and summary["artifacts"]==[] and owned["exit_code"]==expected_exit
                    and owned["active_processes"]==0
                    and terminal["owned_evidence_sha256"]==owned["evidence_sha256"]
                    and payload["phases"]["terminal"]["evidence_sha256"]==
                        terminal["evidence_sha256"]==payload["reference"]["sha256"])
        if self.commissioning_ref is not None:
            from server.ua_commissioning_authority import KINDS as FIXED
            if kind in FIXED:
                return False  # actual protected verifier must supply fixed decisions
        if kind=="ua_project_grant_live" and self.deny_live_project:
            return False
        if kind=="ua_project_cycle" and self.deny_project:
            return False
        if kind=="index_delta_approval" and self.deny_index:
            return False
        if kind=="native_clock_initialize":
            return payload==self.contract
        if kind=="native_clock_event":
            path=self.clock_audit/("clock-"+content_digest(payload)+".json")
            if not path.is_file(): return False
            raw=json.loads(path.read_bytes())
            return (raw["payload"]==payload and raw["host"]["sid"]==self.identity["sid"]
                    and content_digest(raw["observation"])==payload["event"]["evidence_sha256"])
        if kind=="ua_native_independent_review_record":
            return (payload["provider_receipt"]["host_binding"]["role"]==payload["role"]
                    and len(payload["independent_provider_identities"])==2
                    and payload["audit"]["response"]["review_record"]["reviewer_peer"]["sid"]==
                        self.policy["reviewer_sids"][payload["role"]])
        # Controlled independent authority for all other fixture enrollment,
        # actual deployment/isolation and phase approvals, NOT production.
        return True

    def provider(self,role,prompt,prompt2):
        outer=self
        class ControlledProvider:
            def __init__(self):
                self.count=0
                self.inputs={}
                self.decisions={}
            def close(self): pass
            def start_thread(self,cwd):
                self.count+=1
                outer.started_calls.append(role)
                return "thread-"+role+"-"+str(self.count)
            def start_turn(self,thread,input_text):
                if input_text not in (prompt,prompt2): raise AssertionError("immutable input changed")
                self.inputs[thread]=input_text
                return "turn-"+thread
            def wait_terminal(self,thread,turn):
                outer.waits.append(role)
                # Gateway start_intent uses the real wall clock even in
                # this controlled fixture. A slow Windows CI setup must not
                # make the simulated signer timestamp predate that intent.
                outer.now=max(outer.now,WALL_TIME_NS())+NS
                decision=dict(decision="DENY" if outer.deny_role==role else "ALLOW",
                    scope_sha256=content_digest(outer.review_scope),
                    reason="controlled role decision "+thread,evidence_sha256=[H])
                if outer.missing_signer!=role:
                    peer=dict(role=role,worker_id="reviewer-"+role,session_id="session-"+role,
                        endpoint_id="endpoint",sid=outer.policy["reviewer_sids"][role],pid=50 if role=="A05" else 70,
                        birth_ns=outer.now-NS)
                    response=review_and_sign(policy=outer.policy,scope=outer.review_scope,review=decision,
                        role=role,observe_reviewer=lambda:peer,private_key=outer.keys[role],now_ns=lambda:outer.now)
                    audit_event(outer.reviews[role],dict(at_ns=outer.now,
                        service_identity=dict(sid=outer.policy["service_sids"][role],pid=80 if role=="A05" else 90,
                            birth_ns=outer.now-NS),request=dict(scope=outer.review_scope,review=decision),
                        response=response))
                self.decisions[thread]=decision
            def read_turn(self,thread,turn):
                done=thread in self.decisions
                return dict(thread_id=thread,turn_id=turn,status="completed" if done else "inProgress",
                            input_sha256=hashlib.sha256(self.inputs[thread].encode()).hexdigest(),
                            outputs=[{"text":json.dumps(self.decisions[thread])}] if done else [])
        return ControlledProvider()

    def execute(self,*,launch=False,without_launchers=False,save_error=False,solve_error=False,installed=False,missing_scheduler=False):
        outer=self
        class Job:
            pid=101;created_at=1
            count=1;code=0
            def active(self): return self.count
            def terminate(self): self.count=0;self.code=124
            def exit_code(self): return self.code
        class Worker:
            route="comsol_java_mph"
            def __init__(self,*,python,scope,row,run_id,preparation,recheck):
                self.row=row;self.scope=scope;self.prep=preparation;self.recheck=recheck
                self.identity=dict(sid=outer.identity["sid"],pid=101,birth_ns=WALL_TIME_NS())
                self.job=Job()
                self.controller=NativeOwnedController(self.job,job_id=row["job_id"],
                      operation_id=scope["operation_id"],native_run_id=run_id)
                outer.workers.append(self)
            def launch(self):
                self.recheck();return self.identity
            def hello(self,record):
                return dict(source_sha256=outer.source,python=str(outer.python))
            def prepare_held(self,record):
                Path(self.prep["progress_path"]).write_text("controlled progress",encoding="utf-8")
                outer.now+=outer.preparation_ns
                return dict(held=True,parameter_readback=self.prep["parameter_updates"],
                            vendor_build="controlled-build",solver_tag="sol1",comsol_version="6.4")
            def solve_once(self,*,arm,before_release,started,returned,record):
                arm(dict(phase="ready",nonce="nonce",at_ns=outer.now))
                contract,events=outer.clock.attempt(self.scope["operation_id"])
                outer.assertEqual(set(events),{"reserve"}) # no fabricated pre-release start
                self.recheck()
                if getattr(outer, "deny_before_send", False):
                    raise PermissionError("controlled final recheck denied")
                if getattr(outer, "delay_past_deadline", False):
                    with patch("server.native_execution_bridge.time.monotonic_ns", return_value=10**30):
                        before_release()
                else:
                    before_release()
                outer.now+=2*NS
                start=outer.now
                started(dict(phase="call_started",nonce="nonce",at_ns=start))
                # IPC/scheduling delay after the acknowledgement and before solver entry.
                outer.now += 3*NS
                start = outer.now
                if outer.live_resource_change:
                    outer.resource_observation["services"][0]["StartMode"]="Auto"
                    self.observe_live()
                if outer.force_stop:
                    self.recheck.__self__.bridge._timer.function()
                    raise EOFError("controlled deadline, no native end")
                outer.now+=40*NS
                returned(dict(phase="call_return",nonce="nonce",call_start_ns=start,
                              call_start_mono_ns=100*NS,call_end_mono_ns=140*NS,
                              call_end_ns=outer.now,at_ns=outer.now,ok=not solve_error))
                if solve_error:
                    from server.pc10_comsol_host import ReturnedSolverError
                    raise ReturnedSolverError("controlled failed solver return")
            def save_and_close(self,record):
                outer.assertFalse(solve_error,"failed solver must not proceed to save")
                if save_error:
                    self.job.count=0
                    self.job.code=1
                    raise OSError("controlled save failure after solver returned")
                path=Path(self.prep["result_path"])
                path.write_bytes(b"controlled reopened solution")
                self.job.count=0
                outer.now+=20*NS
                return dict(result_path=str(path),result_sha256=sha_file(path),
                            reopened_nonempty=True,parameter_readback=self.prep["parameter_updates"],
                            qoi_observations={q:dict(value=100,unit="1") for q in outer.ids})
            def close(self): pass
        # Test boundaries only: real production API has no injectable worker,
        # clock, OS observer or ACL bypass supplied from configuration.
        with patch.object(host,"protected",lambda p,sid:Path(p)),              patch.object(host,"local_process_identity",lambda pid:self.identity),              patch.object(host,"_now_ns",lambda:self.now),              patch.object(host,"OwnedComsolWorker",Worker),              patch("server.native_owned_controller.time.time_ns",lambda:self.now), patch("server.current_resource_admission.protected",lambda p,sid:Path(p)), patch("server.current_resource_admission.observe_local",lambda:self.resource_observation):
            if not launch:
                return host.run_ua_project(self.config_path,runtime=self.runtime,
                    authority=self.authority,administrator_sid=self.admin,gateways=self.gateways,
                    commissioning_ref=self.commissioning_ref)
            from server import gateway_integration as integration
            launches={}
            expected_launches=2 if any(self.c.get(operation_id=t["scope"]["operation_id"]) is None
                for case in self.project["cases"] for t in case["trials"]) else 0
            for role,g in self.gateways.items():
                launches[role]=dict(config=dict(profile=str(self.root/("profile-"+role)),
                    workspace=str(g.cwd),gateway_db=str(g.db),production_access=False),
                    enrollment=g.enrollment,roster=self.pending_rosters.get(role,g.roster),authority=self.authority,
                    environment={},receipt_key=g.key,isolated_launcher=lambda *args:None,
                    observe_process=lambda *args:None)
            # The external App Server launcher is controlled, not the
            # production entry or any downstream native/review composition.
            def open_controlled(cfg,**kw):
                role=kw["enrollment"]["roles"][0]
                self.gateway_opened.append(role)
                from server.ua_case_cycle import APPEND_SCHEMA, project_sha256
                if self.config["project"]["schema"]==APPEND_SCHEMA:
                    self.assertEqual(kw["append_project_sha256"],project_sha256(self.config["project"]))
                else:
                    self.assertNotIn("append_project_sha256",kw)
                g=self.gateways[role]
                # Preserve the existing gateway DB and receipt key across
                # an independently approved additive production reopen.
                if kw["roster"]!=g.roster:
                    g=HostGateway(g.db,enrollment=g.enrollment,roster=kw["roster"],
                        authority=kw["authority"],client=g.client,cwd=g.cwd,receipt_key=g.key,
                        append_project_sha256=kw.get("append_project_sha256"))
                    self.gateways[role]=g
                return g
            from contextlib import ExitStack
            with ExitStack() as stack:
                stack.enter_context(patch("server.pc10_host_primitives.protected",lambda p,sid:Path(p)))
                opening=stack.enter_context(patch.object(integration,"open_isolated_gateway",side_effect=open_controlled))
                if self.live_exchange is not None:
                    stack.enter_context(patch("server.a04_pipe_host.call_pipe",side_effect=self.live_exchange))
                    stack.enter_context(patch("server.ua_live_authority.local_process_identity",
                        return_value=self.identity))
                if installed:
                    # Real installed CLI, Runtime, signed live authority client,
                    # role configuration loader, gateway composition and ledgers.
                    # Only external ACL/OS identity, provider launch, signed
                    # independent transport and commercial Worker are controlled.
                    from server import ua_host_entry as entry
                    from server.ua_role_service import SCHEMA as role_schema
                    from contextlib import redirect_stdout
                    from io import StringIO
                    self.assertIsNotNone(self.live_exchange)
                    self.assertIsNotNone(self.commissioning_ref)
                    index_path=self.root/"initial-index.json"
                    index=json.loads(index_path.read_bytes())
                    self.assertEqual(content_digest(index),self.authority.index_sha256)
                    ref=lambda path:dict(path=str(path),sha256=sha_file(path))
                    entries={}
                    for role,launch in launches.items():
                        role_sid=self.policy["reviewer_sids"][role]
                        pipe=r"\\.\pipe\Paper2Simu-controlled-"+role
                        rc=self.write("role-config-"+role+".json",dict(schema=role_schema,
                            administrator_sid=self.admin,role=role,role_sid=role_sid,
                            writer_sid=self.identity["sid"],endpoint_id=self.scope["endpoint_id"],
                            pipe=pipe,source_sha256=self.source,gateway_config=launch["config"],
                            enrollment=launch["enrollment"],roster=launch["roster"],
                            registry=ref(Path(self.config["a04_registry"]))))
                        key=self.root/("role-key-"+role)
                        key.write_bytes(launch["receipt_key"])
                        entries[role]=dict(role_config=ref(rc),transport=dict(pipe=pipe,
                            role_config_sha256=sha_file(rc),
                            server_identity=dict(sid=role_sid,pid=501 if role=="A05" else 701,birth_ns=1),
                            provider_identity=dict(sid=role_sid,pid=502 if role=="A05" else 702,birth_ns=1)),
                            receipt_key=ref(key),evidence_root=str(self.root/"project-evidence"),
                            evidence_index=ref(index_path),isolation_approval_id=next(iter(index)))
                    manifest_root=self.root/"generated-manifests"
                    manifest_root.mkdir(exist_ok=True)
                    # Real manifest producer from actual commissioning and
                    # original resource/role references, not hand-built JSON.
                    manifest_result=entry.publish_installed_manifest(ref(self.config_path),
                        self.commissioning_ref,self.admin,index_sha256=self.authority.index_sha256,
                        coordination_db=str(self.c.path),output_root=str(self.out),
                        roles={} if without_launchers else entries,manifest_root=str(manifest_root),
                        protect=lambda p,sid:Path(p),now_ns=lambda:self.now)
                    self.assertEqual(manifest_result["status"],"MANIFEST_PUBLISHED")
                    self.assertFalse(manifest_result["native_execution_authorized"])
                    manifest=Path(manifest_result["manifest"]["path"])
                    argv=["paper2simu-ua-host","--case","case","--operation",self.scope["operation_id"]]
                    # Control scheduler inventory only. Resolve the actual
                    # protected manifest, then consume the same installed entry.
                    def discover_case(case_id,operation_id):
                        match=entry.discover_installed_host(manifest,sha_file(manifest),self.admin,
                            case_id=case_id,operation_id=operation_id)
                        return dict(status=match["status"],match=match)
                    if missing_scheduler:
                        from server import ua_site_locator as site
                        from test_ua_site_locator import controlled_registry
                        controlled_registry(stack,admin=self.admin)
                        # Publish through the real site registration API, then
                        # lose all process-local hints and scheduler metadata.
                        # No synthetic manifest or locator is preseeded.
                        self.assertEqual(site.register_site_locator(manifest_root,
                            protect=lambda p,s:Path(p))["status"],"SITE_LOCATOR_REGISTERED")
                        stack.enter_context(patch.dict(os.environ,{}))
                        for name in (*entry.LOCAL_LOCATOR_ENV,"PAPER2SIMU_UA_HOST_MANIFEST_ROOT"):
                            os.environ.pop(name,None)
                        stack.enter_context(patch("server.local_execution_entry.discover_local_strict_task",
                            return_value=dict(status="NOT_FOUND_IN_QUERIED_SCOPE",task_origin="UNKNOWN",
                                              native_execution_authorized=False)))
                    else:
                        stack.enter_context(patch("server.local_execution_entry.discover_local_strict_task",
                            side_effect=discover_case))
                    stack.enter_context(patch.object(entry,"_windows_host",return_value=True))
                    stack.enter_context(patch.object(entry,"protected",lambda p,sid:Path(p)))
                    stack.enter_context(patch.object(entry,"local_process_identity",return_value=self.identity))
                    output=StringIO()
                    with patch.object(sys,"argv",argv), redirect_stdout(output):
                        entry.main()
                    result=json.loads(output.getvalue())
                else:
                    result=integration.run_enrolled_ua_project(self.config_path,runtime=self.runtime,
                        authority=None if self.live_exchange is not None else self.authority,
                        administrator_sid=self.admin,
                        role_launches=None if without_launchers else launches,
                        commissioning_ref=self.commissioning_ref,current_index_sha256=self.authority.index_sha256)
                self.assertEqual(opening.call_count,expected_launches)
                return result

    def test_denied_final_recheck_retains_prelaunch_claim_and_no_call_clock(self):
        self.deny_before_send = True
        with self.assertRaisesRegex(PermissionError, "final recheck denied"):
            self.execute()
        row = self.c.get(operation_id="op")
        self.assertFalse(row["released"])
        self.assertEqual(row["state"], "launching")
        self.assertEqual(set(self.clock.attempt("op")[1]), {"reserve"})

    def test_final_check_cannot_outrun_budget_with_delayed_timer_thread(self):
        self.delay_past_deadline = True
        with self.assertRaisesRegex(ValueError, "expired before native solve release"):
            self.execute()
        self.assertEqual(self.c.get(operation_id="op")["state"], "launching")
        self.assertEqual(set(self.clock.attempt("op")[1]), {"reserve"})

    def test_production_composition_wait_sign_solve_reopen_resume(self):
        result=self.execute(launch=True)
        self.assertEqual(result["status"],"APPROVED_CASES_COMPLETED")
        self.assertCountEqual(self.started_calls,["A05","A07"])
        self.assertCountEqual(self.waits,["A05","A07"])
        self.assertEqual(len(self.workers),1)
        self.assertEqual(self.clock.status()["verified_elapsed_ns"],40*NS)
        self.assertEqual(self.clock.status()["remaining_settled_ns"],14360*NS)
        self.assertTrue(self.c.get(operation_id="op")["released"])
        self.assertEqual(len(list(self.clock_audit.glob("clock-*.json"))),4)
        state=ClosedLoopController(self.cases).state("case")
        self.assertEqual(state["budgets"]["solve_count"],1)
        self.assertEqual(state["native_candidate_archive"]["op"]["comparison"]["numeric_comparison_status"],"PASS")
        self.assertEqual(state["ua_cycle_final"]["scientific_status"],"CONDITIONAL")
        self.assertGreater(self.authority_checks.count("ua_native_independent_review_record"),2)
        self.assertEqual(self.execute(),result)
        self.assertEqual(len(self.workers),1)
        self.assertCountEqual(self.started_calls,["A05","A07"])

    def test_enrolled_entry_uses_original_history_without_reopening_role_services(self):
        with self.assertRaisesRegex(PermissionError,"two actual independently enrolled role launches required"):
            self.execute(launch=True,without_launchers=True)
        self.assertEqual(self.gateway_opened,[])
        self.assertEqual(self.c.inspect(),[])
        result=self.execute(launch=True)
        self.assertEqual(result["status"],"APPROVED_CASES_COMPLETED")
        self.assertEqual(self.execute(launch=True,without_launchers=True),result)
        self.assertEqual(self.gateway_opened,["A05","A07"])
        self.assertCountEqual(self.started_calls,["A05","A07"])
        self.assertEqual(len(self.workers),1)
        self.assertEqual(self.clock.status()["verified_elapsed_ns"],40*NS)

    def test_terminal_commit_survives_lost_release_without_new_review_or_solve(self):
        # Inject failure at the real final Coordinator write, not at a mock
        # case-cycle result. The authenticated native clock already committed.
        with patch.object(Coordinator,"release",side_effect=OSError("controlled lost release")):
            with self.assertRaisesRegex(OSError,"controlled lost release"):
                self.execute(launch=True)
        row=self.c.get(operation_id="op")
        self.assertFalse(row["released"])
        self.assertEqual(self.clock.status()["verified_elapsed_ns"],40*NS)
        self.assertEqual(self.clock.status()["pending_operations"],[])
        summary=Path(self.project["cases"][0]["trials"][0]["summary_path"])
        original=summary.read_bytes()
        summary.write_bytes(original+b" ")
        with self.assertRaisesRegex(PermissionError,"terminal evidence does not bind protected summary"):
            self.execute(launch=True,without_launchers=True)
        self.assertFalse(self.c.get(operation_id="op")["released"])
        summary.write_bytes(original)
        # Use a fresh Runtime, retaining the exact original domain and clock.
        self.runtime.executor.shutdown()
        self.runtime=Runtime(output_root=self.out)
        self.addCleanup(self.runtime.executor.shutdown)
        recovered=self.execute(launch=True,without_launchers=True)
        self.assertEqual(recovered["status"],"APPROVED_CASES_COMPLETED")
        after=self.c.get(operation_id="op")
        self.assertEqual(after["job_id"],row["job_id"])
        self.assertTrue(after["released"])
        self.assertEqual(summary.read_bytes(),original)
        self.assertEqual(self.clock.status()["verified_elapsed_ns"],40*NS)
        self.assertEqual(self.clock.status()["remaining_settled_ns"],14360*NS)
        self.assertCountEqual(self.started_calls,["A05","A07"])
        self.assertEqual(self.gateway_opened,["A05","A07"])
        self.assertEqual(len(self.workers),1)
        self.assertEqual(self.execute(launch=True,without_launchers=True),recovered)
        self.assertNotIn("native_solve_terminal_reconciliation",self.authority_checks)

    def test_save_failure_with_proven_exit_settles_and_archives_without_qoi(self):
        completed=self.execute(launch=True,save_error=True)
        self.assertEqual(completed["status"],"APPROVED_CASES_SETTLED_WITH_FAILURE")
        self.assertEqual(completed["failed_cases"],["case"])
        row=self.c.get(operation_id="op")
        self.assertTrue(row["released"])
        self.assertEqual(self.workers[0].job.active(),0)
        self.assertEqual(set(self.clock.attempt("op")[1]),{"reserve","start","end","terminal"})
        self.assertEqual(self.clock.status()["verified_elapsed_ns"],40*NS)
        summary=json.loads(self.summary.read_bytes())
        self.assertEqual(summary["save_failure"]["type"],"OSError")
        self.assertEqual(summary["observations"],{})
        self.assertEqual(summary["artifacts"],[])
        self.assertEqual(self.execute(launch=True,without_launchers=True),completed)
        state=ClosedLoopController(self.cases).state("case")
        archived=state["native_candidate_archive"]["op"]
        self.assertEqual(state["budgets"]["solve_count"],1)
        self.assertEqual(archived["run"]["status"],"FAIL")
        self.assertEqual(archived["comparison"]["numeric_comparison_status"],"BLOCKED")
        self.assertTrue(all(item["status"]=="NOT_RUN" for item in archived["comparison"]["criteria"]))
        self.assertEqual(state["ua_cycle_final"]["scientific_status"],"NOT_PASS")
        from server.ua_case_cycle import inspect_original_case_cycle
        history=inspect_original_case_cycle(self.project,runtime=self.runtime,
            authority=self.authority,administrator_sid=self.admin,now_ns=lambda:self.now,
            protect=lambda path,sid:Path(path))
        entry=history["cases"][0]["operations"][0]
        self.assertEqual(entry["status"],"ORIGINAL_SAVE_FAILURE_READ_BACK")
        self.assertEqual(entry["numeric_comparison_status"],"BLOCKED")
        self.assertEqual(self.c.get(operation_id="op"),row)
        self.assertEqual(len(self.workers),1)
        self.assertEqual(self.gateway_opened,["A05","A07"])

    def test_save_failure_terminal_denial_retains_original_claim(self):
        self.deny_terminal=True
        with self.assertRaisesRegex(ValueError,"native_solve_terminal"):
            self.execute(launch=True,save_error=True)
        self.assertFalse(self.c.get(operation_id="op")["released"])
        self.assertEqual(set(self.clock.attempt("op")[1]),{"reserve","start","end"})
        self.assertEqual(self.execute(launch=True,without_launchers=True)["status"],
                         "HOLD_ORIGINAL_NATIVE_OPERATION")
        self.assertEqual(len(self.workers),1)

    def test_authenticated_failed_solver_return_settles_without_save(self):
        completed=self.execute(launch=True,solve_error=True)
        self.assertEqual(completed["status"],"APPROVED_CASES_SETTLED_WITH_FAILURE")
        row=self.c.get(operation_id="op")
        self.assertTrue(row["released"])
        self.assertEqual(row["proof"]["evidence"]["exit_code"],124)
        self.assertEqual(self.clock.status()["verified_elapsed_ns"],40*NS)
        summary=json.loads(self.summary.read_bytes())
        self.assertEqual(summary["solve_failure"]["type"],"ReturnedSolverError")
        self.assertEqual(summary["observations"],{})
        self.assertEqual(summary["artifacts"],[])
        record=ClosedLoopController(self.cases).state("case")["native_candidate_archive"]["op"]
        self.assertEqual(record["run"]["status"],"FAIL")
        self.assertEqual(record["comparison"]["numeric_comparison_status"],"BLOCKED")
        from server.ua_case_cycle import inspect_original_case_cycle
        history=inspect_original_case_cycle(self.project,runtime=self.runtime,
            authority=self.authority,administrator_sid=self.admin,now_ns=lambda:self.now,
            protect=lambda path,sid:Path(path))
        self.assertEqual(history["cases"][0]["operations"][0]["status"],
                         "ORIGINAL_SOLVE_FAILURE_READ_BACK")
        self.assertEqual(self.execute(launch=True,without_launchers=True),completed)
        self.assertEqual(self.c.get(operation_id="op"),row)
        self.assertEqual(len(self.workers),1)

    def test_save_failure_terminal_release_write_can_replay_without_new_launch(self):
        with patch.object(Coordinator,"release",side_effect=OSError("controlled failure release write")):
            with self.assertRaisesRegex(OSError,"controlled failure release write"):
                self.execute(launch=True,save_error=True)
        row=self.c.get(operation_id="op")
        self.assertFalse(row["released"])
        self.assertEqual(self.clock.status()["pending_operations"],[])
        original=self.summary.read_bytes()
        completed=self.execute(launch=True,without_launchers=True)
        self.assertEqual(completed["status"],"APPROVED_CASES_SETTLED_WITH_FAILURE")
        self.assertEqual(self.c.get(operation_id="op")["job_id"],row["job_id"])
        self.assertTrue(self.c.get(operation_id="op")["released"])
        self.assertEqual(self.clock.status()["verified_elapsed_ns"],40*NS)
        self.assertEqual(self.summary.read_bytes(),original)
        self.assertEqual(len(self.workers),1)

    def test_retained_clock_observer_chronology_rejected_on_resume(self):
        result=self.execute(launch=True)
        paths=list(self.clock_audit.glob("clock-*.json"))
        path=next(p for p in paths if json.loads(p.read_bytes())["payload"]["phase"]=="start")
        original=path.read_bytes()
        record=json.loads(original)
        record["recorded_ns"]=record["payload"]["event"]["at_ns"]-1
        path.write_bytes(canonical(record))
        # The controlled independent verifier validates the payload and
        # observation digest but intentionally does not validate chronology.
        # The production receipt consumer must reject before another solve.
        with self.assertRaisesRegex(ValueError,"native_clock_event verification rejected"):
            self.execute()
        self.assertEqual(len(self.workers),1)
        self.assertCountEqual(self.started_calls,["A05","A07"])
        path.write_bytes(original)
        self.assertEqual(self.execute(),result)
        self.assertEqual(self.clock.status()["verified_elapsed_ns"],40*NS)

    def test_native_signed_review_record_rejects_changed_evidence_and_missing_signature(self):
        from server.ua_native_review import read_signed_native_review
        self.execute(launch=True)
        path=next(self.reviews["A05"].glob("*.json"))
        audit=json.loads(path.read_bytes())
        trust=json.loads(Path(self.config["operations"]["op"]["review_trust"]).read_bytes())
        approval=audit["response"]["approval"]
        def read():
            payload=dict(scope=self.review_scope,policy=self.policy,role="A05",
                approval=approval,receipt=dict(receipt_path=str(path),receipt_sha256=sha_file(path)))
            return read_signed_native_review(payload,self.reviews["A05"],self.now,
                protect=lambda p,sid:Path(p),trust=trust,require_record_signature=True)
        self.assertEqual(read(),audit)
        original=path.read_bytes()
        audit["request"]["review"]["reason"]="changed after signing"
        audit["response"]["review_record"]["review"]["reason"]="changed after signing"
        path.write_bytes(canonical(audit))
        with self.assertRaisesRegex(PermissionError,"review record signature invalid"):
            read()
        audit=json.loads(original)
        audit["response"].pop("review_record_signature")
        path.write_bytes(canonical(audit))
        with self.assertRaisesRegex(PermissionError,"signed review record required"):
            read()
        path.write_bytes(original)
        self.assertEqual(read(),json.loads(original))

    def test_other_host_resource_receipt_stops_before_local_coordinator_or_gateway(self):
        receipt=json.loads(self.resource.read_bytes())
        receipt["host"]=socket.gethostname()+"-different-resource-host"
        self.resource.write_bytes(canonical(receipt))
        self.config["resource_receipt"]=dict(path=str(self.resource),sha256=sha_file(self.resource))
        self.config_path.write_bytes(canonical(self.config))
        for launch in (False,True):
            with self.subTest(launch=launch), patch("server.shared_guard.coordinator") as open_domain:
                with self.assertRaisesRegex(PermissionError,"RESOURCE_EXECUTION_HOST_MISMATCH"):
                    self.execute(launch=launch)
                open_domain.assert_not_called()
        self.assertEqual(self.gateway_opened,[])
        self.assertEqual(self.workers,[])
        self.assertEqual(self.c.inspect(),[])

    def test_worker_pin_and_recovery_trust_checked_before_role_launch(self):
        original=self.config["worker_python_sha256"]
        self.config["worker_python_sha256"]="0"*64
        self.config_path.write_bytes(canonical(self.config))
        for launch in (False,True):
            with self.assertRaisesRegex(PermissionError,"Worker deployment differs"):
                self.execute(launch=launch)
        self.config["worker_python_sha256"]=original
        original_ref=dict(self.config["recovery_trust"])
        trust_path=Path(original_ref["path"])
        original_bytes=trust_path.read_bytes()
        trust=json.loads(original_bytes)
        trust["host_id"]="other-host"
        trust_path.write_bytes(canonical(trust))
        self.config["recovery_trust"]=dict(path=str(trust_path),sha256=sha_file(trust_path))
        self.config_path.write_bytes(canonical(self.config))
        for launch in (False,True):
            with self.assertRaisesRegex(PermissionError,"reconciliation trust mismatch"):
                self.execute(launch=launch)
        self.assertEqual(self.gateway_opened,[])
        self.assertEqual(self.workers,[])
        self.assertEqual(self.c.inspect(),[])
        trust_path.write_bytes(original_bytes)
        self.config["recovery_trust"]=original_ref
        self.config_path.write_bytes(canonical(self.config))
        self.assertEqual(self.execute(launch=True)["status"],"APPROVED_CASES_COMPLETED")

    def test_project_inventory_rejects_path_collisions_before_gateway_launch(self):
        trial=self.config["project"]["cases"][0]["trials"][0]
        original=trial["summary_path"]
        for bad in (str(self.cases/"case.json"),str(self.clock.path),
                    str(self.c.path)+"-wal"):
            with self.subTest(path=bad):
                trial["summary_path"]=bad
                self.config_path.write_bytes(canonical(self.config))
                with self.assertRaisesRegex(PermissionError,"namespace"):
                    self.execute(launch=True)
                self.assertEqual(self.gateway_opened,[])
                self.assertEqual(self.c.inspect(),[])
        trial["summary_path"]=original
        self.config_path.write_bytes(canonical(self.config))
        self.assertEqual(self.execute(launch=True)["status"],"APPROVED_CASES_COMPLETED")
        self.assertEqual(self.gateway_opened,["A05","A07"])

    def test_project_inventory_rejects_wrong_capability_before_gateway_launch(self):
        trial=self.config["project"]["cases"][0]["trials"][0]
        trial["capability"]["route"]="fluent_journal_batch"
        self.config_path.write_bytes(canonical(self.config))
        with self.assertRaisesRegex(PermissionError,"phase/stop/accounting capability"):
            self.execute(launch=True)
        self.assertEqual(self.gateway_opened,[])
        self.assertEqual(self.c.inspect(),[])

    def test_signed_appendable_project_grant_before_gateway_start(self):
        self.check_signed_appendable_project()

    def test_next_approved_candidate_runs_on_same_clock_after_save_failure(self):
        self.check_signed_appendable_project(first_save_error=True)

    def test_delegated_first_missing_scheduler_and_recovery_preserve_original_clock(self):
        self.check_signed_appendable_project(first_save_error=True,delegated_first=True)

    def check_signed_appendable_project(self,*,first_save_error=False,delegated_first=False):
        from server.ua_case_cycle import APPEND_SCHEMA, project_grant, project_sha256
        from server.ua_node_delegation import (NODE_ADMISSION,grant_statement,read_node_delegation,
                                               issue_delegated_packet)
        from server.ua_commissioning_authority import commissioning_statement
        from server.dynamic_evidence import stage
        index_root=self.root/"project-evidence";index_root.mkdir()
        anchor=stage(index_root,"initial",canonical({"receipt_id":"initial","kind":"controlled original source"}))
        anchor_file=self.write("initial-index.json",anchor)
        anchor_ref=dict(path=str(anchor_file),sha256=sha_file(anchor_file))
        anchor_sha=content_digest(anchor)
        self.authority=ReviewAuthority(H,anchor_sha,self.verify)
        self.project["schema"]=APPEND_SCHEMA
        # A single project can outlive a trial's short submission window.
        self.project["expires_ns"]=self.scope["expires_ns"]+500*NS
        registry=Path(self.config["a04_registry"])
        registry.write_bytes(canonical([dict(self.policy["a04_peer"],expires_ns=self.project["expires_ns"])]))
        case=self.project["cases"][0]
        trial=case["trials"][0]
        case["sealed"]=False
        case["spec"]["exploration_policy"]["max_candidates"]=2
        case["candidate_scope"]=dict(native_scope={k:v for k,v in self.scope.items()
                if k not in {"operation_id","expires_ns"}},
            capability_sha256=content_digest(self.cap),parameters={"T":{"unit":"K","range":[80,100]}})
        self.config["schema"]=host.APPEND_HOST_SCHEMA
        roles=("independent_reviewer","resource_admin")
        if delegated_first:
            roles+=("node_delegate",)
            # Remove only the pristine, never-used synthetic setUp clock to
            # exercise actual FIRST publication (no site or historical file).
            self.assertEqual(self.clock.pristine_contract(),self.contract)
            self.assertEqual(self.c.inspect(),[])
            self.clock.path.unlink()
            case["clock_origin"]="FIRST"
        keys={r:Ed25519PrivateKey.generate() for r in roles}
        trust=self.write("project-trust.json",dict(host_id=socket.gethostname().casefold(),
            resource_id="resource",principals={r:dict(role=r,public_key=base64.b64encode(
                k.public_key().public_bytes(Encoding.Raw,PublicFormat.Raw)).decode()) for r,k in keys.items()}))
        trust_ref=dict(path=str(trust),sha256=sha_file(trust))
        self.config["project_grant_trust"]=trust_ref
        def sign(role,review=None,subject=None):
            if subject is None:subject=statement
            at=time.time()-.1
            body=dict(protocol="paper2simu-reconciliation-v1",role=role,statement=subject,
                      principal=role,signed_at=at)
            if review is not None: body["review"]=review
            return dict(principal=role,signed_at=at,signature=base64.b64encode(keys[role].sign(canonical(body))).decode())
        if delegated_first:
            template=json.loads(self.resource.read_bytes())
            controls=template["current_admission"]
            del controls["operation_ids"];controls["schema"]=NODE_ADMISSION
            template_path=self.write("node-resource-template.json",template)
            delegate_sid="S-1-5-21-100-200-300-1011"
            node=dict(purpose="UA_NODE_DELEGATION",host_id=socket.gethostname().casefold(),
                resource_id="resource",administrator_sid=self.admin,trust_sha256=trust_ref["sha256"],
                delegate_principal="node_delegate",delegate_sid=delegate_sid,not_before_ns=self.now-NS,
                expires_ns=self.project["expires_ns"]+500*NS,plan_sha256s=[H],
                routes=["comsol_java_mph"],controller_root=str(self.cases),max_cases=2,allow_first=True,
                resource_template=dict(path=str(template_path),sha256=sha_file(template_path)),
                recovery_trust=self.config["recovery_trust"])
            n_review=sign(roles[0],subject=node)
            node_path=self.write("node-delegation.json",dict(statement=node,review=n_review,
                approval=sign(roles[1],n_review,subject=node)))
            self.config["node_delegation"]=dict(path=str(node_path),sha256=sha_file(node_path))
            resource=read_node_delegation(self.config,self.admin,[self.out],
                protect=lambda p,sid:Path(p),now_ns=lambda:self.now)[3]
            self.resource.write_bytes(canonical(resource))
            self.config["resource_receipt"]=dict(path=str(self.resource),sha256=sha_file(self.resource))
            def issue(purpose,review,live=None):
                with patch("server.ua_node_delegation.local_process_identity",
                           return_value=dict(sid=delegate_sid,pid=777,birth_ns=1)):
                    return issue_delegated_packet(self.config,self.admin,[self.out],purpose=purpose,
                        index_sha256=anchor_sha,review=review,private_key=keys["node_delegate"],
                        live_authority=live,protect=lambda p,sid:Path(p),now_ns=lambda:self.now)
        statement=grant_statement(self.config,self.admin,anchor_sha)
        review=sign(roles[0])
        if delegated_first:
            packet=issue("UA_PROJECT_GRANT",review)
            approval=packet["approval"]
        else:
            approval=sign(roles[1],review)
            packet=dict(statement=statement,review=review,approval=approval)
        receipt=self.write("project-grant.json",dict(packet,approval=dict(approval,signature=review["signature"])))
        def install():
            self.config["project_grant_receipt"]=dict(path=str(receipt),sha256=sha_file(receipt))
            self.config_path.write_bytes(canonical(self.config))
        install()
        with self.assertRaisesRegex(PermissionError,"signatures rejected"):
            self.execute(launch=True)
        self.assertEqual(self.gateway_opened,[])
        self.assertEqual(self.c.inspect(),[])
        receipt.write_bytes(canonical(packet));install()
        # /2 resource disposition is separately issued for the stable grant.
        # It is not derived by editing an old /1 operation list at runtime.
        if not delegated_first:
            resource=json.loads(self.resource.read_bytes())
            controls=resource["current_admission"]
            del controls["operation_ids"]
            controls.update(schema="current-resource-admission/2",project_sha256=project_sha256(self.project))
            self.resource.write_bytes(canonical(resource))
            self.config["resource_receipt"]=dict(path=str(self.resource),sha256=sha_file(self.resource))
        # A grant cannot be enlarged even when the controlled generic host
        # verifier would have accepted the altered JSON.
        case["candidate_scope"]["parameters"]["T"]["range"]=[0,100]
        install()
        with self.assertRaisesRegex(PermissionError,"resource receipt differs" if delegated_first
                                    else "stable project grant differs"):
            self.execute(launch=True)
        self.assertEqual(self.gateway_opened,[])
        case["candidate_scope"]["parameters"]["T"]["range"]=[80,100]
        install()
        # The original enrolled independent keys sign stable commissioning,
        # not the mutable candidate inventory or the later evidence index.
        commissioning=commissioning_statement(self.config,self.admin)
        # The same original commissioning authorizes the exact independently
        # enrolled live decision service. No callback is passed to the host.
        from server.ua_live_authority import open_live_decision_producer
        import re
        live_kinds=set()
        root=Path(host.__file__).parent
        # Enumerate only existing verification kinds in this controlled test
        # fixture. Production enrollment is explicitly approved by the site.
        for source in root.glob("*.py"):
            live_kinds.update(re.findall(r'"((?:ua_|native_|round1[0123]_|index_delta_)[a-z0-9_]+)"',
                                        source.read_text(encoding="utf-8")))
        # Bound the fixture roster to actual used kinds below, including
        # historical index approval. No wildcard in real enrollment.
        live_kinds={k for k in live_kinds if len(k)<=128}
        # The complete current source has more metadata labels than verifier
        # kinds; enumerate fixture verification calls from the known contracts.
        live_kinds={
            "ua_production_host_configuration","ua_project_grant_live","ua_case_trial",
            "ua_trial_inventory_append","ua_project_index_lineage","index_delta_approval",
            "ua_production_role_launch","native_clock_initialize","native_clock_event",
            "native_a04_endpoint_isolation","native_a04_write_grant",
            "native_solve_route_enrollment","native_solve_adapter_instance",
            "ua_native_phase_enrollment","ua_current_resource_observation",
            "ua_native_review_context","ua_native_review_rounds","ua_native_role_signer_enrollment",
            "ua_native_gateway_dispatch_bindings","ua_native_role_signer_binding",
            "ua_native_independent_review_record","round12_worker_receipt",
            "ua_native_observed_phase","ua_original_native_result",
            "ua_native_recovery_trust_binding","native_solve_phase_observation",
            "native_solve_terminal_proof","native_solve_held_release",
            "ua_native_reopened_result","ua_native_worker_instance",
            "ua_native_parameter_binding","ua_native_preparation","ua_native_terminal_observation",
            "ua_project_cycle","ua_project_grant","ua_gateway_roster_resume_append","ua_case_cycle_handoff",
        }|{k for k in live_kinds if k.startswith(("native_solve_","ua_native_","ua_current_"))}
        commissioning["live_authority"]=dict(pipe=r"\\.\pipe\Paper2Simu-A04-controlled-live",
            server_identity=dict(sid="S-1-5-21-100-200-300-1009",pid=999,birth_ns=1),
            principal=roles[0],allowed_kinds=sorted(live_kinds),timeout_seconds=2)
        c_review=sign(roles[0],subject=commissioning)
        if delegated_first:
            c_packet=issue("UA_PROJECT_COMMISSIONING",c_review,commissioning["live_authority"])
            c_approval=c_packet["approval"]
        else:
            c_approval=sign(roles[1],c_review,subject=commissioning)
            c_packet=dict(statement=commissioning,review=c_review,approval=c_approval)
        c_path=self.write("commissioning.json",dict(c_packet,approval=dict(c_approval,signature=c_review["signature"])))
        def pin_commissioning():
            self.commissioning_ref=dict(path=str(c_path),sha256=sha_file(c_path))
        pin_commissioning()
        with self.assertRaisesRegex(PermissionError,"signatures rejected"):
            self.execute(launch=True)
        self.assertEqual(self.gateway_opened,[])
        self.assertEqual(self.c.inspect(),[])
        c_path.write_bytes(canonical(c_packet));pin_commissioning()
        original_commissioning=c_path.read_bytes()
        # The production adapter is also fail-closed after construction:
        # it never delegates a mismatching fixed payload to a permissive
        # callback, never replaces an explicit live veto, and rereads pins.
        from server.ua_commissioning_authority import open_commissioned_authority
        fixed=open_commissioned_authority(self.config,resource,self.authority,self.admin,
            self.commissioning_ref,protect=lambda p,sid:Path(p),now_ns=lambda:self.now)
        original_payload=dict(reference=self.config["resource_receipt"],receipt=resource)
        self.assertTrue(fixed.verify("ua_original_resource_receipt",original_payload))
        self.assertFalse(fixed.verify("ua_original_resource_receipt",dict(original_payload,
            receipt=dict(resource,disposition="UNKNOWN"))))
        c_path.write_bytes(b"revoked or changed commissioning")
        self.assertFalse(fixed.verify("ua_original_resource_receipt",original_payload))
        c_path.write_bytes(original_commissioning)
        old_now=self.now
        self.now=self.project["expires_ns"]
        self.assertFalse(fixed.verify("ua_original_resource_receipt",original_payload))
        self.now=old_now
        self.assertTrue(fixed.verify("ua_original_resource_receipt",original_payload))
        self.deny_live_project=True
        self.assertFalse(fixed.verify("ua_project_grant_live",{}))
        signed_calls=[]; scientific_clock_phases=[]; scientific_initializations=[]; scientific_fact_calls=[]
        generated_scientific=None;generated_scientific_calls=[]
        # Capture real wall time before execute() patches the native worker
        # clock. The live verifier uses real time, not the simulated solver.
        wall_clock=WALL_TIME_NS
        def exchange(pipe,identity,request):
            self.assertEqual(pipe,commissioning["live_authority"]["pipe"])
            self.assertEqual(identity,commissioning["live_authority"]["server_identity"])
            self.assertEqual(request["scope"]["project_sha256"],project_sha256(self.project))
            self.assertEqual(request["scope"]["index_sha256"],self.authority.index_sha256)
            signed_calls.append(request)
            # Exercise the actual paired producer and the original signed
            # commissioning opener. Only the independently enrolled service
            # OS identity, transport and evidence evaluator are controlled.
            with patch("server.ua_live_authority.local_process_identity",return_value=identity):
                from server.ua_live_authority import (bind_protected_clock_observations,bind_protected_first_clock_contract,
                    bind_protected_worker_resource_facts)
                def scientific(kind,payload):
                    if kind=="native_clock_event":
                        scientific_clock_phases.append(payload["phase"])
                    if kind=="native_clock_initialize":
                        scientific_initializations.append(payload)
                    if kind in {"ua_native_prepared_worker","ua_current_resource_observation"}:
                        scientific_fact_calls.append(kind)
                    # The initial generated scientific role uses actual
                    # Gateway receipt readback, not a generic test ALLOW.
                    # Later independently accepted index lineage remains the
                    # existing controlled test boundary.
                    if (generated_scientific is not None
                            and self.authority.index_sha256==anchor_sha
                            and kind in {"ua_project_grant_live","ua_case_trial","ua_native_phase_enrollment"}):
                        self.authority_checks.append(kind)
                        generated_scientific_calls.append(kind)
                        if kind=="ua_project_grant_live" and self.deny_live_project:
                            return False
                        return generated_scientific.verify(kind,payload)
                    return self.authority.verify(kind,payload)
                science=ReviewAuthority(self.authority.plan_sha256,self.authority.index_sha256,scientific)
                evaluator=bind_protected_clock_observations(science,self.config_path,sha_file(self.config_path),
                    self.admin,protect=lambda p,sid:Path(p),now_ns=lambda:self.now)
                evaluator=bind_protected_worker_resource_facts(evaluator,self.config_path,
                    sha_file(self.config_path),self.admin,protect=lambda p,sid:Path(p),now_ns=lambda:self.now,
                    observe_process=lambda pid: self.workers[-1].identity)
                if delegated_first:
                    from server.ua_live_authority import bind_protected_trial_inventory
                    evaluator=bind_protected_trial_inventory(evaluator,self.config_path,sha_file(self.config_path),
                        self.admin,protect=lambda p,sid:Path(p),now_ns=lambda:self.now,
                        coordination_db=self.c.path)
                    evaluator=bind_protected_first_clock_contract(evaluator,self.config_path,
                        sha_file(self.config_path),self.admin,self.c.path,protect=lambda p,sid:Path(p))
                producer=open_live_decision_producer(self.config,resource,self.admin,
                    self.commissioning_ref,evaluator=evaluator,private_key=keys[roles[0]],
                    protect=lambda p,sid:Path(p),now_ns=wall_clock)
                return producer.respond(request,observe_peer=lambda:dict(role="A04",**self.identity))
        self.live_exchange=exchange
        if delegated_first:
            # Start with an empty task directory and original legal node grant.
            # Produce scientific role configuration using the real task builder.
            from server.ua_host_entry import publish_commissioned_scientific_role
            from server.ua_scientific_gateway import parse_scientific_prompt
            from server.ua_role_service import SCHEMA as ROLE_SCHEMA,SCIENTIFIC_CALLER
            role_root=self.root/"generated-scientific-role";role_root.mkdir()
            self.assertEqual(list(role_root.iterdir()),[])
            profile=self.root/"science-profile";profile.mkdir()
            private=self.root/"science-private";private.mkdir()
            schema=self.write("science-schema.json",{"controlled":True})
            service_sid=commissioning["live_authority"]["server_identity"]["sid"]
            registry=self.write("science-caller-registry.json",[dict(
                role=SCIENTIFIC_CALLER,sid=service_sid,pid=999,birth_ns=1,
                worker_id="science",session_id="science",endpoint_id="endpoint",
                expires_ns=self.project["expires_ns"])])
            enrollment=dict(host_id="science-host",provider_id="codex-app-server",
                provider_instance="science-instance",roles=["A05"],native_writes=False,
                provider_acl="READ_ONLY_ENFORCED",expires_at=time.time()+300)
            template=self.write("science-role-template.json",dict(schema=ROLE_SCHEMA,
                administrator_sid=self.admin,role="A05",role_sid="S-1-5-21-1019",
                writer_sid=service_sid,caller_role=SCIENTIFIC_CALLER,endpoint_id="endpoint",
                pipe=r"\\.\pipe\Paper2Simu-A04-scientific-generated",
                source_sha256=self.source,enrollment=enrollment,roster={},
                registry=dict(path=str(registry),sha256=sha_file(registry)),
                gateway_config=dict(executable=str(self.python),profile=str(profile),workspace=str(index_root),
                    gateway_db=str(private/"gateway.sqlite"),schema_file=str(schema),
                    executable_sha256=sha_file(self.python),schema_file_sha256=sha_file(schema),
                    mode="ISOLATED_READ_ONLY",permission_mode="EXTERNAL_RESTRICTED_READS",
                    production_access=False,enrollment_sha256=content_digest(enrollment))))
            ref=lambda p:dict(path=str(p),sha256=sha_file(p))
            req=self.write("science-intake.json",dict(schema="ua-scientific-role-intake/1",
                host_config=ref(self.config_path),commissioning=self.commissioning_ref,
                project_index=anchor_ref,evidence_root=str(index_root),evidence_ids=["initial"],
                role_template=ref(template),role_config_root=str(role_root)))
            generated=publish_commissioned_scientific_role(ref(req),self.admin,
                protect=lambda p,sid:Path(p),now_ns=lambda:self.now)
            self.assertEqual(generated["status"],"SCIENTIFIC_ROLE_CONFIG_PUBLISHED")
            self.assertEqual(generated["task_count"],3)
            self.assertFalse(generated["native_execution_authorized"])
            self.assertEqual(generated["isolation"],"NOT_EVALUATED")
            rc=json.loads(Path(generated["role_config"]["path"]).read_bytes())
            requests={parse_scientific_prompt(t["prompt"])["request"]["kind"]:
                parse_scientific_prompt(t["prompt"])["request"]["payload"] for t in rc["roster"].values()}
            self.assertEqual(set(requests),{"ua_project_grant_live","ua_case_trial","ua_native_phase_enrollment"})
            from server.ua_case_cycle import trial_approval
            self.assertEqual(requests["ua_case_trial"],trial_approval(self.project,case,trial))
            self.assertEqual(requests["ua_project_grant_live"],dict(project_sha256=project_sha256(self.project),
                receipt=self.config["project_grant_receipt"],trust=self.config["project_grant_trust"]))
            self.assertEqual(publish_commissioned_scientific_role(ref(req),self.admin,
                protect=lambda p,sid:Path(p),now_ns=lambda:self.now),generated)
            # Real SQLite and the generated immutable prompts. The provider
            # replies and OS observation are controlled, not claimed as AI/OS field evidence.
            from types import SimpleNamespace
            from server.ua_scientific_gateway import (LIVE_SCIENCE_KINDS,LiveScientificPreparation,
                bind_current_project_review)
            prompts={};science_counts=[]
            def start_scientific(cwd):
                science_counts.append("start")
                return "science-thread-"+str(science_counts.count("start"))
            def turn_scientific(thread,prompt):
                science_counts.append("turn")
                prompts[thread]=prompt
                return "science-turn-"+thread
            def read_scientific(thread,turn):
                science_counts.append("read")
                prompt=prompts[thread];doc=parse_scientific_prompt(prompt)
                hashes=[x["sha256"] for x in doc["evidence"]]
                result=dict(decision="ALLOW",scope_sha256=doc["request_sha256"],
                    reason="controlled scientific finding",evidence_sha256=hashes,
                    findings=[dict(criterion=row["criterion"],status="SUPPORTED",evidence_sha256=hashes,
                        locator="controlled initial receipt",reason="controlled finding") for row in doc["criteria"]])
                return dict(thread_id=thread,turn_id=turn,status="completed",
                    outputs=[dict(text=json.dumps(result))],input_sha256=hashlib.sha256(prompt.encode()).hexdigest())
            actual=dict(pid=1008,process_birth_id="1",os_identity=rc["role_sid"],
                        provider_instance=enrollment["provider_instance"])
            science_gateway=HostGateway(rc["gateway_config"]["gateway_db"],enrollment=enrollment,
                roster=rc["roster"],authority=ReviewAuthority(H,anchor_sha,lambda k,p:True),
                client=SimpleNamespace(start_thread=start_scientific,start_turn=turn_scientific,
                                       read_turn=read_scientific),
                cwd=index_root,receipt_key=b"s"*32,isolation_admission=dict(observation=actual))
            preparation=LiveScientificPreparation(ReviewAuthority(H,anchor_sha,lambda k,p:None),
                science_gateway,recheck=lambda:True,service_sid=service_sid,writer_sids={self.identity["sid"]},
                administrator_sid=self.admin,native_roots=[self.out],observe_process=lambda c:dict(actual),
                protect=lambda p,sid:Path(p),kinds=LIVE_SCIENCE_KINDS)
            preparation.refresh()
            self.assertFalse(preparation.pending)
            generated_scientific=bind_current_project_review(preparation.authority,self.config,recheck=lambda:True)
            self.assertEqual(science_counts.count("turn"),3)
            self.assertFalse(self.clock.path.exists())
            self.assertEqual(self.c.inspect(),[])
        with self.assertRaisesRegex((ValueError,PermissionError),"trusted UA project verification rejected"):
            self.execute(launch=True)
        self.assertEqual(self.gateway_opened,[])
        self.assertEqual(self.c.inspect(),[])
        self.deny_live_project=False
        self.assertEqual(self.execute(launch=True,save_error=first_save_error,installed=True,
                                      missing_scheduler=first_save_error)["status"],
                         "AWAITING_APPROVED_CANDIDATES")
        self.assertEqual(self.gateway_opened,["A05","A07"])
        self.assertEqual(self.clock.status()["verified_elapsed_ns"],40*NS)
        if delegated_first:
            self.assertTrue({"ua_project_grant_live","ua_case_trial","ua_native_phase_enrollment"}
                            <=set(generated_scientific_calls))
            self.assertEqual(science_counts.count("turn"),3)
        self.assertNotIn("ua_project_grant_trust_enrollment",self.authority_checks)
        self.assertIn("ua_project_grant_live",self.authority_checks)
        self.assertNotIn("ua_project_resource_scope",self.authority_checks)
        self.assertEqual(len(self.workers),1)
        # Controlled, independently approved second candidate using the
        # original reopened result. No additional human grant or resource
        # receipt; real Gateway SQLite and signer crypto, controlled AI/vendor.
        old_state=ClosedLoopController(self.cases).state("case")
        if delegated_first:
            self.assertEqual(old_state["ua_first_clock"]["state"],"ACTIVE")
            self.assertEqual(old_state["ua_first_clock"]["inode"],self.clock.path.stat().st_ino)
            original_clock_identity=(self.clock.path.stat().st_dev,self.clock.path.stat().st_ino)
            original_node=node_path.read_bytes()
        stable_project=project_sha256(self.project)
        old_receipts={}
        for role,g in self.gateways.items():
            b=self.config["operations"]["op"]["review_bindings"][0][role]
            old_receipts[role]=json.loads(g.lookup_original(b))
            self.assertTrue(g.verify_receipt(old_receipts[role]))
        # Reuse actual retained gateway receipt bytes as the additive index.
        delta={}
        for prior in old_receipts.values():
            delta.update(stage(index_root,prior["receipt_id"],canonical(prior)))
        merged=dict(anchor,**delta)
        index_sha=content_digest(merged)
        approval=dict(decision="APPROVE_INDEX_DELTA",
            binding=dict(old_index_sha256=anchor_sha,delta_sha256=content_digest(delta),
                new_index_sha256=index_sha,plan_sha256=H),
            producer_worker=old_receipts["A05"]["actual_identity"]["worker_id"],
            reviewer_worker=old_receipts["A07"]["actual_identity"]["worker_id"],reviewer_role="A07")
        step=self.write("index-delta.json",dict(delta=delta,approval=approval))
        lineage=self.write("index-lineage.json",dict(schema="ua-project-index-lineage/1",
            root=str(index_root),anchor=anchor_ref,steps=[dict(path=str(step),sha256=sha_file(step))]))
        self.authority=ReviewAuthority(H,index_sha,self.verify)
        # A changed index with no approved continuity cannot reach gateways.
        with self.assertRaisesRegex(PermissionError,"approved additive lineage required"):
            self.execute(launch=True)
        self.config["project_index_lineage"]=dict(path=str(lineage),sha256=sha_file(lineage))
        install()
        self.deny_index=True
        with self.assertRaisesRegex(ValueError,"index_delta_approval"):
            self.execute(launch=True)
        self.deny_index=False
        self.assertEqual(self.gateway_opened,["A05","A07"])
        original_resource=self.resource.read_bytes()
        original_grant=receipt.read_bytes()
        original_policy=Path(self.config["operations"]["op"]["review_policy"]).read_bytes()
        self.now=self.scope["expires_ns"]+NS
        self.scope=dict(self.scope,operation_id="op-2",expires_ns=self.project["expires_ns"])
        self.review_scope=dict(self.scope,native_run_id="run-2",
            capability_sha256=content_digest(self.cap),native_peer=self.peer)
        self.policy=dict(self.policy,expires_ns=self.scope["expires_ns"],
                         scopes=[content_digest(self.review_scope)])
        policy=self.write("policy-2.json",self.policy)
        second=dict(scope=self.scope,capability=self.cap,native_run_id="run-2",
            assignments=[dict(trial["assignments"][0],value=90,
                basis=("controlled follow-up of protected failure evidence" if first_save_error
                       else "controlled follow-up of original reopened result"),
                evidence_refs=["sha256:"+sha_file(self.summary)])],
            summary_path=str(self.root/"summary-2.json"))
        op=json.loads(json.dumps(self.config["operations"]["op"]))
        op["review_policy"]=str(policy)
        op["preparation"].update(result_path=str(self.out/"result-2.mph"),
            progress_path=str(self.out/"progress-2.log"),parameter_updates={"T0":"90[K]"})
        new_bindings={};new_renewal={}
        for role,g in self.gateways.items():
            roster=dict(g.roster);prompts=[]
            for round_id,destination in (("initial",new_bindings),("renewal",new_renewal)):
                b=dict(task_id="task",plan_sha256=H,dispatch_id="second-"+round_id+"-"+role,
                    operation_id="op-2",host_id=g.enrollment["host_id"],
                    host_enrollment_sha256=content_digest(g.enrollment),role=role,scope="independent_review")
                b["idempotency_key"]=content_digest({k:b[k] for k in
                    ("task_id","plan_sha256","dispatch_id","operation_id","host_id")})
                prompt=role+" "+round_id+" a04_submit_independent_review: "+canonical(self.review_scope).decode()
                roster[b["idempotency_key"]]=dict(binding=b,prompt=prompt)
                destination[role]=b;prompts.append(prompt)
            count=g.client.count
            g.client=self.provider(role,*prompts)
            g.client.count=count
            self.pending_rosters[role]=roster
        op["review_bindings"]=[new_bindings,new_renewal]
        self.config["operations"]["op-2"]=op
        case["trials"].append(second)
        case["sealed"]=True
        self.assertEqual(project_sha256(self.project),stable_project)
        install()
        self.assertEqual(c_path.read_bytes(),original_commissioning)
        final_status=("APPROVED_CASES_SETTLED_WITH_FAILURE" if first_save_error
                      else "APPROVED_CASES_COMPLETED")
        self.assertEqual(self.execute(launch=True)["status"],final_status)
        self.assertEqual(c_path.read_bytes(),original_commissioning)
        self.assertIn("native_clock_event",{c["kind"] for c in signed_calls})
        self.assertTrue({"reserve","start","end"} <= {c["payload"]["phase"] for c in signed_calls
                                                     if c["kind"]=="native_clock_event"})
        self.assertIn("terminal",scientific_clock_phases)
        self.assertFalse({"reserve","start","end"} & set(scientific_clock_phases))
        self.assertEqual(scientific_fact_calls,[])
        self.assertTrue({"ua_native_prepared_worker","ua_current_resource_observation"} <= {c["kind"] for c in signed_calls})
        self.assertIn("ua_native_independent_review_record",{c["kind"] for c in signed_calls})
        self.assertEqual(len({c["nonce"] for c in signed_calls}),len(signed_calls))
        resumed=ClosedLoopController(self.cases).state("case")
        self.assertEqual(resumed["native_candidate_bindings"]["op"],old_state["native_candidate_bindings"]["op"])
        self.assertEqual(resumed["native_candidate_archive"]["op"],old_state["native_candidate_archive"]["op"])
        self.assertEqual(resumed["native_candidate_archive"]["op"]["run"]["status"],
                         "FAIL" if first_save_error else "COMPLETED")
        self.assertEqual(resumed["native_candidate_archive"]["op-2"]["run"]["status"],"COMPLETED")
        self.assertEqual(resumed["budgets"]["solve_count"],2)
        if delegated_first:
            self.assertIn("native_clock_initialize",{c["kind"] for c in signed_calls})
            self.assertEqual(scientific_initializations,[])
            self.assertEqual(resumed["ua_first_clock"],old_state["ua_first_clock"])
            self.assertEqual((self.clock.path.stat().st_dev,self.clock.path.stat().st_ino),original_clock_identity)
            self.assertEqual(node_path.read_bytes(),original_node)
        self.assertEqual(self.clock.status()["verified_elapsed_ns"],80*NS)
        self.assertEqual(self.clock.status()["remaining_settled_ns"],14320*NS)
        self.assertEqual(len(self.started_calls),4)
        for i in (0,2):
            self.assertCountEqual(self.started_calls[i:i+2],["A05","A07"])
        self.assertEqual(len(self.workers),2)
        self.assertEqual(len(self.c.inspect()),2)
        self.assertTrue(all(row["released"] for row in self.c.inspect()))
        self.assertEqual(self.resource.read_bytes(),original_resource)
        self.assertEqual(receipt.read_bytes(),original_grant)
        self.assertEqual(Path(self.config["operations"]["op"]["review_policy"]).read_bytes(),original_policy)
        self.assertIn("ua_project_index_lineage",self.authority_checks)
        self.assertIn("index_delta_approval",self.authority_checks)
        for role,g in self.gateways.items():
            self.assertTrue(g.verify_receipt(old_receipts[role]))
        self.assertEqual(self.execute()["status"],final_status)
        self.assertEqual(len(self.workers),2)
        self.assertEqual(len(self.started_calls),4)

    def test_production_expired_review_renews_same_operation(self):
        self.preparation_ns=360*NS
        result=self.execute()
        self.assertEqual(result["status"],"APPROVED_CASES_COMPLETED")
        self.assertEqual(len(self.started_calls),4)
        for i in (0,2):
            self.assertCountEqual(self.started_calls[i:i+2],["A05","A07"])
        self.assertEqual(len(self.workers),1)
        self.assertEqual(len(self.c.inspect()),1)
        self.assertEqual(self.clock.status()["verified_elapsed_ns"],40*NS)
        self.assertEqual(self.execute(),result)
        self.assertEqual(len(self.started_calls),4)

    def test_production_current_resource_denial_keeps_original_history(self):
        self.resource_observation["services"][0]["StartMode"]="Auto"
        with self.assertRaisesRegex(CoordinationError,"CURRENT_RESOURCE_ADMISSION_DENIED: .*not stopped and disabled"):
            self.execute()
        self.assertEqual(self.c.inspect(),[])
        self.assertEqual(self.clock.status()["verified_elapsed_ns"],0)
        self.assertEqual(self.workers,[])
        self.resource_observation["services"][0]["StartMode"]="Disabled"
        self.assertEqual(self.execute()["status"],"APPROVED_CASES_COMPLETED")
        self.assertCountEqual(self.started_calls,["A05","A07"])

    def test_production_missing_signer_fails_before_claim(self):
        self.missing_signer="A07"
        with self.assertRaisesRegex(PermissionError,"signer audit absent"):
            self.execute()
        self.assertEqual(self.c.inspect(),[])
        self.assertEqual(self.workers,[])
        self.assertCountEqual(self.started_calls,["A05","A07"])

    def test_production_denied_project_and_independent_veto(self):
        self.deny_project=True
        with self.assertRaisesRegex(ValueError,"verification rejected"):
            self.execute()
        self.assertEqual(self.started_calls,[])
        self.deny_project=False
        self.deny_role="A07"
        with self.assertRaisesRegex(PermissionError,"did not allow"):
            self.execute()
        self.assertEqual(self.c.inspect(),[])
        self.assertEqual(self.workers,[])

    def test_live_resource_change_stops_owned_worker_and_retains_clock(self):
        self.live_resource_change=True
        with self.assertRaisesRegex(PermissionError,"not stopped and disabled"):
            self.execute()
        self.assertEqual(len(self.workers),1)
        self.assertEqual(self.workers[0].job.exit_code(),124)
        self.assertFalse(self.c.get(operation_id="op")["released"])
        self.assertEqual(set(self.clock.attempt("op")[1]),{"reserve","start"})
        self.assertIsNone(self.clock.status()["remaining_settled_ns"])
        self.assertFalse(self.summary.exists())

    def test_owned_worker_wait_observes_resource_before_result(self):
        from server.pc10_comsol_host import OwnedComsolWorker
        from unittest.mock import Mock
        worker=object.__new__(OwnedComsolWorker)
        worker.connection=Mock()
        worker.connection.poll.side_effect=[False,False,True]
        worker.connection.recv_bytes.return_value=b'{"worker_pid":101,"action":"solve","at_ns":1,"monotonic_ns":1}'
        worker.job=Mock()
        worker.job.pid=101
        worker.job.active.return_value=1
        worker.events=[]
        worker.observe_live=Mock()
        with patch("server.pc10_comsol_host.time.monotonic",side_effect=[0,1,3,3]):
            record=Mock()
            response=worker._receive("solve",record)
        worker.observe_live.assert_called_once_with()
        record.assert_called_once_with("worker_solve",response)
        self.assertEqual(worker.events,[response])

    def test_production_owned_stop_retains_unsettled_original(self):
        self.force_stop=True
        with self.assertRaisesRegex(EOFError,"controlled deadline"):
            self.execute()
        self.assertEqual(self.workers[0].job.exit_code(),124)
        self.assertFalse(self.c.get(operation_id="op")["released"])
        self.assertEqual(set(self.clock.attempt("op")[1]),{"reserve","start"})
        self.assertIsNone(self.clock.status()["remaining_settled_ns"])
        self.assertFalse(self.summary.exists())
        self.assertEqual(self.execute()["status"],"HOLD_ORIGINAL_NATIVE_OPERATION")
        self.assertEqual(len(self.workers),1)
        self.assertCountEqual(self.started_calls,["A05","A07"])

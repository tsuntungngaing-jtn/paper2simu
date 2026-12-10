"""Trusted Windows host composition for UA-FIELD-01.

Consumes existing independently enrolled authority, role gateways, protected
project configuration and original resource/clock. No MCP entry, arbitrary
callback from JSON, privilege bootstrap, signer key, or new executor.
"""
import hashlib
import json
import os
import socket
from pathlib import Path
import time
from threading import Timer

from . import shared_guard
from .a04_windows_peer import local_process_identity
from .autonomous_exploration import validate_candidate
from .autonomous_a04_review import KINDS, authorize_scope
from .historical_evidence import canonical as encoded
from .native_execution_bridge import NativeExecutionBridge
from .native_solve_accounting import NS
from .persistent_native_clock import observed_duration
from .pc10_comsol_host import OwnedComsolWorker, ReturnedSolverError
from .pc10_comsol_worker import PREPARE
from .pc10_host_primitives import canonical, protected, sha_file, source_digest, read_ref
from .pc10_native_entry import RunAudit
from .pc10_native_policy import durable
from .review_authority import ReviewAuthority, content_digest, require_verified, require_permission as require
from .ua_case_cycle import execute_case_cycle, _validate, APPEND_SCHEMA, project_grant, project_sha256, project_authorized, trial_approval
from .ua_native_review import GatewaySignerDispatch, ProtectedNativeReviewHost, gateway_native_review_authority, _role_gateways

SCHEMA="ua-production-host/1"
APPEND_HOST_SCHEMA="ua-production-host/2"
CONFIG_FIELDS={"schema","project","worker_python","worker_python_sha256","source_sha256",
               "a04_registry","operations","resource_receipt","recovery_trust"}
OP_FIELDS={"preparation","parameter_bindings","phase_review","review_policy","review_trust",
           "review_audits","review_bindings","audit_root","clock_evidence_root"}


def validate_host_configuration(config):
    require(isinstance(config,dict) and isinstance(config.get("project"),dict),
            "exact approved host composition configuration required")
    append=config["project"].get("schema")==APPEND_SCHEMA
    required=CONFIG_FIELDS|{"project_grant_receipt","project_grant_trust"} if append else CONFIG_FIELDS
    optional={"project_index_lineage","node_delegation"} if append else set()
    require(config.get("schema")== (APPEND_HOST_SCHEMA if append else SCHEMA)
            and required<=set(config)<=required|optional,
            "exact versioned host composition configuration required")


def _verify_project_index_lineage(config,authority,administrator_sid,roots,anchor_sha,protect):
    """Use the existing additive evidence index, not a new authority or ledger.

    The dual-signed grant binds its initial index. Every later index must be
    an independently accepted additive extension of those exact original
    bytes. Current authority is still mandatory for the resulting index.
    """
    from .native_first import digest
    from .dynamic_evidence import approve_delta
    from .receipt_evidence import load_receipt
    require(digest(anchor_sha) and digest(authority.index_sha256),"actual project index digests required")
    ref=config.get("project_index_lineage")
    if ref is None:
        require(anchor_sha==authority.index_sha256,"original index changed; approved additive lineage required")
        return
    def private(path):
        p=protect(path,administrator_sid)
        require(not any(p.is_relative_to(root) for root in roots),
                "project index evidence outside native writable roots required")
        return p
    def read(item):
        p=private(item["path"])
        private(p.parent)
        return read_ref(item,administrator_sid,protect=protect)
    lineage=read(ref)
    require(isinstance(lineage,dict) and set(lineage)=={"schema","root","anchor","steps"}
            and lineage["schema"]=="ua-project-index-lineage/1"
            and isinstance(lineage["steps"],list) and len(lineage["steps"])<=128,
            "exact bounded additive index lineage required")
    root=private(lineage["root"])
    require(root.is_dir(),"original private evidence root required")
    index=read(lineage["anchor"])
    require(isinstance(index,dict) and content_digest(index)==anchor_sha,
            "original signed project index anchor changed")
    def validate_entries(entries,merged):
        require(isinstance(entries,dict),"actual evidence index entries required")
        for ident,entry in entries.items():
            require(isinstance(ident,str) and ident and isinstance(entry,dict)
                    and set(entry)=={"path","sha256"} and isinstance(entry["path"],str),
                    "exact evidence receipt reference required")
            name=Path(entry["path"])
            require(not name.is_absolute() and ".." not in name.parts,
                    "evidence receipt outside approved root")
            p=private(root/name)
            require(p.is_relative_to(root),"evidence receipt outside approved root")
            load_receipt(root,merged,ident)
    validate_entries(index,index)
    steps=[]
    for step_ref in lineage["steps"]:
        step=read(step_ref)
        require(isinstance(step,dict) and set(step)=={"delta","approval"}
                and isinstance(step["delta"],dict) and isinstance(step["approval"],dict),
                "exact independently approved index delta required")
        validate_entries(step["delta"],dict(index,**step["delta"]))
        # Adapt only the input index identity for the existing verifier.
        # Never manufacture an approval for a historical index or a grant.
        previous=ReviewAuthority(authority.plan_sha256,content_digest(index),
            lambda kind,payload: kind=="index_delta_approval" and authority.verify(kind,payload) is True)
        result=approve_delta(root,index,step["delta"],step["approval"],previous)
        index=result["index"]
        steps.append(step_ref)
    require(content_digest(index)==authority.index_sha256,
            "current index is not the approved additive continuation")
    require_verified(authority,"ua_project_index_lineage",{
        "project_sha256":project_sha256(config["project"]),"plan_sha256":authority.plan_sha256,
        "anchor_sha256":anchor_sha,"current_index_sha256":authority.index_sha256,
        "lineage":ref,"steps":steps})


def signed_project_authority(config,authority,administrator_sid,roots,*,now_ns=None,protect=None):
    """Verify actual signed stable project grant using separately enrolled trust.

    Reuses existing independent reviewer/resource-admin signature protocol with
    a distinct UA_PROJECT_GRANT purpose. No issuance and no use of recovery
    trust without independently verified new-work enrollment. Other actual
    native/role/resource/clock checks remain delegated unchanged.
    """
    from cryptography.exceptions import InvalidSignature
    from .historical_evidence import _signer
    validate_host_configuration(config)
    if config["schema"]==SCHEMA:
        return authority
    now_ns=_now_ns if now_ns is None else now_ns
    protect=protected if protect is None else protect
    grant=project_grant(config["project"])
    trust_ref=config["project_grant_trust"]; receipt_ref=config["project_grant_receipt"]
    from .ua_node_delegation import read_project_artifact
    trust=read_ref(trust_ref,administrator_sid,protect=protect)
    trust_path=protect(trust_ref["path"],administrator_sid)
    protect(trust_path.parent,administrator_sid)
    packet_path,packet=read_project_artifact(config,administrator_sid,receipt_ref,"UA_PROJECT_GRANT",
                                             roots=roots,protect=protect,now_ns=now_ns)
    require(not any(p.is_relative_to(root) for p in (trust_path,packet_path) for root in roots),
            "project authorization must be outside native writable roots")
    require(isinstance(trust,dict) and set(trust)=={"host_id","resource_id","principals"}
            and trust["host_id"]==socket.gethostname().casefold()
            and trust["resource_id"]==grant["resource_id"]
            and isinstance(packet,dict) and set(packet)=={"statement","review","approval"},
            "actual scoped project signature trust/packet required")
    statement=packet["statement"]
    require(isinstance(statement,dict),"actual project grant statement required")
    anchor_sha=statement.get("index_sha256")
    from .ua_node_delegation import grant_statement, read_node_delegation, delegated_packet_signers
    expected=grant_statement(config,administrator_sid,anchor_sha)
    node=None
    if "node_delegation" in config:
        _,resource=read_project_artifact(config,administrator_sid,config["resource_receipt"],"RESOURCE",
                                         roots=roots,protect=protect,now_ns=now_ns)
        node,node_trust,_,_=read_node_delegation(config,administrator_sid,roots,protect=protect,
                                                now_ns=now_ns,resource=resource)
        require(node_trust==trust,"original node/project trust differs")
    require(statement==expected and grant["plan_sha256"]==authority.plan_sha256,
            "signed stable project grant differs")
    try:
        if node is None:
            reviewer=_signer(packet["review"],"independent_reviewer",trust,statement)
            approver=_signer(packet["approval"],"resource_admin",trust,statement,packet["review"])
        else:
            reviewer,approver=delegated_packet_signers(packet,trust,statement,node)
    except (KeyError,TypeError,ValueError,InvalidSignature) as exc:
        raise PermissionError("actual independent project grant signatures rejected") from exc
    require(reviewer!=approver and packet["review"]["principal"]!=packet["approval"]["principal"]
            and packet["review"]["signed_at"]<=packet["approval"]["signed_at"],
            "independent project grant signers/chronology required")
    enrollment=dict(project_sha256=expected["project_sha256"],reference=trust_ref,
                    trust=trust,purpose="UA_PROJECT_GRANT",resource_receipt=config["resource_receipt"])
    require_verified(authority,"ua_project_grant_trust_enrollment",enrollment)
    _verify_project_index_lineage(config,authority,administrator_sid,roots,anchor_sha,protect)
    def verify(kind,payload):
        if kind!="ua_project_grant":
            return authority.verify(kind,payload) is True
        if payload!=grant or now_ns()>=grant["expires_ns"]:
            return False
        try:
            if (read_ref(trust_ref,administrator_sid,protect=protect)!=trust
                    or read_project_artifact(config,administrator_sid,receipt_ref,"UA_PROJECT_GRANT",
                                             roots=roots,protect=protect,now_ns=now_ns)[1]!=packet):
                return False
            if node is not None:
                _,resource=read_project_artifact(config,administrator_sid,config["resource_receipt"],"RESOURCE",
                                                 roots=roots,protect=protect,now_ns=now_ns)
                if read_node_delegation(config,administrator_sid,roots,protect=protect,
                                        now_ns=now_ns,resource=resource)[0]!=node:
                    return False
            _verify_project_index_lineage(config,authority,administrator_sid,roots,anchor_sha,protect)
            return (authority.verify("ua_project_grant_trust_enrollment",enrollment) is True
                    and authority.verify("ua_project_grant_live",{
                        "project_sha256":expected["project_sha256"],"receipt":receipt_ref,
                        "trust":trust_ref}) is True)
        except (OSError,ValueError,TypeError,KeyError):
            return False
    return ReviewAuthority(authority.plan_sha256,authority.index_sha256,verify)


def _now_ns():
    return time.time_ns()


def _read_protected(path,sid):
    p=protected(path,sid)
    protected(p.parent,sid)
    return json.loads(p.read_bytes())


def _peer(scope, registry, sid):
    me=local_process_identity(os.getpid())
    rows=_read_protected(registry,sid)
    require(isinstance(rows,list),"actual enrolled A04 registry required")
    matches=[r for r in rows if r.get("role")=="A04" and r.get("sid")==me["sid"]
             and r.get("pid")==me["pid"] and r.get("birth_ns")==me["birth_ns"]
             and r.get("endpoint_id")==scope["endpoint_id"]]
    require(len(matches)==1,"actual live A04 registration required")
    row=matches[0]
    require(type(row["expires_ns"]) is int and _now_ns()<row["expires_ns"]
            and row["worker_id"]==scope["actor_id"] and row["session_id"]==scope["session_id"],
            "actual A04 registration expired or differs")
    return dict(role="A04",actor_id=row["worker_id"],session_id=row["session_id"],
                endpoint_id=row["endpoint_id"],os_identity=me["sid"],
                process_id=me["pid"],process_created_ns=me["birth_ns"])


def read_local_resource_receipt(config,administrator_sid,resource_id,*,protect):
    """Read the actual resource host's protected receipt before opening local
    ledgers or launching role processes. Controller identity is not the
    resource host identity; this entry must execute on the resource host.
    """
    ref=config["resource_receipt"]
    from .ua_node_delegation import read_project_artifact
    path,resource=read_project_artifact(config,administrator_sid,ref,"RESOURCE",protect=protect)
    require(isinstance(resource,dict)
            and resource.get("resource_id")==resource_id
            and isinstance(resource.get("host"),str)
            and resource["host"].casefold()==socket.gethostname().casefold()
            and resource.get("administrator_sid")==administrator_sid,
            "RESOURCE_EXECUTION_HOST_MISMATCH: original resource host/administrator required")
    require(resource.get("disposition")=="EXCLUSIVE_ADMITTED"
            and isinstance(resource.get("roots"),list)
            and isinstance(resource.get("observations"),list) and resource["observations"]
            and isinstance(resource.get("current_admission"),dict),
            "actual original exclusive resource and current control receipt required")
    return resource


def verify_local_resource_receipt(config,resource,authority,administrator_sid,roots,*,protect):
    """Same verification at the enrolled gateway and native composition entry."""
    ref=config["resource_receipt"]
    from .ua_node_delegation import read_project_artifact
    path,retained=read_project_artifact(config,administrator_sid,ref,"RESOURCE",roots=roots,protect=protect)
    require(retained==resource and not any(path.is_relative_to(root) for root in roots)
            and {canonical(x) for x in resource["roots"]}==set(roots),
            "original resource roots or protected receipt differ")
    for item in resource["observations"]:
        p=protect(item["path"],administrator_sid)
        require(not any(p.is_relative_to(root) for root in roots)
                and p.is_file() and sha_file(p)==item["sha256"],
                "original resource evidence changed")
    require_verified(authority,"ua_original_resource_receipt",{"reference":ref,"receipt":resource})


def verify_local_worker_deployment(config,administrator_sid,roots):
    """Only the resource-side deployment can satisfy the approved Worker pin."""
    python=canonical(config["worker_python"])
    require(sha_file(python)==config["worker_python_sha256"]
            and source_digest()==config["source_sha256"],"approved Worker deployment differs")
    registry=_private(config["a04_registry"],administrator_sid,roots)
    return python,registry


def verify_local_recovery_trust(config,runtime,authority,administrator_sid,coordinator):
    """Reuse the original protected trust; never use a controller-side copy."""
    ref=config["recovery_trust"]
    path=_private(ref["path"],administrator_sid,coordinator.roots())
    trust=read_ref(ref,administrator_sid,protect=protected)
    require(isinstance(trust,dict) and trust.get("host_id")==socket.gethostname().casefold()
            and trust.get("resource_id")==coordinator.resource_id
            and (not runtime.reconciliation_trust or canonical(runtime.reconciliation_trust)==path),
            "original resource reconciliation trust mismatch")
    require_verified(authority,"ua_original_recovery_trust",
                     {"reference":ref,"resource_receipt":config["resource_receipt"],"trust":trust})
    return trust


def _pending_trials(project,coordinator,*,case_id=None):
    """Only claim-free original operations may need fresh launch admission.

    An existing claim is never retried, even if its old lease or reviewer
    scope expired. The case-cycle consumer still independently verifies the
    exact original binding and recovered or completed result.
    """
    pending=[]
    from .ua_case_cycle import selected_cases
    for case in selected_cases(project,case_id):
        for trial in case["trials"]:
            scope=trial["scope"]
            row=coordinator.get(operation_id=scope["operation_id"])
            if row is None:
                pending.append((case,trial))
                continue
            request=row["request"]
            require(row["kind"]=="native_solve" and request.get("scope")==scope
                    and request.get("native_run_id")==trial["native_run_id"]
                    and request.get("clock_path")==case["clock_path"]
                    and request.get("ua_contract")=="UA-20261208",
                    "original existing native claim binding differs")
    return pending


def _private(path,sid,roots,*,directory=False):
    p=protected(path,sid)
    require((p.is_dir() if directory else p.is_file())
            and not any(p.is_relative_to(root) for root in roots),
            "existing protected state outside native outputs required")
    return p


def enrolled_native_adapter_route(scope,capability):
    """Resolve the existing strict production adapter, not tool discovery.

    Route and capability belong to the immutable original trial. Never
    change them to bypass an unavailable adapter or unresolved claim.
    """
    from .native_first import UA_CONTRACT
    require(scope["solver"]=="comsol" and scope["route"]==OwnedComsolWorker.route
            and scope["operation"]=="solve" and capability.get("route")==scope["route"]
            and capability.get("ua_contract")==UA_CONTRACT
            and capability.get("phase_protocol")=="OBSERVED_HELD_CALL",
            "actual COMSOL held-call capability required: original strict native adapter unavailable")
    return scope["route"]


def _validate_preparation(case,trial,op):
    scope=trial["scope"]; prep=op["preparation"]
    enrolled_native_adapter_route(scope,trial["capability"])
    require(isinstance(prep,dict) and set(prep)==(PREPARE-{"action"})|{"parameter_updates","qoi_readbacks"}
            and prep["mph_sha256"]==scope["model_sha256"]
            and prep["output_root"]==scope["output_root"],"exact native preparation scope required")
    require(sha_file(canonical(prep["model_path"]))==scope["model_sha256"],"original input model changed")
    root=Path(scope["output_root"])
    for name in ("result_path","progress_path"):
        p=canonical(prep[name],False)
        require(p.is_relative_to(root) and p!=Path(prep["model_path"]),
                "output outside approved scope or aliases original")
    require(prep["result_path"]!=prep["progress_path"],"distinct native output paths required")
    assignments=validate_candidate(case["spec"],trial["assignments"])["assignments"]
    bindings=op["parameter_bindings"]
    require(isinstance(bindings,dict) and set(bindings)=={a["quantity_id"] for a in assignments},
            "exact approved physical parameter bindings required")
    expected={}
    from .pc10_research import NAME, UNIT, number
    for a in assignments:
        b=bindings[a["quantity_id"]]
        require(isinstance(b,dict) and set(b)=={"name","unit"} and isinstance(b["name"],str)
                and NAME.fullmatch(b["name"]) and isinstance(b["unit"],str) and UNIT.fullmatch(b["unit"])
                and b["unit"]==a["unit"] and number(a["value"])
                and b["name"] not in expected,"bounded actual numeric parameter required")
        expected[b["name"]]=format(a["value"],".17g")+("["+a["unit"]+"]" if a["unit"]!="1" else "")
    require(prep["parameter_updates"]==expected,"native parameter updates differ from approved candidate")
    criteria=case["spec"]["acceptance_spec"]["criteria"]
    qois=prep["qoi_readbacks"]
    require(isinstance(qois,dict) and set(qois)=={c["id"] for c in criteria},
            "all frozen QoI definitions required")
    for c in criteria:
        q=qois[c["id"]]
        require(isinstance(q,dict) and set(q)=={"expression","unit","dataset_tag","solution_tag","inner","outer"}
                and q["unit"]==c["unit"] and isinstance(q["expression"],str) and 0<len(q["expression"].strip())<=1024
                and all(isinstance(q[k],str) and NAME.fullmatch(q[k]) for k in ("dataset_tag","solution_tag"))
                and all(type(q[k]) is int and q[k]>=1 for k in ("inner","outer")),
                "exact approved QoI expression/dataset/solution required")


def verify_retained_clock_observation(path,payload,trial,contract_sha256,state_sid,*,now_ns,protect):
    """Validate the existing resource-side clock receipt, without issuing
    independent authority or using another ledger. No live-process requirement
    for completed history; the separate independent verifier still authenticates
    provenance and original reconciliation evidence.
    """
    scope=trial["scope"]
    event=payload["event"]
    phase=payload["phase"]
    p=protect(path,state_sid)
    protect(p.parent,state_sid)
    require(p.is_file() and not p.is_relative_to(Path(scope["output_root"])),
            "original private clock observation required")
    raw=json.loads(p.read_bytes())
    require(isinstance(raw,dict) and set(raw)=={"kind","payload","observation","host","recorded_ns"}
            and raw["kind"]=="native_clock_event" and raw["payload"]==payload
            and payload["contract_sha256"]==contract_sha256
            and event["operation_id"]==scope["operation_id"]
            and event["native_run_id"]==trial["native_run_id"]
            and content_digest(raw["observation"])==event["evidence_sha256"],
            "original clock observation binding differs")
    peer=raw["host"]; obs=raw["observation"]
    require(isinstance(peer,dict) and set(peer)=={"sid","pid","birth_ns"}
            and peer["sid"]==state_sid and type(peer["pid"]) is int and peer["pid"]>0
            and type(peer["birth_ns"]) is int and type(raw["recorded_ns"]) is int
            and type(event["at_ns"]) is int
            and 0<peer["birth_ns"]<=event["at_ns"]<=raw["recorded_ns"]<=now_ns()
            and isinstance(obs,dict),"original clock observer identity/chronology differs")
    if phase=="reserve":
        require(set(obs)=={"scope","peer"} and obs["scope"]==scope
                and obs["peer"]["role"]=="A04"
                and all(obs["peer"][k]==scope[k] for k in ("actor_id","session_id","endpoint_id"))
                and (obs["peer"]["os_identity"],obs["peer"]["process_id"],obs["peer"]["process_created_ns"])
                    ==(peer["sid"],peer["pid"],peer["birth_ns"])
                and event["grant_sha256"]==event["evidence_sha256"]
                and event["case_id"]==scope["case_id"] and event["resource_id"]==scope["resource_id"]
                and event["provider"]==scope["route"],"original clock reservation observation differs")
    elif phase=="start":
        require(obs.get("phase")=="call_started" and obs.get("at_ns")==event["at_ns"]
                and isinstance(obs.get("nonce"),str) and bool(obs["nonce"]),
                "original native start observation differs")
    elif phase=="end":
        require(obs.get("phase")=="call_return" and obs.get("call_end_ns")==event["at_ns"]
                and type(obs.get("call_start_ns")) is int
                and ("elapsed_mono_ns" not in event or
                     (type(event["elapsed_mono_ns"]) is int and event["elapsed_mono_ns"] == observed_duration(obs)))
                and type(event.get("call_start_ns",obs["call_start_ns"])) is int
                and event.get("call_start_ns",obs["call_start_ns"])==obs["call_start_ns"]
                and 0<obs["call_start_ns"]<=event["at_ns"]<=obs.get("at_ns",0)
                and isinstance(obs.get("nonce"),str) and bool(obs["nonce"]),
                "original native end observation differs")
    elif phase=="terminal":
        owned=(obs.get("owned_terminal") if "save_failure" in obs or "solve_failure" in obs
               else obs.get("saved",{}).get("owned_terminal"))
        require(obs.get("case_id")==scope["case_id"] and obs.get("operation_id")==scope["operation_id"]
                and obs.get("native_run_id")==trial["native_run_id"]
                and obs.get("model_sha256")==scope["model_sha256"]
                and isinstance(owned,dict) and owned.get("exit_observed_ns")==event["at_ns"]
                and type(owned.get("active_processes")) is int and owned["active_processes"]==0,
                "original terminal clock observation differs")
    else:
        raise PermissionError("local clock receipt is not a normal observed phase")
    return raw


def retain_live_fact(kind,payload,op,host,state_sid,*,details=None,protect=protected):
    """Retain one deterministic fact using the existing private operation evidence root.

    Caller is the actual pinned A04 composition, not a tool or model request.
    Never persist the raw OS process inventory or credentials. The verifier
    reads the same exact content-addressed fact; no new authority or ledger.
    """
    require(kind in {"ua_native_prepared_worker","ua_current_resource_observation"}
            and host["sid"]==state_sid,"actual original fact writer required")
    root=protect(op["clock_evidence_root"],state_sid)
    require(root.is_dir() and not root.is_relative_to(Path(payload["scope"]["output_root"])),
            "private original fact root required")
    path=root/("fact-"+content_digest(dict(kind=kind,payload=payload))+".json")
    record=dict(kind=kind,payload=payload,host=host,details=details,
                policy_sha256=sha_file(op["review_policy"]))
    if os.path.lexists(path):
        actual=json.loads(protect(path,state_sid).read_bytes())
        require({k:v for k,v in actual.items() if k!="recorded_ns"}==record,
                "conflicting retained original fact")
    else:
        durable(path,dict(record,recorded_ns=time.time_ns()))
    return path


class _OwnedWorkerAdapter:
    """Translate existing OwnedComsolWorker protocol into the strict bridge."""
    route="comsol_java_mph"

    def __init__(self,*,case,trial,op,clock,python,source_sha,authority,peer,state_sid,phase_review):
        self.case=case; self.trial=trial; self.op=op; self.clock=clock
        self.scope=trial["scope"]; self.run=trial["native_run_id"]
        self.python=python; self.source_sha=source_sha; self.authority=authority
        self.peer=peer; self.state_sid=state_sid; self.phase_review=phase_review
        self.worker=None; self.bridge=None; self.audit=None; self.outer=None
        self.refs=[]; self.observations={}; self.stop_requested=False
        self.saved=None; self.terminal=None; self.failure={}

    def record(self,kind,payload):
        ref=self.audit.record(kind,payload)
        self.refs.append(ref)
        return ref

    def recheck(self):
        gate=self.bridge._write_gate(self.scope)
        require(gate["binding_sha256"]==self.bridge._gate["binding_sha256"]
                and not self.stop_requested and not self.bridge._stop_attempted
                and _now_ns()<self.scope["expires_ns"],"original A04 grant/owned operation unavailable")
        row=self.bridge.c.get(job_id=self.bridge._row["job_id"])
        require(row and not row["released"] and row["owner"]==self.bridge._row["owner"]
                and row["state"] in {"launching","running"},"original owned claim unavailable")

    def observe_live(self):
        # Use the original exact resource grant, not a fresh AI review or
        # a new reservation. Independent outer/solve timers keep running.
        self.recheck()
        require(callable(self.bridge.resource_recheck),"original resource observer required")
        observation=self.bridge.resource_recheck(self.scope,self.bridge.c.roots(),False)
        self.record("current_resource_recheck",observation)
        self.recheck()

    def prepare_held(self):
        self.recheck()
        p=self.op["preparation"]
        require(sha_file(canonical(p["model_path"]))==self.scope["model_sha256"],"original input changed")
        require(all(not os.path.lexists(p[k]) for k in ("result_path","progress_path")),
                "original fresh native outputs required")
        me=self.peer()
        host=dict(sid=me["os_identity"],pid=me["process_id"],birth_ns=me["process_created_ns"])
        self.audit=RunAudit(Path(self.op["audit_root"]),self.scope["operation_id"],
                            host,sha_file(self.op["review_policy"]))
        self.record("reservation",self.bridge._row)
        self.worker=OwnedComsolWorker(python=self.python,scope=self.scope,row=self.bridge._row,
                        run_id=self.run,preparation=p,recheck=self.recheck)
        self.worker.observe_live=self.observe_live
        self.outer=Timer(max(0,self.scope["expires_ns"]-_now_ns())/NS,
                         lambda:self.owned_stop(self.bridge._row["job_id"],self.run))
        self.outer.daemon=True
        self.outer.start()
        self.record("owned_worker",self.worker.launch())
        hello=self.worker.hello(self.record)
        require(hello["source_sha256"]==self.source_sha and Path(hello["python"])==self.python,
                "actual enrolled Worker deployment differs")
        prepared=self.worker.prepare_held(self.record)
        require(prepared.get("held") is True and prepared.get("parameter_readback")==p["parameter_updates"]
                and prepared.get("vendor_build")==self.phase_review["vendor_build"]
                and prepared.get("solver_tag")==self.phase_review["production_solver_tag"]
                and prepared.get("comsol_version")==p["version"],"actual prepared solver/phase review mismatch")
        facts={"scope":self.scope,"preparation":p,"prepared":prepared,
               "phase_review":self.phase_review,"worker_identity":self.worker.identity}
        retain_live_fact("ua_native_prepared_worker",facts,self.op,host,self.state_sid,
                         details={"hello":hello},protect=protected)
        require_verified(self.authority,"ua_native_prepared_worker",facts)
        self.recheck()

    def solve_once(self):
        raise PermissionError("direct unobserved worker call prohibited")

    def solve_held(self,*,arm,before_release,started,returned):
        def ready(obs):
            require(obs.get("phase")=="ready","actual worker held barrier required")
            self.record("held_barrier",obs)
            arm()
        def start(obs):
            self.observations["start"]=obs
            started()
        def end(obs):
            require("start" in self.observations
                    and self.observations["start"]["nonce"]==obs["nonce"]
                    and type(obs.get("call_start_ns")) is int
                    and self.observations["start"]["at_ns"]<=obs["call_start_ns"]<=obs["call_end_ns"],
                    "actual original call start/end differs")
            self.observations["end"]=obs
            returned()
        try:
            self.worker.solve_once(arm=ready,before_release=before_release,
                                   started=start,returned=end,record=self.record)
        except ReturnedSolverError as error:
            observation=self.observations.get("end",{})
            require(observation.get("phase")=="call_return" and observation.get("ok") is False,
                    "explicit original failed solver return required")
            self._record_failure("solve_failure",error)

    def _record_failure(self,kind,error):
        failure=dict(type=type(error).__name__,message=str(error)[:8192])
        self.record(kind,failure)
        self.failure={kind:failure}
        self.bridge._stop()

    def save_and_close(self):
        if self.failure:
            return
        self.recheck()
        p=self.op["preparation"]
        try:
            saved=self.worker.save_and_close(self.record)
            require(isinstance(saved,dict) and saved.get("reopened_nonempty") is True
                    and saved.get("result_path")==p["result_path"]
                    and saved.get("parameter_readback")==p["parameter_updates"]
                    and sha_file(canonical(p["result_path"]))==saved.get("result_sha256"),
                    "actual reopened model/parameter/digest mismatch")
        except (OSError, EOFError, RuntimeError, ValueError) as error:
            # The bridge still requires its authenticated call end and the
            # original owned-process terminal proof before settling the clock.
            self._record_failure("save_failure",error)
        else:
            self.saved=saved

    def observe_phase(self,phase,scope,run):
        require(scope==self.scope and run==self.run and phase in self.observations,
                "actual phase observation unavailable")
        obs=self.observations[phase]
        at=(obs["at_ns"] if phase=="start" else obs["call_end_ns"] if phase=="end"
            else self.terminal["exit_observed_ns"])
        if phase!="terminal":
            require_verified(self.authority,"ua_native_observed_phase",{"scope":scope,"phase":phase,
                             "observation":obs,"phase_review":self.phase_review,"evidence":list(self.refs)})
        event = dict(operation_id=scope["operation_id"],native_run_id=run,at_ns=at,
                     evidence_sha256=content_digest(obs))
        if phase == "end":
            event["call_start_ns"] = obs["call_start_ns"]
            event["elapsed_mono_ns"] = observed_duration(obs)
        return event

    def clock_record(self,phase,event,observation):
        observation=self.observations[phase] if observation is None else observation
        require(content_digest(observation)==event["evidence_sha256"],"clock observation digest differs")
        contract,_=self.clock.attempt(self.scope["operation_id"])
        payload=dict(contract_sha256=contract["contract_sha256"],phase=phase,event=event)
        root=protected(self.op["clock_evidence_root"],self.state_sid)
        if phase=="reserve":
            peer=self.peer()
            host=dict(sid=peer["os_identity"],pid=peer["process_id"],birth_ns=peer["process_created_ns"])
        else:
            host=self.audit.host
        path=root/("clock-"+content_digest(payload)+".json")
        durable(path,dict(kind="native_clock_event",payload=payload,observation=observation,
                          host=host,recorded_ns=_now_ns()))
        # Check the actual retained record before the original Clock consumes it.
        verify_retained_clock_observation(path,payload,self.trial,contract["contract_sha256"],
                                          self.state_sid,now_ns=_now_ns,protect=protected)

    def owned_stop(self,job_id,run):
        require(job_id==self.bridge._row["job_id"] and run==self.run,"owned original run required")
        self.stop_requested=True
        if self.worker is not None and self.worker.controller is not None:
            self.worker.controller.owned_stop(job_id,run)

    def verify_terminal(self,scope,row,run):
        require(self.failure
                or (not self.stop_requested and self.saved is not None),
                "original normal return or observed execution failure required")
        until=time.monotonic()+10
        while self.worker.job.active() and time.monotonic()<until:
            time.sleep(.01)
        proof=self.worker.controller.verify_terminal(scope,row,run)
        require(type(proof["exit_code"]) is int and type(proof["active_processes"]) is int
                and proof["active_processes"]==0
                and (self.failure or proof["exit_code"]==0),
                "actual owned terminal proof required")
        if self.failure and proof["stop_requested_ns"] is not None:
            require(self.observations["end"]["call_end_ns"]<=proof["stop_requested_ns"]
                    <=proof["exit_observed_ns"],"failure stop must follow the original solver return")
        self.record("owned_terminal",proof)
        summary=dict(case_id=scope["case_id"],operation_id=scope["operation_id"],native_run_id=run,
                     model_sha256=scope["model_sha256"],
                     candidate_id=validate_candidate(self.case["spec"],self.trial["assignments"])["candidate_id"],
                     artifacts=[],observations={})
        if self.failure:
            summary.update(saved=None,owned_terminal=proof,evidence=self.refs,**self.failure)
        else:
            prep=self.op["preparation"]
            for key in ("result_path","progress_path"):
                path=canonical(prep[key])
                summary["artifacts"].append(dict(path=str(path),sha256=sha_file(path)))
            summary.update(saved=dict(self.saved,owned_terminal=proof,evidence=self.refs),
                           observations=self.saved.get("qoi_observations",{}))
        path=Path(self.trial["summary_path"])
        protected(path.parent,self.state_sid)
        raw=encoded(summary)
        require(hashlib.sha256(raw).hexdigest()==content_digest(summary),"summary encoding mismatch")
        with path.open("xb") as out:
            out.write(raw);out.flush();os.fsync(out.fileno())
        self.observations["terminal"]=summary
        self.terminal=dict(proof,owned_evidence_sha256=proof["evidence_sha256"],
                           evidence_sha256=hashlib.sha256(raw).hexdigest())
        return dict(self.terminal)

    def close(self):
        if self.outer is not None:
            self.outer.cancel();self.outer.join()
        if self.worker is not None:
            self.worker.close()


def run_ua_project(config_path,*,runtime,authority,administrator_sid,gateways,commissioning_ref=None,case_id=None):
    """Production host API: existing live resource/approval/gateway objects.

    Intended for an already commissioned trusted A04 service, not a model tool
    or administrator impersonation. Missing actual host integration fails closed.
    """
    require(isinstance(authority,ReviewAuthority) and runtime.require_a04_gate is True
            and runtime.tool_role=="operator","existing strict enrolled host required")
    config_path=protected(config_path,administrator_sid)
    protected(config_path.parent,administrator_sid)
    raw=config_path.read_bytes()
    config=json.loads(raw)
    validate_host_configuration(config)
    require_verified(authority,"ua_production_host_configuration",config)
    project=config["project"]; ops=config["operations"]
    resource=read_local_resource_receipt(config,administrator_sid,runtime.resource_id,protect=protected)
    if commissioning_ref is not None:
        from .ua_commissioning_authority import open_commissioned_authority
        authority=open_commissioned_authority(config,resource,authority,administrator_sid,
                                               commissioning_ref,protect=protected,now_ns=_now_ns)
    c=shared_guard.coordinator(runtime,required=True)
    roots=c.roots()
    require(not any(config_path.is_relative_to(p) for p in roots),"private host configuration required")
    authority=signed_project_authority(config,authority,administrator_sid,roots)
    python,registry=verify_local_worker_deployment(config,administrator_sid,roots)
    trials=[(case,trial) for case in project["cases"] for trial in case["trials"]]
    require(bool(trials) and isinstance(ops,dict) and set(ops)=={t["scope"]["operation_id"] for _,t in trials},
            "exact original operation host inventory required")
    # Reuse the original administrator-issued resource receipt and the same
    # physical exclusion observation as the existing baseline. Never import
    # baseline-only local history exceptions into the strict lane.
    from .current_resource_admission import observe_exclusive_scope, observe_local
    resource_ref=config["resource_receipt"]
    verify_local_resource_receipt(config,resource,authority,administrator_sid,roots,protect=protected)
    project_scope=resource["current_admission"].get("schema")=="current-resource-admission/2"
    grant_sha=project_sha256(project) if project_scope else None
    trial_map={t["scope"]["operation_id"]:(case,t) for case,t in trials}
    if project_scope:
        require(project["schema"]==APPEND_SCHEMA and resource["current_admission"].get("project_sha256")==grant_sha
                and resource["current_admission"].get("records")==[],
                "actual resource disposition must bind signed stable project, not legacy exceptions")
        require(project_authorized(authority,project),"original project authorization revoked")
        require_verified(authority,"ua_project_resource_scope",{
            "project_sha256":grant_sha,"project":project_grant(project),
            "reference":resource_ref,"receipt":resource})
    recovery_ref=config["recovery_trust"]
    recovery_trust=verify_local_recovery_trust(config,runtime,authority,administrator_sid,c)
    from .ua_node_delegation import read_project_artifact
    def resource_recheck(scope,actual_roots,idle):
        require(set(actual_roots)==set(roots)
                and read_project_artifact(config,administrator_sid,resource_ref,"RESOURCE",
                    roots=roots,protect=protected,now_ns=_now_ns)[1]==resource
                and read_ref(recovery_ref,administrator_sid,protect=protected)==recovery_trust,
                "original resource disposition changed")
        for item in resource["observations"]:
            require(sha_file(_private(item["path"],administrator_sid,roots))==item["sha256"],
                    "original resource evidence changed")
        require_verified(authority,"ua_original_resource_receipt",{"reference":resource_ref,"receipt":resource})
        if project_scope:
            pair=trial_map.get(scope["operation_id"])
            require(pair is not None and pair[1]["scope"]==scope
                    and _now_ns()<scope["expires_ns"] and project_authorized(authority,project),
                    "actual approved derived operation and live project required")
            require_verified(authority,"ua_project_resource_scope",{
                "project_sha256":grant_sha,"project":project_grant(project),
                "reference":resource_ref,"receipt":resource})
            require_verified(authority,"ua_case_trial",trial_approval(project,*pair))
        _scope,_boot,observation=observe_exclusive_scope(resource["current_admission"],
                resource_id=c.resource_id,host=resource["host"],roots=resource["roots"],
                operation_ids=ops,operation_id=scope["operation_id"],sid=administrator_sid,idle=idle,
                observer=observe_local,project_sha256=grant_sha)
        facts={"scope":scope,"observation":observation}
        actual_peer=_peer(scope,registry,administrator_sid)
        host=dict(sid=actual_peer["os_identity"],pid=actual_peer["process_id"],
                  birth_ns=actual_peer["process_created_ns"])
        retain_live_fact("ua_current_resource_observation",facts,ops[scope["operation_id"]],
                         host,host["sid"],protect=protected)
        require_verified(authority,"ua_current_resource_observation",facts)
        return observation
    # Current launch admission applies to claim-free operations only.
    # A prior operation's reviewer/peer expiry must not block readback.
    from .ua_case_cycle import selected_cases
    chosen=[(case,trial) for case in selected_cases(project,case_id) for trial in case['trials']]
    pending=_pending_trials(project,c,case_id=case_id)
    initial_peer=_peer((pending or chosen)[0][1]["scope"],registry,administrator_sid)
    state_sid=initial_peer["os_identity"]
    _validate(project,authority,c,_now_ns(),protected,state_sid,case_id=case_id)
    pending_ids={t["scope"]["operation_id"] for _,t in pending}
    if pending:
        # Reuse the dispatch's existing role admission before binding a new
        # candidate. A changed inventory cannot turn history-only composition
        # with no gateways into a new native launch.
        active_gateways=_role_gateways(gateways)
        require(len({g.enrollment["provider_instance"] for g in active_gateways.values()})==2,
                "distinct enrolled provider instances required for signer dispatch")
    _private(c.path,state_sid,roots)
    _private(c.path.parent,state_sid,roots,directory=True)
    phases={}
    for case,trial in trials:
        scope=trial["scope"]; oid=scope["operation_id"]; op=ops[oid]
        require(isinstance(op,dict) and set(op)==OP_FIELDS,"exact operation composition required")
        if oid not in pending_ids:
            # Original evidence and binding are checked by execute_case_cycle,
            # never reauthorize or reopen the old native write lane.
            continue
        require(_peer(scope,registry,administrator_sid)==initial_peer,"one enrolled original A04 peer required")
        _validate_preparation(case,trial,op)
        for k in ("review_policy","review_trust"):
            _private(op[k],administrator_sid,roots)
        for k in ("audit_root","clock_evidence_root"):
            _private(op[k],state_sid,roots,directory=True)
        policy=_read_protected(op["review_policy"],administrator_sid)
        review_scope=dict(scope,native_run_id=trial["native_run_id"],
                          capability_sha256=content_digest(trial["capability"]),native_peer=initial_peer)
        authorize_scope(policy,review_scope,_now_ns())
        require(policy["execution_mode"]=="UNATTENDED","AI_ONLY requires actual unattended review policy")
        require(set(op["review_audits"])==set(KINDS),"actual role audit roots required")
        for role in KINDS:
            _private(op["review_audits"][role],policy["service_sids"][role],roots,directory=True)
        review=read_ref(op["phase_review"],administrator_sid,protect=protected)
        require(review.get("decision")=="ORIGINAL_CONTRACT_PHASE_VERIFIED"
                and review.get("method")=="COMSOL_RUNALL_CALL"
                and review.get("production_mph_sha256")==scope["model_sha256"]
                and review.get("contract_sha256")==case["clock_contract_sha256"]
                and review.get("source_sha256")==config["source_sha256"]
                and review.get("worker_python_sha256")==config["worker_python_sha256"]
                and isinstance(review.get("fixture_digests"),list) and len(review["fixture_digests"])==2
                and all(isinstance(x,str) and len(x)==64 for x in review["fixture_digests"])
                and review.get("vendor_build") and review.get("production_solver_tag")
                and review.get("reviewer") and isinstance(review.get("phase_observations"),list)
                and review["phase_observations"],
                "actual independently approved original phase classification required")
        for item in review["phase_observations"]:
            require(sha_file(_private(item["path"],administrator_sid,roots))==item["sha256"],
                    "actual original phase evidence changed")
        require_verified(authority,"ua_native_phase_enrollment",{"case":case,"trial":trial,
                         "preparation":op["preparation"],"review":review,"reference":op["phase_review"]})
        phases[oid]=review
    # Composition config must remain byte-identical for new writes. Readback
    # and terminal cleanup are not dependent on a current submission grant.
    def verify(kind,payload):
        if kind=="native_clock_event":
            pair=trial_map.get(payload.get("event",{}).get("operation_id"))
            if pair is not None:
                case,trial=pair
                path=Path(ops[trial["scope"]["operation_id"]]["clock_evidence_root"])/(
                    "clock-"+content_digest(payload)+".json")
                # Original independently reconciled events may have no normal
                # A04 receipt. Preserve their existing independent verifier.
                # A present normal receipt must never be ignored on conflict.
                if os.path.lexists(path):
                    try:
                        verify_retained_clock_observation(path,payload,trial,case["clock_contract_sha256"],
                            state_sid,now_ns=_now_ns,protect=protected)
                    except (OSError,ValueError,KeyError,TypeError):
                        return False
        if kind in {"ua_project_cycle","ua_project_grant","ua_trial_inventory_append","ua_case_trial","native_a04_endpoint_isolation",
                    "native_a04_write_grant","ua_native_review_context","ua_native_role_signer_enrollment",
                    "ua_native_gateway_dispatch_bindings","ua_native_role_signer_binding"}:
            if protected(config_path,administrator_sid).read_bytes()!=raw:
                return False
        return authority.verify(kind,payload) is True
    base=ReviewAuthority(authority.plan_sha256,authority.index_sha256,verify)
    def factory(case,trial,clock):
        scope=trial["scope"]; oid=scope["operation_id"]; op=ops[oid]
        observe=lambda:_peer(scope,registry,administrator_sid)
        bindings=lambda s:op["review_bindings"]
        dispatch=GatewaySignerDispatch(authority=base,gateways=gateways,bindings_for_scope=bindings,
                    policy_path=op["review_policy"],administrator_sid=administrator_sid,
                    audit_roots=op["review_audits"],now_ns=_now_ns,protect=protected)
        review_host=ProtectedNativeReviewHost(base_authority=gateway_native_review_authority(base,gateways,dispatch.active_bindings),
                    administrator_sid=administrator_sid,policy_path=op["review_policy"],trust_path=op["review_trust"],
                    audit_roots=op["review_audits"],dispatch_reviews=dispatch,now_ns=_now_ns,protect=protected,
                    require_record_signature=config["project"]["schema"]==APPEND_SCHEMA)
        adapter=_OwnedWorkerAdapter(case=case,trial=trial,op=op,clock=clock,python=python,
                    source_sha=config["source_sha256"],authority=base,peer=observe,
                    state_sid=state_sid,phase_review=phases[oid])
        bridge=NativeExecutionBridge(runtime=runtime,clock=clock,authority=review_host.authority,
                    observe_peer=observe,observe_phase=adapter.observe_phase,owned_stop=adapter.owned_stop,
                    verify_terminal=adapter.verify_terminal,ua_review_bundle=review_host.load_bundle,
                    record_clock_event=adapter.clock_record,now_ns=_now_ns,
                    resource_recheck=resource_recheck,recovery_trust=recovery_ref)
        adapter.bridge=bridge
        return bridge,adapter
    return execute_case_cycle(project,runtime=runtime,authority=base,administrator_sid=administrator_sid,
                              state_sid=state_sid,bridge_factory=factory,now_ns=_now_ns,protect=protected,case_id=case_id)

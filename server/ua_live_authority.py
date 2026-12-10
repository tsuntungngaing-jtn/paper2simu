"""Consume real, challenge-bound independent live decisions on the resource host.

Reuse the existing local-only authenticated pipe transport and project trust.
This module cannot issue an approval or launch a signer. The independently
commissioned service must evaluate actual evidence, not echo a request. No
credentials, new ledger, automatic replay, or executable path from request JSON.
"""
import base64
import json
import math
import os
import queue
import secrets
import re
import socket
import threading
import time

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey, Ed25519PrivateKey
from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat
from .historical_evidence import canonical
from .a04_windows_peer import local_process_identity
from .native_first import digest
from .pc10_host_primitives import protected,read_ref
from .review_authority import ReviewAuthority,content_digest,require_permission as require

PROTOCOL="paper2simu-ua-live-authority/1"
ENROLLMENT_FIELDS={"pipe","server_identity","principal","allowed_kinds","timeout_seconds"}
MAX_DECISION_NS=30_000_000_000


STABLE_SERVICE_IDENTITY="STABLE_SERVICE_SID"


def _stable_enrollment(enrollment):
    return enrollment.get("identity_mode")==STABLE_SERVICE_IDENTITY


def _matches_live_instance(enrollment,actual):
    if not (isinstance(actual,dict) and set(actual)=={"sid","pid","birth_ns"}
            and type(actual["pid"]) is int and actual["pid"]>0
            and type(actual["birth_ns"]) is int and actual["birth_ns"]>0):
        return False
    return (actual["sid"]==enrollment["server_identity"]["sid"] if _stable_enrollment(enrollment)
            else actual==enrollment["server_identity"])


def validate_enrollment(enrollment,trust,administrator_sid):
    from .a04_pipe_host import _pipe
    from .a04_signed_build import SID
    require(isinstance(enrollment,dict) and (set(enrollment)==ENROLLMENT_FIELDS
            or (set(enrollment)==ENROLLMENT_FIELDS|{"identity_mode"} and _stable_enrollment(enrollment))),
            "exact independently approved live verifier enrollment required")
    _pipe(enrollment["pipe"])
    identity=enrollment["server_identity"]
    stable=_stable_enrollment(enrollment)
    require(isinstance(identity,dict) and set(identity)==({"sid"} if stable else {"sid","pid","birth_ns"})
            and isinstance(identity["sid"],str) and SID.fullmatch(identity["sid"])
            and identity["sid"]!=administrator_sid
            and (stable or _matches_live_instance(enrollment,identity)),
            "independent live verifier OS identity required")
    principal=enrollment["principal"]
    entry=trust["principals"].get(principal)
    require(isinstance(entry,dict) and set(entry)=={"role","public_key"}
            and entry["role"]=="independent_reviewer",
            "original independently enrolled verifier key required")
    kinds=enrollment["allowed_kinds"]
    require(isinstance(kinds,list) and kinds and len(kinds)<=256
            and all(isinstance(k,str) and k and len(k)<=128 for k in kinds)
            and len(set(kinds))==len(kinds)
            and type(enrollment["timeout_seconds"]) in (int,float)
            and math.isfinite(enrollment["timeout_seconds"])
            and .1<=enrollment["timeout_seconds"]<=30,
            "bounded exact live verifier scope required")
    return Ed25519PublicKey.from_public_bytes(base64.b64decode(entry["public_key"],validate=True))


class SignedLiveVerifier:
    """One independent decision per exact request, no cached permission.

    A lost/overdue pipe response fences this consumer. It must not repeatedly
    dispatch calls to an unconfirmed service or infer a native outcome.
    The OS pipe validates the actual server PID/birth/SID on each connection.
    A signature proves the independent decision; the enrolled service remains
    responsible for evaluating the actual underlying observation.
    """
    def __init__(self,*,enrollment,trust,administrator_sid,project_sha256,plan_sha256,
                 index_sha256,resource_id,source_sha256,recheck,exchange=None,now_ns=time.time_ns):
        self.key=validate_enrollment(enrollment,trust,administrator_sid)
        require(all(digest(x) for x in (project_sha256,plan_sha256,index_sha256,source_sha256))
                and isinstance(resource_id,str) and resource_id
                and trust["host_id"]==socket.gethostname().casefold()
                and trust["resource_id"]==resource_id and callable(recheck),
                "original local project/plan/index scope required")
        self.enrollment=json.loads(canonical(enrollment))
        self.scope=dict(project_sha256=project_sha256,plan_sha256=plan_sha256,
            index_sha256=index_sha256,resource_id=resource_id,
            host_id=trust["host_id"],source_sha256=source_sha256)
        self.recheck=recheck
        self.now_ns=now_ns
        self.lock=threading.Lock()
        self.fenced=False
        if exchange is None:
            from .a04_pipe_host import call_pipe,call_stable_live_pipe
            exchange=call_stable_live_pipe if _stable_enrollment(enrollment) else call_pipe
        self.exchange=exchange
        self.authority=ReviewAuthority(plan_sha256,index_sha256,self.verify)

    def verify(self,kind,payload):
        with self.lock:
            if self.fenced or kind not in self.enrollment["allowed_kinds"]:
                return False
            try:
                if self.recheck() is not True:
                    return False
                start=self.now_ns()
                request=dict(protocol=PROTOCOL,scope=self.scope,kind=kind,
                    payload=json.loads(canonical(payload)),nonce=secrets.token_hex(32),requested_ns=start)
                # The existing pipe transport has a bounded frame but a blocking
                # read. Bound the verifier's wait, never automatically replay.
                if len(canonical(request))>1024*1024:
                    return False
                outcome=queue.Queue(maxsize=1)
                def call():
                    try:
                        result=self.exchange(self.enrollment["pipe"],
                            self.enrollment["server_identity"],request)
                        outcome.put((True,result))
                    except Exception:
                        outcome.put((False,None))
                threading.Thread(target=call,daemon=True).start()
                try:
                    ok,response=outcome.get(timeout=self.enrollment["timeout_seconds"])
                except queue.Empty:
                    self.fenced=True
                    return False
                if not ok:
                    self.fenced=True
                    return False
                if (not isinstance(response,dict) or set(response)!={"statement","signature"}
                        or not isinstance(response["statement"],dict)):
                    return False
                statement=response["statement"]
                expected=dict(protocol=PROTOCOL,request_sha256=content_digest(request),
                    principal=self.enrollment["principal"],decision=statement.get("decision"),
                    issued_ns=statement.get("issued_ns"),expires_ns=statement.get("expires_ns"))
                issued,expires=expected["issued_ns"],expected["expires_ns"]
                now=self.now_ns()
                if (statement!=expected or expected["decision"] not in {"ALLOW","DENY","HOLD"}
                        or type(issued) is not int or type(expires) is not int
                        or not start<=issued<=now<expires<=issued+MAX_DECISION_NS):
                    return False
                self.key.verify(base64.b64decode(response["signature"],validate=True),canonical(statement))
                return expected["decision"]=="ALLOW" and self.recheck() is True
            except (OSError,ValueError,TypeError,KeyError,InvalidSignature):
                return False


def open_live_authority(config,resource,administrator_sid,commissioning_ref,*,index_sha256,
                        protect=protected,now_ns=time.time_ns):
    """Construct the production verifier from the original dual-signed
    commissioning statement; no callback or key from an operation request.
    """
    from .ua_commissioning_authority import read_commissioning
    packet,trust,refs,retained,read=read_commissioning(
        config,resource,administrator_sid,commissioning_ref,protect=protect,now_ns=now_ns)
    enrollment=packet["statement"].get("live_authority")
    require(enrollment is not None,"original commissioning lacks live verifier enrollment")
    validate_enrollment(enrollment,trust,administrator_sid)
    caller=local_process_identity(os.getpid())
    require(caller["sid"]!=enrollment["server_identity"]["sid"],
            "live verifier must not share the actual writer identity")
    require(digest(index_sha256),"actual current evidence index digest required")
    original=packet
    def recheck():
        # Same existing commissioning evidence as the issuer: no new approval.
        # A signed ALLOW cannot outlive or replace the original authorization.
        return (now_ns()<original["statement"]["expires_ns"]
                and read(commissioning_ref)==original
                and all(read(refs[k])==v for k,v in retained.items()))
    return SignedLiveVerifier(enrollment=enrollment,trust=trust,administrator_sid=administrator_sid,
        project_sha256=packet["statement"]["project_sha256"],plan_sha256=packet["statement"]["plan_sha256"],
        index_sha256=index_sha256,resource_id=packet["statement"]["resource_id"],
        source_sha256=packet["statement"]["source_sha256"],recheck=recheck,now_ns=now_ns).authority


class SignedLiveDecisionProducer:
    """Server-side half of the existing exact challenge protocol.

    Only an independently enrolled, host-owned evaluator may supply a
    decision. Request JSON cannot select an evaluator, a signing key, a
    command or an evidence root. The producer is not an AI reviewer and
    never derives ALLOW from a caller's claim or from its own transport.
    """
    def __init__(self, *, enrollment, trust, administrator_sid, project_sha256,
                 plan_sha256, index_sha256, resource_id, source_sha256,
                 private_key, evaluator, recheck, now_ns=time.time_ns):
        key=validate_enrollment(enrollment,trust,administrator_sid)
        require(isinstance(private_key,Ed25519PrivateKey)
                and key.public_bytes(Encoding.Raw,PublicFormat.Raw)==
                    private_key.public_key().public_bytes(Encoding.Raw,PublicFormat.Raw),
                "actual independent live verifier signing key required")
        require(isinstance(evaluator,ReviewAuthority)
                and evaluator.plan_sha256==plan_sha256
                and evaluator.index_sha256==index_sha256
                and callable(evaluator.verify) and callable(recheck)
                and all(digest(v) for v in (project_sha256,plan_sha256,index_sha256,source_sha256))
                and trust["host_id"]==socket.gethostname().casefold()
                and trust["resource_id"]==resource_id,
                "actual independent evaluator and exact local scope required")
        self.enrollment=json.loads(canonical(enrollment))
        self.scope=dict(project_sha256=project_sha256,plan_sha256=plan_sha256,
            index_sha256=index_sha256,resource_id=resource_id,
            host_id=trust["host_id"],source_sha256=source_sha256)
        self._key=private_key
        self._evaluator=evaluator
        self._recheck=recheck
        self._now=now_ns

    def respond(self,request,*,observe_peer):
        """Return an exact signed decision; invalid input never receives ALLOW.

        Observe the real registered local caller before and after evaluation.
        Persisted independent decisions/evidence remain the evaluator's
        responsibility, not a new authority store in the protocol adapter.
        """
        require(callable(observe_peer),"actual peer observation required")
        peer=observe_peer()
        require(isinstance(peer,dict) and peer.get("role")=="A04"
                and isinstance(peer.get("sid"),str) and peer["sid"]
                and peer["sid"]!=self.enrollment["server_identity"]["sid"],
                "actual independently separated writer required")
        require(isinstance(request,dict) and set(request)=={
                    "protocol","scope","kind","payload","nonce","requested_ns"}
                and request["protocol"]==PROTOCOL and request["scope"]==self.scope
                and isinstance(request["kind"],str)
                and request["kind"] in self.enrollment["allowed_kinds"]
                and isinstance(request["nonce"],str)
                and re.fullmatch("[0-9a-f]{64}",request["nonce"])
                and type(request["requested_ns"]) is int
                and len(canonical(request))<=1024*1024,
                "exact enrolled live decision challenge required")
        start=request["requested_ns"]
        deadline=start+int(self.enrollment["timeout_seconds"]*1_000_000_000)
        require(start<=self._now()<deadline and self._recheck() is True,
                "live challenge stale or original enrollment unavailable")
        # Copy the exact payload before handing it to the independent
        # evaluator. A mutating evaluator cannot change the signed request.
        frozen=json.loads(canonical(request))
        try:
            verdict=self._evaluator.verify(frozen["kind"],json.loads(canonical(frozen["payload"])))
        except Exception:
            verdict=None
        decision="ALLOW" if verdict is True else "DENY" if verdict is False else "HOLD"
        require(observe_peer()==peer and self._recheck() is True,
                "original peer or independent enrollment changed during review")
        issued=self._now()
        require(start<=issued<deadline,"live independent decision timed out")
        statement=dict(protocol=PROTOCOL,request_sha256=content_digest(frozen),
            principal=self.enrollment["principal"],decision=decision,
            issued_ns=issued,expires_ns=min(deadline,issued+MAX_DECISION_NS))
        return dict(statement=statement,
                    signature=base64.b64encode(self._key.sign(canonical(statement))).decode())


def open_live_decision_producer(config,resource,administrator_sid,commissioning_ref,*,
                                evaluator,private_key,protect=protected,now_ns=time.time_ns):
    """Bind the producer to the existing dual-signed commissioning, not a new grant.

    Trusted independent service code supplies its own evaluator and key.
    No default evaluator, private key generation, JSON callbacks or automatic
    site commissioning. This API is the protocol seam for the actual service.
    """
    from .ua_commissioning_authority import read_commissioning
    packet,trust,_refs,_retained,read=read_commissioning(
        config,resource,administrator_sid,commissioning_ref,protect=protect,now_ns=now_ns)
    statement=packet["statement"]
    enrollment=statement.get("live_authority")
    require(enrollment is not None,"original commissioning lacks live verifier enrollment")
    instance=local_process_identity(os.getpid())
    require(_matches_live_instance(enrollment,instance),
            "actual commissioned independent verifier process required")
    require(isinstance(evaluator,ReviewAuthority),"actual independent evidence evaluator required")
    def recheck():
        return (local_process_identity(os.getpid())==instance
                and read(commissioning_ref)==packet
                and all(read(_refs[k])==v for k,v in _retained.items())
                and now_ns()<statement["expires_ns"])
    return SignedLiveDecisionProducer(enrollment=enrollment,trust=trust,
        administrator_sid=administrator_sid,project_sha256=statement["project_sha256"],
        plan_sha256=statement["plan_sha256"],index_sha256=evaluator.index_sha256,
        resource_id=statement["resource_id"],source_sha256=statement["source_sha256"],
        private_key=private_key,evaluator=evaluator,recheck=recheck,now_ns=now_ns)


def bind_protected_host_configuration(evaluator,config_path,config_sha256,administrator_sid,*,protect=protected):
    """Resolve one deterministic fact from the independent service's startup pin.

    This is not scientific or resource authorization. Other kinds retain the
    original evaluator, including live grant/veto and independent review.
    No caller-selected path, fallback for a mismatched configuration or store.
    """
    require(isinstance(evaluator,ReviewAuthority) and callable(evaluator.verify)
            and digest(config_sha256),"actual independent evaluator and configuration pin required")
    path=protect(config_path,administrator_sid)
    protect(path.parent,administrator_sid)
    ref=dict(path=str(path),sha256=config_sha256)
    def verify(kind,payload):
        if kind!="ua_production_host_configuration":
            return evaluator.verify(kind,payload)
        try:
            protect(path.parent,administrator_sid)
            actual=read_ref(ref,administrator_sid,protect=protect)
            return isinstance(actual,dict) and content_digest(payload)==content_digest(actual)
        except (OSError,ValueError,TypeError,KeyError):
            return False
    return ReviewAuthority(evaluator.plan_sha256,evaluator.index_sha256,verify)


def bind_protected_clock_observations(evaluator,config_path,config_sha256,administrator_sid,
                                      *,protect=protected,now_ns=time.time_ns):
    """Check ordinary clock facts on the independent service, not by an AI.

    The installed configuration and original protected A04 review policy
    select the observation and writer; request JSON selects neither path
    nor identity. The independent signed transport still authenticates the
    caller, commissioning, scope and result. Terminal/reconciliation and
    scientific decisions remain with the independent evidence evaluator.
    """
    from pathlib import Path
    from .ua_production_host import validate_host_configuration,verify_retained_clock_observation
    from .pc10_host_primitives import canonical as canonical_path
    require(isinstance(evaluator,ReviewAuthority) and callable(evaluator.verify)
            and digest(config_sha256),"actual independent evaluator and configuration pin required")
    path=protect(config_path,administrator_sid)
    protect(path.parent,administrator_sid)
    ref=dict(path=str(path),sha256=config_sha256)

    def verify(kind,payload):
        if kind!="native_clock_event":
            return evaluator.verify(kind,payload)
        try:
            if not isinstance(payload,dict) or set(payload)!={"contract_sha256","phase","event"}:
                return False
            if payload["phase"] not in {"reserve","start","end"}:
                return evaluator.verify(kind,payload)
            protect(path.parent,administrator_sid)
            config=read_ref(ref,administrator_sid,protect=protect)
            validate_host_configuration(config)
            project=config["project"]
            event=payload["event"]
            require(isinstance(event,dict),"exact clock event required")
            oid=event["operation_id"]
            matches=[(case,trial) for case in project["cases"] for trial in case["trials"]
                     if trial["scope"]["operation_id"]==oid]
            require(len(matches)==1,"original clock operation required")
            case,trial=matches[0]
            scope=trial["scope"]
            require(payload["contract_sha256"]==case["clock_contract_sha256"]
                    and event["native_run_id"]==trial["native_run_id"]
                    and scope["case_id"]==case["case_id"]
                    and project["plan_sha256"]==evaluator.plan_sha256,
                    "original clock case/contract binding required")
            op=config["operations"][oid]
            policy_path=protect(op["review_policy"],administrator_sid)
            protect(policy_path.parent,administrator_sid)
            policy_bytes=policy_path.read_bytes()
            policy=json.loads(policy_bytes)
            peer=policy["a04_peer"]
            require(peer["role"]=="A04" and peer["worker_id"]==scope["actor_id"]
                    and peer["session_id"]==scope["session_id"]
                    and peer["endpoint_id"]==scope["endpoint_id"]
                    and policy["resource_id"]==scope["resource_id"]
                    and policy["case_id"]==scope["case_id"]
                    and policy["plan_sha256"]==scope["plan_sha256"],
                    "original protected clock writer scope required")
            sid=peer["sid"]
            require(sid!=administrator_sid,"separate original clock writer required")
            root=protect(op["clock_evidence_root"],sid)
            require(root.is_dir() and not root.is_relative_to(canonical_path(scope["output_root"])),
                    "private original clock evidence directory required")
            receipt=root/("clock-"+content_digest(payload)+".json")
            try:
                receipt.lstat()
            except FileNotFoundError:
                # No ordinary receipt: only the original independent
                # reconciliation evaluator can authenticate other evidence.
                return evaluator.verify(kind,payload)
            raw=verify_retained_clock_observation(receipt,payload,trial,case["clock_contract_sha256"],
                                                  sid,now_ns=now_ns,protect=protect)
            require(raw["host"]=={k:peer[k] for k in ("sid","pid","birth_ns")},
                    "original clock writer instance differs")
            # Do not accept a receipt across a changed protected policy/config.
            return (protect(policy_path,administrator_sid).read_bytes()==policy_bytes
                    and read_ref(ref,administrator_sid,protect=protect)==config)
        except (OSError,ValueError,TypeError,KeyError,AttributeError):
            return False
    return ReviewAuthority(evaluator.plan_sha256,evaluator.index_sha256,verify)


def bind_protected_first_clock_contract(evaluator,config_path,config_sha256,administrator_sid,
                                         coordination_db,*,protect=protected):
    """Verify an explicitly authorized FIRST contract using original ledger identity.

    The coordination path is a trusted service startup argument, not supplied
    by the requesting Agent. It must be the installed host's original ledger.
    No initialization, history inference, DB mutation or scientific decision.
    Old/non-FIRST clock contracts remain with the existing evaluator.
    """
    from pathlib import Path
    from types import SimpleNamespace
    from .ua_case_cycle import APPEND_SCHEMA,_first_clock_contract
    from .ua_production_host import validate_host_configuration
    from .pc10_host_primitives import canonical as canonical_path
    require(isinstance(evaluator,ReviewAuthority) and callable(evaluator.verify)
            and digest(config_sha256),"actual independent evaluator and configuration pin required")
    path=protect(config_path,administrator_sid)
    protect(path.parent,administrator_sid)
    ref=dict(path=str(path),sha256=config_sha256)
    ledger=canonical_path(coordination_db)
    st=ledger.stat()
    identity=(st.st_dev,st.st_ino)

    def verify(kind,payload):
        if kind!="native_clock_initialize":
            return evaluator.verify(kind,payload)
        try:
            protect(path.parent,administrator_sid)
            config=read_ref(ref,administrator_sid,protect=protect)
            validate_host_configuration(config)
            project=config["project"]
            require(isinstance(payload,dict) and project["plan_sha256"]==evaluator.plan_sha256,
                    "original clock project scope required")
            cases=[case for case in project["cases"] if case["case_id"]==payload.get("case_id")]
            require(len(cases)==1,"exact original clock case required")
            case=cases[0]
            if project["schema"]!=APPEND_SCHEMA or case.get("clock_origin")!="FIRST":
                return evaluator.verify(kind,payload)
            # Original approved writer policy determines the private ledger
            # ACL, never the request. The original signed project fixes case
            # and contract digest; existing initializer owns prior-history checks.
            sids=set()
            policies=[]
            for trial in case["trials"]:
                scope=trial["scope"]
                op=config["operations"][scope["operation_id"]]
                p=protect(op["review_policy"],administrator_sid)
                protect(p.parent,administrator_sid)
                raw=p.read_bytes();policy=json.loads(raw);peer=policy["a04_peer"]
                require(peer["role"]=="A04" and peer["worker_id"]==scope["actor_id"]
                        and peer["session_id"]==scope["session_id"]
                        and peer["endpoint_id"]==scope["endpoint_id"]
                        and policy["resource_id"]==project["resource_id"]
                        and policy["case_id"]==case["case_id"]
                        and policy["plan_sha256"]==project["plan_sha256"],
                        "original protected FIRST writer required")
                sids.add(peer["sid"]);policies.append((p,raw))
                require(not ledger.is_relative_to(canonical_path(scope["output_root"])),
                        "private original Coordinator required")
            require(len(sids)==1 and administrator_sid not in sids,
                    "exact separate original FIRST writer required")
            sid=next(iter(sids))
            current=protect(ledger,sid)
            protect(current.parent,sid)
            st=current.stat()
            require(current==ledger and current.is_file() and (st.st_dev,st.st_ino)==identity,
                    "original Coordinator identity changed")
            expected=_first_clock_contract(case,SimpleNamespace(path=current,resource_id=project["resource_id"]))
            return (content_digest(payload)==content_digest(expected)
                    and all(protect(p,administrator_sid).read_bytes()==raw for p,raw in policies)
                    and read_ref(ref,administrator_sid,protect=protect)==config)
        except (OSError,ValueError,TypeError,KeyError,AttributeError):
            return False
    return ReviewAuthority(evaluator.plan_sha256,evaluator.index_sha256,verify)


def bind_protected_worker_resource_facts(evaluator,config_path,config_sha256,administrator_sid,
                                          *,protect=protected,now_ns=time.time_ns,
                                          observe_process=local_process_identity):
    """Consume deterministic A04 facts without asking the scientific evaluator.

    Resource inventory is observed once by the existing trusted A04 program;
    this verifies its protected normalized receipt and original resource
    binding, not a second independent full OS inventory. Worker identity is
    independently observed again. No grant or scientific judgement is issued.
    """
    from pathlib import Path
    import hashlib
    from .ua_production_host import validate_host_configuration,read_local_resource_receipt
    from .ua_case_cycle import APPEND_SCHEMA,project_sha256
    require(isinstance(evaluator,ReviewAuthority) and callable(evaluator.verify)
            and digest(config_sha256),"actual independent evaluator and configuration pin required")
    path=protect(config_path,administrator_sid)
    protect(path.parent,administrator_sid)
    ref=dict(path=str(path),sha256=config_sha256)
    kinds={"ua_native_prepared_worker","ua_current_resource_observation"}

    def verify(kind,payload):
        if kind not in kinds:
            return evaluator.verify(kind,payload)
        try:
            protect(path.parent,administrator_sid)
            config=read_ref(ref,administrator_sid,protect=protect)
            validate_host_configuration(config)
            project=config["project"];scope=payload["scope"];oid=scope["operation_id"]
            matches=[(case,trial) for case in project["cases"] for trial in case["trials"]
                     if trial["scope"]==scope]
            require(len(matches)==1 and scope["plan_sha256"]==evaluator.plan_sha256
                    and project["plan_sha256"]==evaluator.plan_sha256,
                    "original deterministic fact scope required")
            case,trial=matches[0]
            op=config["operations"][oid]
            pp=protect(op["review_policy"],administrator_sid)
            protect(pp.parent,administrator_sid)
            raw=pp.read_bytes();policy=json.loads(raw);peer=policy["a04_peer"]
            require(peer["role"]=="A04" and peer["worker_id"]==scope["actor_id"]
                    and peer["session_id"]==scope["session_id"] and peer["endpoint_id"]==scope["endpoint_id"]
                    and policy["case_id"]==scope["case_id"] and policy["plan_sha256"]==scope["plan_sha256"]
                    and policy["resource_id"]==scope["resource_id"] and policy.get("human_hold") is False
                    and now_ns()<scope["expires_ns"],
                    "original current fact writer scope required")
            sid=peer["sid"]
            require(sid!=administrator_sid,"separate original fact writer required")
            host={k:peer[k] for k in ("sid","pid","birth_ns")}
            root=protect(op["clock_evidence_root"],sid)
            require(root.is_dir() and not root.is_relative_to(Path(scope["output_root"])),
                    "original private fact root required")
            receipt=protect(root/("fact-"+content_digest(dict(kind=kind,payload=payload))+".json"),sid)
            receipt_raw=receipt.read_bytes()
            record=json.loads(receipt_raw)
            now=now_ns()
            require(isinstance(record,dict) and set(record)=={
                        "kind","payload","host","details","policy_sha256","recorded_ns"}
                    and record["kind"]==kind and record["payload"]==payload
                    and record["host"]==host
                    and record["policy_sha256"]==hashlib.sha256(raw).hexdigest()
                    and type(record["recorded_ns"]) is int
                    and 0<host["birth_ns"]<=record["recorded_ns"]<=now
                    and now-record["recorded_ns"]<=MAX_DECISION_NS,
                    "original fresh deterministic fact receipt differs")
            if kind=="ua_native_prepared_worker":
                require(set(payload)=={"scope","preparation","prepared","phase_review","worker_identity"}
                        and payload["preparation"]==op["preparation"],
                        "original prepared worker binding required")
                phase=read_ref(op["phase_review"],administrator_sid,protect=protect)
                require(payload["phase_review"]==phase
                        and phase["decision"]=="ORIGINAL_CONTRACT_PHASE_VERIFIED"
                        and phase["production_mph_sha256"]==scope["model_sha256"]
                        and phase["contract_sha256"]==case["clock_contract_sha256"]
                        and phase["source_sha256"]==config["source_sha256"]
                        and phase["worker_python_sha256"]==config["worker_python_sha256"],
                        "original independently approved phase required")
                prepared=payload["prepared"];worker=payload["worker_identity"]
                hello=record["details"]["hello"]
                require(set(record["details"])=={"hello"} and hello["source_sha256"]==config["source_sha256"]
                        and Path(hello["python"])==Path(config["worker_python"])
                        and prepared["held"] is True
                        and prepared["parameter_readback"]==op["preparation"]["parameter_updates"]
                        and prepared["vendor_build"]==phase["vendor_build"]
                        and prepared["solver_tag"]==phase["production_solver_tag"]
                        and prepared["comsol_version"]==op["preparation"]["version"]
                        and set(worker)=={"sid","pid","birth_ns"} and worker["sid"]==sid
                        and type(worker["pid"]) is int and worker["pid"]>0 and worker["pid"]!=host["pid"]
                        and type(worker["birth_ns"]) is int and 0<worker["birth_ns"]<=now
                        and observe_process(worker["pid"])==worker,
                        "actual held Worker identity/readback differs")
            else:
                require(set(payload)=={"scope","observation"} and record["details"] is None,
                        "exact original normalized resource observation required")
                resource=read_local_resource_receipt(config,administrator_sid,scope["resource_id"],protect=protect)
                admission=resource["current_admission"];obs=payload["observation"]
                require(set(obs)=={"epoch_id","operation_id","observed_ns","boot","excluded_entries","idle_observed"}
                        and admission["resource_id"]==scope["resource_id"]
                        and obs["epoch_id"]==admission["epoch_id"] and obs["operation_id"]==oid
                        and obs["excluded_entries"]==sorted(e["entry_id"] for e in admission["excluded_entries"])
                        and type(obs["idle_observed"]) is bool and type(obs["observed_ns"]) is int
                        and 0<obs["observed_ns"]<=record["recorded_ns"]
                        and now-obs["observed_ns"]<=MAX_DECISION_NS
                        and isinstance(obs["boot"],str) and bool(obs["boot"]),
                        "original resource fact scope or freshness differs")
                if admission["schema"]=="current-resource-admission/2":
                    require(project["schema"]==APPEND_SCHEMA
                            and admission["project_sha256"]==project_sha256(project)
                            and admission["records"]==[],"original project resource scope differs")
                else:
                    require(admission["schema"]=="current-resource-admission/1"
                            and oid in admission["operation_ids"],"original operation resource scope differs")
            return (protect(pp,administrator_sid).read_bytes()==raw
                    and read_ref(ref,administrator_sid,protect=protect)==config
                    and protect(receipt,sid).read_bytes()==receipt_raw)
        except (OSError,ValueError,TypeError,KeyError,AttributeError):
            return False
    return ReviewAuthority(evaluator.plan_sha256,evaluator.index_sha256,verify)


def bind_protected_trial_inventory(evaluator,config_path,config_sha256,administrator_sid,*,
                                   protect=protected,now_ns=time.time_ns,coordination_db=None):
    """Independently read the original controller snapshot and exact append.
    Reuse the original inventory invariant; never initialize, mutate or
    replace controller state. Each trial needs its actual scientific review.
    """
    from pathlib import Path
    from .ua_case_cycle import (APPEND_SCHEMA,_inventory,_verify_inventory,project_sha256,
                                _assert_no_prior_case_execution)
    from .coordination import Coordinator
    from .ua_production_host import validate_host_configuration
    from .pc10_host_primitives import canonical as canonical_path
    path=protect(config_path,administrator_sid);protect(path.parent,administrator_sid)
    require(isinstance(evaluator,ReviewAuthority) and digest(config_sha256),
            "original protected inventory evaluator required")
    ref=dict(path=str(path),sha256=config_sha256)
    ledger=canonical_path(coordination_db) if coordination_db is not None else None
    identity=None
    if ledger is not None:
        st=ledger.stat()
        require(ledger.is_file(),"original Coordinator file required")
        identity=(st.st_dev,st.st_ino)

    def verify(kind,payload):
        if kind!="ua_trial_inventory_append":
            return evaluator.verify(kind,payload)
        try:
            config=read_ref(ref,administrator_sid,protect=protect)
            validate_host_configuration(config)
            project=config["project"]
            require(project["schema"]==APPEND_SCHEMA and project["plan_sha256"]==evaluator.plan_sha256
                    and now_ns()<project["expires_ns"]
                    and isinstance(payload,dict) and set(payload)=={
                        "project_sha256","case_id","previous","current","trials"},
                    "original current inventory scope required")
            cases=[c for c in project["cases"] if c["case_id"]==payload["case_id"]]
            require(len(cases)==1,"exact original inventory case required")
            case=cases[0];cid=case["case_id"]
            require(isinstance(cid,str) and cid and Path(cid).name==cid and cid not in {".",".."}
                    and not any(ch in cid for ch in '/\\:*?"<>|'),
                    "exact original controller snapshot identity required")
            registry=protect(config["a04_registry"],administrator_sid)
            protect(registry.parent,administrator_sid)
            registry_raw=registry.read_bytes();rows=json.loads(registry_raw)
            sids=set()
            for trial in case["trials"]:
                s=trial["scope"]
                matches=[r for r in rows if r.get("role")=="A04" and
                    r.get("worker_id")==s["actor_id"] and r.get("session_id")==s["session_id"]
                    and r.get("endpoint_id")==s["endpoint_id"] and type(r.get("expires_ns")) is int
                    and now_ns()<r["expires_ns"]]
                require(len(matches)==1 and isinstance(matches[0]["sid"],str),
                        "original current inventory writer required")
                sids.add(matches[0]["sid"])
            require(len(sids)==1 and administrator_sid not in sids,
                    "one original private inventory writer required")
            sid=next(iter(sids))
            root=protect(project["controller_root"],sid)
            require(root.is_dir() and not any(root.is_relative_to(canonical_path(t["scope"]["output_root"]))
                for c in project["cases"] for t in c["trials"]),
                "private original controller state required")
            snap=root/(cid+".json")
            def assert_first_without_snapshot():
                require(case.get("clock_origin")=="FIRST" and ledger is not None,
                        "explicit FIRST and original Coordinator required for absent snapshot")
                require(not os.path.lexists(snap),"original case snapshot appeared")
                clock=canonical_path(case["clock_path"],False)
                protect(clock.parent,sid)
                require(not os.path.lexists(clock),"original clock exists without snapshot")
                current_ledger=protect(ledger,sid)
                protect(current_ledger.parent,sid)
                st=current_ledger.stat()
                require(current_ledger==ledger and current_ledger.is_file()
                        and (st.st_dev,st.st_ino)==identity
                        and not any(ledger.is_relative_to(canonical_path(t["scope"]["output_root"]))
                            for c in project["cases"] for t in c["trials"]),
                        "original private Coordinator identity changed")
                _assert_no_prior_case_execution(case,Coordinator(
                    ledger,project["resource_id"],read_only=True))
            if os.path.lexists(snap):
                raw=protect(snap,sid).read_bytes();state=json.loads(raw)
                require(state["case_id"]==cid and state.get("initial_spec",state.get("spec"))==case["spec"],
                        "original case contract differs")
            else:
                assert_first_without_snapshot()
                raw=None;state={}
            old=state.get("ua_trial_inventory");current=_inventory(project,case)
            expected=dict(project_sha256=project_sha256(project),case_id=cid,
                          previous=old,current=current,trials=case["trials"])
            require(payload==expected and old!=current,"exact original append transition required")
            live=dict(project_sha256=project_sha256(project),
                      receipt=config["project_grant_receipt"],trust=config["project_grant_trust"])
            require(evaluator.verify("ua_project_grant_live",live) is True,
                    "original independent live project grant required")
            def verify_transition(k,p):
                if k=="ua_trial_inventory_append":
                    return p==expected
                return evaluator.verify(k,p)
            scoped=ReviewAuthority(evaluator.plan_sha256,evaluator.index_sha256,verify_transition)
            require(_verify_inventory(scoped,project,case,state)==current,
                    "original append and scientific review rejected")
            if raw is None:
                assert_first_without_snapshot()
            elif protect(snap,sid).read_bytes()!=raw:
                return False
            return (protect(registry,administrator_sid).read_bytes()==registry_raw
                    and read_ref(ref,administrator_sid,protect=protect)==config)
        except (OSError,ValueError,TypeError,KeyError,AttributeError,RuntimeError):
            return False
    return ReviewAuthority(evaluator.plan_sha256,evaluator.index_sha256,verify)


def bind_protected_native_review_context(evaluator,config_path,config_sha256,administrator_sid,*,
                                         protect=protected,now_ns=time.time_ns,
                                         observe_process=local_process_identity):
    """Check the actual operation policy, peer and reviewer enrollment.
    This deterministic context is not approval of a review or native write.
    Unhandled scientific/provenance decisions remain with the real evaluator.
    """
    from pathlib import Path
    from .autonomous_a04_review import authorize_scope,KINDS,NATIVE_SCHEMA
    from .ua_production_host import validate_host_configuration
    from .pc10_host_primitives import canonical as canonical_path
    path=protect(config_path,administrator_sid)
    protect(path.parent,administrator_sid)
    require(isinstance(evaluator,ReviewAuthority) and digest(config_sha256),
            "original independent evaluator and configuration pin required")
    ref=dict(path=str(path),sha256=config_sha256)
    def verify(kind,payload):
        if kind!="ua_native_review_context":
            return evaluator.verify(kind,payload)
        try:
            require(isinstance(payload,dict) and set(payload)=={"scope","policy","trust"},
                    "exact original review context required")
            config=read_ref(ref,administrator_sid,protect=protect)
            validate_host_configuration(config)
            scope=payload["scope"];oid=scope["operation_id"]
            project=config["project"]
            matches=[(case,trial) for case in project["cases"] for trial in case["trials"]
                     if trial["scope"]["operation_id"]==oid]
            require(len(matches)==1 and project["plan_sha256"]==evaluator.plan_sha256
                    and now_ns()<project["expires_ns"],"original current review operation required")
            case,trial=matches[0];op=config["operations"][oid]
            output=canonical_path(trial["scope"]["output_root"])
            def read(path):
                p=protect(path,administrator_sid);protect(p.parent,administrator_sid)
                require(not p.is_relative_to(output),"private review authority required")
                raw=p.read_bytes()
                return p,raw,json.loads(raw)
            pp,praw,policy=read(op["review_policy"])
            tp,traw,trust=read(op["review_trust"])
            rp,rraw,rows=read(config["a04_registry"])
            require(policy==payload["policy"] and trust==payload["trust"]
                    and policy.get("schema")==NATIVE_SCHEMA
                    and policy["execution_mode"]=="UNATTENDED",
                    "original strict current review policy/trust differs")
            peer=policy["a04_peer"]
            identity={k:peer[k] for k in ("sid","pid","birth_ns")}
            actual_peer=dict(role="A04",actor_id=peer["worker_id"],session_id=peer["session_id"],
                endpoint_id=peer["endpoint_id"],os_identity=peer["sid"],
                process_id=peer["pid"],process_created_ns=peer["birth_ns"])
            expected=dict(trial["scope"],native_run_id=trial["native_run_id"],
                capability_sha256=content_digest(trial["capability"]),native_peer=actual_peer)
            require(scope==expected and peer["sid"]!=administrator_sid
                    and isinstance(rows,list) and len([row for row in rows if
                        all(row.get(k)==v for k,v in peer.items())
                        and type(row.get("expires_ns")) is int and now_ns()<row["expires_ns"]])==1
                    and observe_process(peer["pid"])==identity,
                    "original actual A04 peer/scope differs")
            authorize_scope(policy,scope,now_ns())
            require(isinstance(trust,dict) and set(trust)=={"resource_id","endpoint_id","reviewers"}
                    and trust["resource_id"]==scope["resource_id"]
                    and trust["endpoint_id"]==scope["endpoint_id"]
                    and set(trust["reviewers"])==set(policy["principals"].values()),
                    "original exact reviewer trust required")
            keys=set()
            for role,k in KINDS.items():
                entry=trust["reviewers"][policy["principals"][role]]
                require(set(entry)=={"kind","public_key"} and entry["kind"]==k,
                        "independent reviewer duty differs")
                public=base64.b64decode(entry["public_key"],validate=True)
                Ed25519PublicKey.from_public_bytes(public)
                keys.add(public)
            require(len(keys)==2 and administrator_sid not in
                    set(policy["reviewer_sids"].values())|set(policy["service_sids"].values()),
                    "distinct original independent reviewer keys/identities required")
            # A current retained non-ALLOW on this exact operation fences it.
            # An unrelated operation's audit does not block this operation.
            require(set(op["review_audits"])==set(KINDS),"original role audit roots required")
            for role in KINDS:
                root=protect(op["review_audits"][role],policy["service_sids"][role])
                require(root.is_dir() and not root.is_relative_to(output),
                        "original private role audit root required")
                for item in root.glob("*.json"):
                    audit=json.loads(protect(item,policy["service_sids"][role]).read_bytes())
                    if audit.get("request",{}).get("scope")==scope:
                        require(audit.get("response",{}).get("decision")=="ALLOW",
                                "retained independent operation veto")
            authorize_scope(policy,scope,now_ns())
            return (observe_process(peer["pid"])==identity
                    and all(protect(p,administrator_sid).read_bytes()==raw
                            for p,raw in ((pp,praw),(tp,traw),(rp,rraw)))
                    and read_ref(ref,administrator_sid,protect=protect)==config)
        except (OSError,ValueError,TypeError,KeyError,AttributeError,RuntimeError):
            return False
    return ReviewAuthority(evaluator.plan_sha256,evaluator.index_sha256,verify)


def serve_enrolled_live_authority(config_path,config_sha256,administrator_sid,commissioning_ref,*,
                                  evaluator,private_key,audit_dir,endpoint_id,installed_manifest=None,
                                  scientific_gateway=None,observe_scientific_process=None):
    """Local-only transport for the existing independently commissioned service.

    Called by trusted independent service code with its actual evaluator/key.
    No generic CLI, default evaluator, remote listener, account creation,
    new authorization store or native operation is provided here.
    """
    require(os.name=="nt","actual Windows independent decision host required")
    import win32pipe,win32file,pywintypes
    from pathlib import Path
    from .a04_pipe_host import _pipe,_security,receive,send,audit_event
    from .a04_windows_peer import observe_connected_peer
    from .pc10_host_primitives import canonical as canonical_path,sha_file,source_digest
    from .ua_production_host import validate_host_configuration,read_local_resource_receipt
    path=protected(config_path,administrator_sid)
    protected(path.parent,administrator_sid)
    require(path.is_file() and digest(config_sha256) and sha_file(path)==config_sha256,
            "original protected independent service configuration required")
    config=read_ref(dict(path=str(path),sha256=config_sha256),administrator_sid,protect=protected)
    validate_host_configuration(config)
    require(source_digest()==config["source_sha256"],
            "actual commissioned independent service deployment differs")
    resource=read_local_resource_receipt(config,administrator_sid,
                                        config["project"]["resource_id"],protect=protected)
    if scientific_gateway is not None:
        from .ua_scientific_gateway import bind_gateway_scientific_evaluator
        registry_path=protected(config["a04_registry"],administrator_sid)
        protected(registry_path.parent,administrator_sid)
        writer_rows=json.loads(registry_path.read_bytes())
        require(isinstance(writer_rows,list) and bool(writer_rows)
                and all(row.get("role")=="A04" and isinstance(row.get("sid"),str)
                        for row in writer_rows),"actual original writer registry required")
        evaluator=bind_gateway_scientific_evaluator(evaluator,scientific_gateway,
            service_sid=local_process_identity(os.getpid())["sid"],
            writer_sids={row["sid"] for row in writer_rows},administrator_sid=administrator_sid,
            native_roots=resource["roots"],observe_process=observe_scientific_process)
    evaluator=bind_protected_host_configuration(evaluator,path,config_sha256,administrator_sid)
    evaluator=bind_protected_clock_observations(evaluator,path,config_sha256,administrator_sid)
    evaluator=bind_protected_worker_resource_facts(evaluator,path,config_sha256,administrator_sid)
    evaluator=bind_protected_native_review_context(evaluator,path,config_sha256,administrator_sid)
    if installed_manifest is not None:
        from .ua_host_entry import _load_installed_binding
        require(isinstance(installed_manifest,dict) and set(installed_manifest)=={"path","sha256"},
                "exact installed manifest pin required")
        _,manifest,_,manifest_config,manifest_data=_load_installed_binding(
            installed_manifest["path"],installed_manifest["sha256"],administrator_sid)
        require(manifest_config==path and manifest_data==config
                and manifest["host_config"]==dict(path=str(path),sha256=config_sha256)
                and manifest["commissioning"]==commissioning_ref
                and manifest["index_sha256"]==evaluator.index_sha256,
                "original installed manifest differs from live authority startup")
        evaluator=bind_protected_first_clock_contract(evaluator,path,config_sha256,
            administrator_sid,manifest["coordination_db"])
    evaluator=bind_protected_trial_inventory(evaluator,path,config_sha256,administrator_sid,
        coordination_db=manifest["coordination_db"] if installed_manifest is not None else None)
    producer=open_live_decision_producer(config,resource,administrator_sid,commissioning_ref,
                                          evaluator=evaluator,private_key=private_key)
    me=local_process_identity(os.getpid())
    require(_matches_live_instance(producer.enrollment,me) and producer._recheck() is True,
            "actual independent service identity required")
    roots=[canonical_path(root) for root in resource["roots"]]
    audit=protected(audit_dir,me["sid"])
    registry_path=protected(config["a04_registry"],administrator_sid)
    protected(registry_path.parent,administrator_sid)
    require(audit.is_dir() and all(not p.is_relative_to(root)
                for p in (audit,path,registry_path) for root in roots),
            "independent service state outside native writable roots required")
    require(endpoint_id in {t["scope"]["endpoint_id"] for case in config["project"]["cases"]
                            for t in case["trials"]},"original enrolled writer endpoint required")

    def registry():
        require(sha_file(protected(path,administrator_sid))==config_sha256,
                "original independent service configuration changed")
        raw=protected(registry_path,administrator_sid).read_bytes()
        rows=json.loads(raw)
        require(isinstance(rows,list) and bool(rows) and all(isinstance(row,dict)
                and row.get("role")=="A04" and isinstance(row.get("sid"),str)
                and row["sid"] not in {administrator_sid,me["sid"]} for row in rows),
                "actual independent writer registry required")
        return raw,rows

    _,initial=registry()
    sids={row["sid"] for row in initial if row.get("endpoint_id")==endpoint_id}
    require(bool(sids),"actual local writer enrollment required")
    pipe=win32pipe.CreateNamedPipe(_pipe(producer.enrollment["pipe"]),3|0x00080000,0x8,
                1,65536,65536,0,_security(me["sid"],sids))
    try:
        while True:
            try:
                win32pipe.ConnectNamedPipe(pipe,None)
            except pywintypes.error as exc:
                if exc.winerror!=535:
                    raise
            request=None
            try:
                request=receive(pipe)
                raw,rows=registry()
                require({row["sid"] for row in rows if row.get("endpoint_id")==endpoint_id}==sids,
                        "original enrolled pipe ACL scope changed")
                with observe_connected_peer(pipe,rows,endpoint_id) as observe:
                    response=producer.respond(request,observe_peer=observe)
                    require(registry()[0]==raw and producer._recheck() is True,
                            "original enrollment changed before response")
                    audit_event(audit,dict(request=request,response=response,
                                           service_identity=me,at_ns=time.time_ns()))
                    require(registry()[0]==raw and producer._recheck() is True,
                            "original enrollment changed before response")
            except Exception as exc:
                # A malformed/failed exchange cannot be mistaken for a signed
                # ALLOW. No retry, fabricated receipt or native dispatch.
                response={"status":"HOLD","error_type":type(exc).__name__}
            try:
                send(pipe,response)
                win32file.FlushFileBuffers(pipe)
            except (OSError,pywintypes.error):
                pass
            finally:
                try:
                    win32pipe.DisconnectNamedPipe(pipe)
                except pywintypes.error:
                    pass
    finally:
        pipe.Close()

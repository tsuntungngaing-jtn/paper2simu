"""Acyclic scientific Gateway startup using original independent isolation evidence.

The retained isolation index is authenticated by the original node reviewer
using the existing historical Ed25519 signature format. This is an optional
scientific-service startup path, not a new project authorization or native
grant. No commissioning/live-evaluator call is required to consume the prior
isolation evidence. The evidence producer must actually observe isolation;
this module cannot create evidence or provision an OS account.
"""
import hashlib
import json
import os
import time
from pathlib import Path

from cryptography.exceptions import InvalidSignature
from .a04_windows_peer import local_process_identity
from .gateway_integration import open_isolated_gateway
from .historical_evidence import _signer,canonical
from .isolation_evidence import PROBES,verify_isolation
from .native_first import digest
from .pc10_host_primitives import protected,sha_file,source_digest
from .receipt_evidence import load_receipt
from .review_authority import ReviewAuthority,content_digest,require_permission as require
from .ua_case_cycle import project_sha256
from .ua_node_delegation import _coordinator_roots,_private_ref,read_node_delegation
from .ua_role_service import FIELDS,SCHEMA,PIN_FIELDS,SCIENTIFIC_CALLER,RoleAppServer
from .ua_scientific_gateway import PREFIX,ALL_REVIEW_KINDS,scientific_prompt

PURPOSE="UA_SCIENTIFIC_GATEWAY_ISOLATION"
FIELDS_PROOF={"purpose","node_delegation","project_sha256","plan_sha256","source_sha256",
              "role_config","transport","evidence_index","evidence_root","isolation_approval_id",
              "receipt_key","service_sid","expires_ns"}


def open_scientific_gateway(config_ref,bootstrap_ref,administrator_sid,roots,*,
                            protect=protected,now_ns=time.time_ns,
                            observe=local_process_identity,exchange=None):
    """Open the original fixed read-only role transport without live authority.

    Both refs are trusted local service startup inputs, not Agent tool args.
    The bootstrap proof is the independently authenticated existing isolation
    decision/index for the specific actual process, roster and deployment.
    Its signature is checked with the original node review principal. This
    path never approves a scientific conclusion, native write, project veto,
    a new role identity, or unknown original turn recovery.
    """
    from .ua_production_host import validate_host_configuration
    roots=_coordinator_roots(roots)
    config=_private_ref(config_ref,administrator_sid,roots,protect)
    validate_host_configuration(config)
    node,trust,_,_=read_node_delegation(config,administrator_sid,roots,protect=protect,now_ns=now_ns)
    packet=_private_ref(bootstrap_ref,administrator_sid,roots,protect)
    require(isinstance(packet,dict) and set(packet)=={"statement","review"},
            "original independently authenticated isolation proof required")
    s=packet["statement"];project=config["project"]
    require(isinstance(s,dict) and set(s)==FIELDS_PROOF and s["purpose"]==PURPOSE
            and s["node_delegation"]==config["node_delegation"]
            and s["project_sha256"]==project_sha256(project)
            and s["plan_sha256"]==project["plan_sha256"]
            and s["source_sha256"]==config["source_sha256"]==source_digest()
            and type(s["expires_ns"]) is int and now_ns()<s["expires_ns"]<=project["expires_ns"]
            and packet["review"]["principal"]==node["review"]["principal"],
            "original scientific isolation proof scope differs")
    try:
        _signer(packet["review"],"independent_reviewer",trust,s)
    except (KeyError,TypeError,ValueError,InvalidSignature) as exc:
        raise PermissionError("original independent isolation signature rejected") from exc
    me=observe(os.getpid());sid=me["sid"]
    registry=protect(config["a04_registry"],administrator_sid)
    protect(registry.parent,administrator_sid)
    raw_registry=registry.read_bytes()
    writers={row["sid"] for row in json.loads(raw_registry)}
    forbidden=writers|{administrator_sid,node["statement"]["delegate_sid"]}
    require(sid==s["service_sid"] and sid not in forbidden,
            "actual separate scientific service identity required")
    rc=_private_ref(s["role_config"],administrator_sid,roots,protect)
    pin=s["transport"]
    require(isinstance(rc,dict) and set(rc)==FIELDS|{"caller_role"} and rc["schema"]==SCHEMA
            and rc["caller_role"]==SCIENTIFIC_CALLER and rc["writer_sid"]==sid
            and rc["administrator_sid"]==administrator_sid and rc["role"] in {"A05","A07"}
            and rc["source_sha256"]==s["source_sha256"] and rc["role_sid"] not in forbidden|{sid}
            and isinstance(pin,dict) and set(pin)==PIN_FIELDS and pin["pipe"]==rc["pipe"]
            and pin["role_config_sha256"]==s["role_config"]["sha256"]
            and pin["server_identity"]["sid"]==pin["provider_identity"]["sid"]==rc["role_sid"],
            "original independent scientific role transport differs")
    caller_registry=_private_ref(rc["registry"],administrator_sid,roots,protect)
    require(isinstance(caller_registry,list) and caller_registry and all(
        row.get("role")==SCIENTIFIC_CALLER and row.get("sid")==sid for row in caller_registry)
        and len([row for row in caller_registry if row["pid"]==me["pid"] and row["birth_ns"]==me["birth_ns"]
                 and row["endpoint_id"]==rc["endpoint_id"] and now_ns()<row["expires_ns"]])==1,
        "actual original scientific caller registration required")
    g=dict(rc["gateway_config"],role_transport=pin);e=rc["enrollment"];roster=rc["roster"]
    require(e["roles"]==[rc["role"]] and e["native_writes"] is False
            and e["provider_acl"]=="READ_ONLY_ENFORCED" and e["provider_id"]=="codex-app-server"
            and time.time()<e["expires_at"],"original scientific read-only enrollment required")
    require(isinstance(roster,dict) and roster,"original scientific roster required")
    for key,task in roster.items():
        b=task["binding"];prompt=task["prompt"]
        require(set(task)=={"binding","prompt"} and b["role"]==rc["role"]
                and b["scope"]=="independent_review" and b["plan_sha256"]==s["plan_sha256"]
                and b["host_id"]==e["host_id"] and b["host_enrollment_sha256"]==content_digest(e)
                and b["idempotency_key"]==key==content_digest({k:b[k] for k in
                    ("task_id","plan_sha256","dispatch_id","operation_id","host_id")})
                and isinstance(prompt,str) and prompt.startswith(PREFIX),"original scientific task scope required")
        doc=json.loads(prompt[len(PREFIX):]);request=doc["request"]
        require(request["kind"] in ALL_REVIEW_KINDS and doc["request_sha256"]==content_digest(request)
                and prompt==scientific_prompt(request["kind"],request["payload"],doc["evidence"]),
                "original scientific prompt differs")
    index=_private_ref(s["evidence_index"],administrator_sid,roots,protect)
    index_sha=content_digest(index)
    root=protect(s["evidence_root"],administrator_sid)
    protect(root.parent,administrator_sid)
    require(root.is_dir() and not any(root.is_relative_to(p) for p in roots),
            "original protected isolation evidence root required")
    def retained(rid):
        record=index[rid]
        path=protect(root/record["path"],administrator_sid)
        protect(path.parent,administrator_sid)
        require(path.is_relative_to(root),"original isolation receipt outside root")
        return load_receipt(root,index,rid)
    approval=retained(s["isolation_approval_id"])
    probes={rid:retained(rid) for rid in approval["probes"].values()}
    require(set(approval["probes"])==set(PROBES),"original full isolation observations required")
    observation=approval["binding"]["process"]
    require(approval["binding"]==dict(configuration_sha256=content_digest(g),
            enrollment_sha256=content_digest(e),process=observation)
            and observation["service_identity"]==pin["server_identity"]
            and observation["provider_identity"]==pin["provider_identity"],
            "original independently approved instance differs")
    keyref=s["receipt_key"]
    require(isinstance(keyref,dict) and set(keyref)=={"path","sha256"} and digest(keyref["sha256"]),
            "exact original receipt authentication key required")
    kp=protect(keyref["path"],sid,secret=True);protect(kp.parent,sid)
    key=kp.read_bytes()
    require(len(key)>=32 and hashlib.sha256(key).hexdigest()==keyref["sha256"],
            "original private receipt key differs")
    for name in ("workspace","profile","gateway_db"):
        p=Path(g[name]).resolve()
        require(not any(p.is_relative_to(x) or x.is_relative_to(p) for x in roots)
                and not kp.is_relative_to(p),"scientific provider path overlaps native or secret state")
    db=Path(g["gateway_db"])
    protect(db.parent,sid)
    if db.exists():protect(db,sid)
    state={}
    def original():
        return (now_ns()<s["expires_ns"] and time.time()<e["expires_at"]
                and observe(os.getpid())==me
                and _private_ref(config_ref,administrator_sid,roots,protect)==config
                and _private_ref(bootstrap_ref,administrator_sid,roots,protect)==packet
                and read_node_delegation(config,administrator_sid,roots,protect=protect,now_ns=now_ns)[0]==node
                and protect(registry,administrator_sid).read_bytes()==raw_registry
                and _private_ref(s["role_config"],administrator_sid,roots,protect)==rc
                and _private_ref(rc["registry"],administrator_sid,roots,protect)==caller_registry
                and _private_ref(s["evidence_index"],administrator_sid,roots,protect)==index
                and sha_file(protect(kp,sid,secret=True))==keyref["sha256"])
    def verify(kind,payload):
        try:
            if not original():return False
            if kind in {"round12_app_server_launch","round13_external_launcher"}:return payload==g
            if kind=="round12_gateway_isolation":return payload==e
            if kind=="round12_gateway_roster":
                return payload==dict(enrollment_sha256=content_digest(e),roster=roster)
            if kind=="round13_actual_isolation_probe":
                rid=payload["receipt_id"]
                return rid in probes and payload==probes[rid]==retained(rid)
            if kind=="round13_independent_isolation_approval":
                return payload==approval==retained(s["isolation_approval_id"])
            if kind=="round12_actual_app_server_instance":
                return payload==dict(configuration_sha256=content_digest(g),**{
                    k:v for k,v in observation.items() if k!="configuration_sha256"},
                    enrollment_sha256=content_digest(e))
            client=state.get("client")
            if client is None:return False
            actual=dict(client.observation(),initialize=client.initialize_observation)
            if actual!=observation:return False
            if kind in {"round13_gateway_isolation_admission","round13_active_isolation"}:
                result=verify_isolation(g,e,observation=actual,root=root,index=index,authority=authority,
                    approval_id=s["isolation_approval_id"])
                expected=dict(enrollment_sha256=content_digest(e),admission=dict(result=result,
                    observation=actual,approval_id=s["isolation_approval_id"],index_sha256=index_sha,
                    configuration_sha256=content_digest(g)))
                if kind=="round13_active_isolation":
                    expected["lookup"]=payload["lookup"]
                    if type(payload["lookup"]) is not bool:return False
                return payload==expected
            if kind in {"round12_gateway_dispatch","round12_gateway_lookup"}:
                return roster.get(payload["binding"]["idempotency_key"])==payload
            if kind=="round12_worker_receipt":
                gateway=state.get("gateway")
                b=payload["host_binding"];actual_id=payload["actual_identity"]
                task=roster.get(b["idempotency_key"])
                return (gateway is not None and gateway.verify_receipt(payload)
                        and task is not None and task["binding"]==b
                        and actual_id["provider_instance"]==e["provider_instance"]
                        and client.read_turn(actual_id["thread_id"],actual_id["call_id"])==payload["provider_observation"])
            return False
        except (OSError,ValueError,TypeError,KeyError,AttributeError,RuntimeError):
            return False
    authority=ReviewAuthority(s["plan_sha256"],index_sha,verify)
    def launch(paths,environment,protocol):
        options={} if exchange is None else {"exchange":exchange}
        client=RoleAppServer(pin=pin,configuration=g,enrollment=e,roster=roster,
                              protocol=protocol,observe=observe,**options)
        state["client"]=client
        return client
    gateway=open_isolated_gateway(g,enrollment=e,roster=roster,authority=authority,environment={},
        receipt_key=key,isolated_launcher=launch,observe_process=lambda c:c.observation(),
        evidence_root=root,evidence_index=index,isolation_approval_id=s["isolation_approval_id"])
    state["gateway"]=gateway
    return gateway

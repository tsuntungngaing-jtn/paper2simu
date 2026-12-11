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
from .ua_scientific_gateway import parse_scientific_prompt

PURPOSE="UA_SCIENTIFIC_GATEWAY_ISOLATION"
FIELDS_PROOF={"purpose","node_delegation","project_sha256","plan_sha256","source_sha256",
              "role_config","transport","evidence_index","evidence_root","isolation_approval_id",
              "receipt_key","service_sid","expires_ns"}


REVIEW_LANE_FIELDS={"review_publication_root","project_review_key"}
PROJECT_INDEX_FIELDS={"project_evidence_index"}


def read_scientific_bootstrap(config_ref,bootstrap_ref,administrator_sid,roots,*,
                              protect=protected,now_ns=time.time_ns):
    """Read the existing authenticated proof without contacting a provider."""
    from .ua_production_host import validate_host_configuration
    roots=_coordinator_roots(roots)
    config=_private_ref(config_ref,administrator_sid,roots,protect)
    validate_host_configuration(config)
    node,trust,_,_=read_node_delegation(config,administrator_sid,roots,protect=protect,now_ns=now_ns)
    packet=_private_ref(bootstrap_ref,administrator_sid,roots,protect)
    require(isinstance(packet,dict) and set(packet)=={"statement","review"},
            "original independently authenticated isolation proof required")
    s=packet["statement"];project=config["project"]
    require(isinstance(s,dict) and set(s) in (FIELDS_PROOF,FIELDS_PROOF|REVIEW_LANE_FIELDS,
                FIELDS_PROOF|PROJECT_INDEX_FIELDS,FIELDS_PROOF|REVIEW_LANE_FIELDS|PROJECT_INDEX_FIELDS)
            and s["purpose"]==PURPOSE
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
    return config,node,trust,packet


def _project_evidence(s,administrator_sid,roots,protect):
    """The project evidence is frozen before its review prompt and isolation index.

    Legacy proof without the explicit project index keeps its old interpretation.
    The independently signed proof binds both refs; no unsigned index switch.
    """
    isolation=_private_ref(s["evidence_index"],administrator_sid,roots,protect)
    if "project_evidence_index" not in s:
        return isolation
    project=_private_ref(s["project_evidence_index"],administrator_sid,roots,protect)
    require(isinstance(project,dict) and project
            and all(isinstance(row,dict) and digest(row.get("sha256")) for row in project.values())
            and content_digest(project)!=content_digest(isolation),
            "distinct original project evidence index required")
    return project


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
    roots=_coordinator_roots(roots)
    config,node,trust,packet=read_scientific_bootstrap(config_ref,bootstrap_ref,
        administrator_sid,roots,protect=protect,now_ns=now_ns)
    s=packet["statement"]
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
    project_index=_project_evidence(s,administrator_sid,roots,protect)
    project_index_sha=content_digest(project_index)
    require(isinstance(roster,dict) and roster,"original scientific roster required")
    for key,task in roster.items():
        b=task["binding"];prompt=task["prompt"]
        require(set(task)=={"binding","prompt"} and b["role"]==rc["role"]
                and b["scope"]=="independent_review" and b["plan_sha256"]==s["plan_sha256"]
                and b["host_id"]==e["host_id"] and b["host_enrollment_sha256"]==content_digest(e)
                and b["idempotency_key"]==key==content_digest({k:b[k] for k in
                    ("task_id","plan_sha256","dispatch_id","operation_id","host_id")})
                and isinstance(prompt,str),"original scientific task scope required")
        doc=parse_scientific_prompt(prompt)
        require(doc is not None,"original scientific prompt differs")
        if "project_evidence_index" in s:
            hashes={row["sha256"] for row in project_index.values()}
            require(isinstance(doc["evidence"],list) and doc["evidence"]
                    and all(isinstance(item,dict) and item.get("sha256") in hashes
                            for item in doc["evidence"]),
                    "scientific prompt evidence outside signed original project index")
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
                and _project_evidence(s,administrator_sid,roots,protect)==project_index
                and sha_file(protect(kp,sid,secret=True))==keyref["sha256"])
    def verify(kind,payload):
        try:
            if not original():return False
            if kind=="ua_scientific_project_index":
                return payload==dict(plan_sha256=s["plan_sha256"],project_index_sha256=project_index_sha,
                                     isolation_index_sha256=index_sha)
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
            if kind=="ua_gateway_roster_resume_append":
                # The original Gateway transaction independently compares
                # previous rows with durable SQLite; this signed proof fixes
                # the exact additive result and existing project/enrollment.
                previous=payload["previous"];addition=payload["addition"]
                require(isinstance(previous,dict) and isinstance(addition,dict)
                        and bool(previous) and bool(addition) and not set(previous)&set(addition)
                        and dict(previous,**addition)==roster,"original additive scientific roster required")
                return payload==dict(project_sha256=s["project_sha256"],enrollment_sha256=content_digest(e),
                    previous_roster_sha256=content_digest(previous),addition_sha256=content_digest(addition),
                    current_roster_sha256=content_digest(roster),plan_sha256=s["plan_sha256"],
                    index_sha256=index_sha,previous=previous,addition=addition)
            if kind=="round13_thread_only_binding":
                gateway=state.get("gateway")
                return (gateway is not None and gateway.verify_original_thread_binding(payload)
                        and original() and dict(client.observation(),initialize=client.initialize_observation)==observation)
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
        evidence_root=root,evidence_index=index,isolation_approval_id=s["isolation_approval_id"],
        append_project_sha256=s["project_sha256"])
    state["gateway"]=gateway
    if "project_evidence_index" in s:
        # The authority above independently checks the signed exact linkage.
        # The attribute is a selector, never by itself authorization.
        gateway.scientific_project_index_sha256=project_index_sha
    return gateway



def open_retained_native_role_authority(config_ref,entry,role,administrator_sid,roots,base,*,
                                        protect=protected,now_ns=time.time_ns,observe=local_process_identity):
    """Authenticate the existing independent signed isolation proof for A04's role.

    Each role has its own isolation index, not the scientific project index.
    Static admission is verified locally from the original signature, live
    process identities and retained probes. Dynamic provider/scientific
    decisions still go to the independent project authority, never to a
    different-index pipe or a default ALLOW.
    """
    from .ua_role_service import _roster_prompts
    roots=_coordinator_roots(roots)
    br=entry["isolation_bootstrap"]
    original=read_scientific_bootstrap(config_ref,br,administrator_sid,roots,
                                      protect=protect,now_ns=now_ns)
    config,node,trust,packet=original;s=packet["statement"]
    require(isinstance(base,ReviewAuthority) and base.plan_sha256==s["plan_sha256"]
            and role in {"A05","A07"}
            and all(s[k]==entry[k] for k in ("role_config","transport","receipt_key",
                "evidence_root","evidence_index","isolation_approval_id")),
            "exact original native role isolation proof required")
    rc=_private_ref(entry["role_config"],administrator_sid,roots,protect)
    pin=entry["transport"];e=rc["enrollment"];roster=rc["roster"]
    require(set(rc)==FIELDS and rc["schema"]==SCHEMA and rc["role"]==role
            and rc["administrator_sid"]==administrator_sid
            and rc["source_sha256"]==s["source_sha256"]
            and rc["registry"]["path"]==config["a04_registry"]
            and len({administrator_sid,rc["role_sid"],rc["writer_sid"],s["service_sid"],
                     node["statement"]["delegate_sid"]})==5
            and set(pin)==PIN_FIELDS and pin["pipe"]==rc["pipe"]
            and pin["role_config_sha256"]==entry["role_config"]["sha256"]
            and pin["server_identity"]["sid"]==pin["provider_identity"]["sid"]==rc["role_sid"]
            and pin["server_identity"]["pid"]!=pin["provider_identity"]["pid"]
            and e["roles"]==[role] and e["native_writes"] is False
            and e["provider_id"]=="codex-app-server" and e["provider_acl"]=="READ_ONLY_ENFORCED"
            and rc["gateway_config"]["production_access"] is False
            and rc["gateway_config"]["mode"]=="ISOLATED_READ_ONLY"
            and rc["gateway_config"]["enrollment_sha256"]==content_digest(e),
            "original independent native role deployment differs")
    rows=_private_ref(rc["registry"],administrator_sid,roots,protect)
    require(isinstance(rows,list) and rows and all(row.get("role")=="A04" and
            row.get("sid")==rc["writer_sid"] for row in rows),
            "original A04 role caller registry required")
    _roster_prompts(roster,e,role)
    require(all(t["binding"]["plan_sha256"]==base.plan_sha256 for t in roster.values()),
            "original native role plan differs")
    cfg=dict(rc["gateway_config"],role_transport=pin)
    index=_private_ref(entry["evidence_index"],administrator_sid,roots,protect)
    index_sha=content_digest(index)
    root=protect(entry["evidence_root"],administrator_sid);protect(root.parent,administrator_sid)
    require(root.is_dir() and not any(root.is_relative_to(p) or p.is_relative_to(root) for p in roots),
            "original private native role evidence root required")
    def retained(rid):
        row=index[rid];path=protect(root/row["path"],administrator_sid)
        protect(path.parent,administrator_sid)
        require(path.is_relative_to(root),"original role receipt outside retained root")
        return load_receipt(root,index,rid)
    approval=retained(entry["isolation_approval_id"])
    require(set(approval["probes"])==set(PROBES),"actual native role probes required")
    probes={rid:retained(rid) for rid in approval["probes"].values()}
    observation=approval["binding"]["process"]
    expected_observation=dict(pid=pin["provider_identity"]["pid"],
        process_birth_id=str(pin["provider_identity"]["birth_ns"]),os_identity=rc["role_sid"],
        provider_instance=e["provider_instance"],configuration_sha256=content_digest(cfg),
        service_identity=pin["server_identity"],provider_identity=pin["provider_identity"],
        initialize=observation.get("initialize"))
    require(observation==expected_observation and isinstance(observation["initialize"],dict),
            "actual native role isolation instance binding differs")
    def proof_verify(kind,payload):
        if kind=="round13_actual_isolation_probe":
            rid=payload["receipt_id"]
            return rid in probes and payload==probes[rid]==retained(rid)
        if kind=="round13_independent_isolation_approval":
            return payload==approval==retained(entry["isolation_approval_id"])
        return False
    proof_authority=ReviewAuthority(base.plan_sha256,index_sha,proof_verify)
    def recheck():
        return (now_ns()<s["expires_ns"] and time.time()<e["expires_at"]
            and read_scientific_bootstrap(config_ref,br,administrator_sid,roots,
                protect=protect,now_ns=now_ns)==original
            and _private_ref(entry["role_config"],administrator_sid,roots,protect)==rc
            and _private_ref(rc["registry"],administrator_sid,roots,protect)==rows
            and _private_ref(entry["evidence_index"],administrator_sid,roots,protect)==index
            and all(observe(pin[k]["pid"])==pin[k] for k in ("server_identity","provider_identity")))
    def admission():
        require(recheck(),"actual original native role instance changed")
        result=verify_isolation(cfg,e,observation=observation,root=root,index=index,
            authority=proof_authority,approval_id=entry["isolation_approval_id"])
        require(recheck(),"actual native role isolation changed")
        return dict(result=result,observation=observation,approval_id=entry["isolation_approval_id"],
                    index_sha256=index_sha,configuration_sha256=content_digest(cfg))
    admission()
    def verify(kind,payload):
        try:
            if kind in {"ua_production_role_launch","round12_app_server_launch","round13_external_launcher",
                        "round12_gateway_isolation","round12_gateway_roster","round12_actual_app_server_instance",
                        "round13_actual_isolation_probe","round13_independent_isolation_approval",
                        "round13_gateway_isolation_admission","round13_active_isolation",
                        "round12_gateway_dispatch","round12_gateway_lookup","ua_gateway_roster_resume_append"}:
                current=admission()
                if kind=="ua_production_role_launch":
                    return payload==dict(role=role,project_sha256=s["project_sha256"],
                        configuration=cfg,enrollment=e,roster=roster)
                if kind in {"round12_app_server_launch","round13_external_launcher"}:
                    return payload==cfg
                if kind=="round12_gateway_isolation":
                    return payload==e
                if kind=="round12_gateway_roster":
                    return payload==dict(enrollment_sha256=content_digest(e),roster=roster)
                if kind=="round12_actual_app_server_instance":
                    return payload==dict(observation,enrollment_sha256=content_digest(e))
                if kind in {"round13_actual_isolation_probe","round13_independent_isolation_approval"}:
                    return proof_verify(kind,payload)
                if kind in {"round13_gateway_isolation_admission","round13_active_isolation"}:
                    expected=dict(enrollment_sha256=content_digest(e),admission=current)
                    if kind=="round13_active_isolation":
                        require(type(payload["lookup"]) is bool,"exact original lookup mode required")
                        expected["lookup"]=payload["lookup"]
                    return payload==expected
                if kind in {"round12_gateway_dispatch","round12_gateway_lookup"}:
                    return roster.get(payload["binding"]["idempotency_key"])==payload
                previous=payload["previous"];addition=payload["addition"]
                require(isinstance(previous,dict) and isinstance(addition,dict) and previous and addition
                        and not set(previous)&set(addition) and dict(previous,**addition)==roster,
                        "original additive native role roster required")
                return payload==dict(project_sha256=s["project_sha256"],enrollment_sha256=content_digest(e),
                    previous_roster_sha256=content_digest(previous),addition_sha256=content_digest(addition),
                    current_roster_sha256=content_digest(roster),plan_sha256=base.plan_sha256,
                    index_sha256=index_sha,previous=previous,addition=addition)
            # No unsigned promotion of a provider MAC, science, native grant
            # or terminal proof. The actual live project authority owns these.
            return base.verify(kind,payload)
        except (OSError,ValueError,TypeError,KeyError,AttributeError,RuntimeError):
            return False
    return ReviewAuthority(base.plan_sha256,index_sha,verify)


REVIEW_REQUEST_FIELDS={"schema","host_config","bootstrap","purpose","live_authority"}
REVIEW_REQUEST_SCHEMA="ua-independent-project-review-request/1"


def _review_lane(config_ref,bootstrap_ref,administrator_sid,roots,*,purpose,index_sha256,
                 live_authority,protect,now_ns):
    from .ua_node_delegation import reviewable_delegated_statement
    roots=_coordinator_roots(roots)
    config,node,trust,packet=read_scientific_bootstrap(config_ref,bootstrap_ref,administrator_sid,
        roots,protect=protect,now_ns=now_ns)
    s=packet["statement"]
    require(REVIEW_LANE_FIELDS<=set(s),"original signed independent review publication lane required")
    index=_project_evidence(s,administrator_sid,roots,protect)
    require(content_digest(index)==index_sha256,"original independent review index differs")
    same_node,same_trust,statement=reviewable_delegated_statement(config,administrator_sid,roots,
        purpose=purpose,index_sha256=index_sha256,live_authority=live_authority,
        protect=protect,now_ns=now_ns)
    require(same_node==node and same_trust==trust,"original independent review authority changed")
    sid=s["service_sid"]
    registry=protect(config["a04_registry"],administrator_sid)
    protect(registry.parent,administrator_sid)
    require(sid not in {administrator_sid,node["statement"]["delegate_sid"]}|
                {row["sid"] for row in json.loads(registry.read_bytes())},
            "separate original independent review service required")
    root=protect(s["review_publication_root"],sid)
    protect(root.parent,administrator_sid)
    rc=_private_ref(s["role_config"],administrator_sid,roots,protect)
    disjoint=list(roots)+[Path(config["project"]["controller_root"]),
        Path(s["evidence_root"]),Path(rc["gateway_config"]["profile"]),
        Path(rc["gateway_config"]["workspace"]),Path(rc["gateway_config"]["gateway_db"])]
    if "publication_root" in node["statement"]:
        disjoint.append(Path(node["statement"]["publication_root"]))
    refs=(config_ref,bootstrap_ref,config["node_delegation"],config["project_grant_trust"],
          config["recovery_trust"],node["statement"]["resource_template"],s["role_config"],
          s["evidence_index"],s["receipt_key"],s["project_review_key"])
    if "project_evidence_index" in s:
        refs+= (s["project_evidence_index"],)
    require(root.is_dir()
            and all(not root.is_relative_to(p) and not p.is_relative_to(root) for p in disjoint)
            and all(not Path(ref["path"]).is_relative_to(root) for ref in refs),
            "independent review publication must be separate from authority and native state")
    path=root/(content_digest(statement)+"-review.json")
    return config,node,trust,packet,statement,path


def _verify_review(review,trust,node,statement):
    require(isinstance(review,dict) and review.get("principal")==node["review"]["principal"],
            "original independent project reviewer required")
    try:
        _signer(review,"independent_reviewer",trust,statement)
    except (KeyError,TypeError,ValueError,InvalidSignature) as exc:
        raise PermissionError("actual independent project signature rejected") from exc
    return True


def read_project_review_artifact(config_ref,bootstrap_ref,review_ref,administrator_sid,roots,*,
                                 purpose,index_sha256,live_authority=None,protect=protected,
                                 now_ns=time.time_ns):
    """Delegate-side read of the exact reviewer-owned lane, no provider RPC.

    The original project statement and enrolled signature are mandatory.
    A copied receipt outside its signed slot never becomes authorization.
    """
    _,node,trust,packet,statement,path=_review_lane(config_ref,bootstrap_ref,administrator_sid,
        roots,purpose=purpose,index_sha256=index_sha256,live_authority=live_authority,
        protect=protect,now_ns=now_ns)
    require(isinstance(review_ref,dict) and set(review_ref)=={"path","sha256"}
            and review_ref["path"]==str(path),"exact signed project review publication slot required")
    review=_private_ref(review_ref,packet["statement"]["service_sid"],_coordinator_roots(roots),protect)
    _verify_review(review,trust,node,statement)
    return review


def run_project_review(request_ref,administrator_sid,roots,*,protect=protected,now_ns=time.time_ns,
                       observe=local_process_identity,exchange=None):
    """Actual installed one-shot independent reviewer service action.

    Inputs are retained administrator-protected task requests. No secret or
    native tool is exposed. Replay authenticates an existing signed review
    without dispatching another scientific turn or signing another packet.
    """
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
    from cryptography.hazmat.primitives.serialization import Encoding,PublicFormat
    from .ua_node_delegation import (_original_publication_archive,_read_original_publication,
                                    _publish_recoverable_original)
    from .ua_scientific_gateway import issue_independent_project_review,PROJECT_REVIEW_KINDS
    import base64
    roots=_coordinator_roots(roots)
    request=_private_ref(request_ref,administrator_sid,roots,protect)
    require(isinstance(request,dict) and set(request)==REVIEW_REQUEST_FIELDS
            and request["schema"]==REVIEW_REQUEST_SCHEMA and request["purpose"] in PROJECT_REVIEW_KINDS,
            "exact original independent review request required")
    cr=request["host_config"];br=request["bootstrap"];purpose=request["purpose"]
    live=None if request["live_authority"] is None else _private_ref(
        request["live_authority"],administrator_sid,roots,protect)
    _,_,_,packet=read_scientific_bootstrap(cr,br,administrator_sid,roots,protect=protect,now_ns=now_ns)
    s=packet["statement"]
    index_sha=content_digest(_project_evidence(s,administrator_sid,roots,protect))
    def lane():
        return _review_lane(cr,br,administrator_sid,roots,purpose=purpose,index_sha256=index_sha,
                            live_authority=live,protect=protect,now_ns=now_ns)
    original=lane();config,node,trust,packet,statement,path=original
    sid=s["service_sid"];identity=observe(os.getpid())
    require(identity["sid"]==sid,"actual original independent review service required")
    keyref=s["project_review_key"]
    require(isinstance(keyref,dict) and set(keyref)=={"path","sha256"} and digest(keyref["sha256"]),
            "exact original independent project signing key required")
    keypath=protect(keyref["path"],sid,secret=True);protect(keypath.parent,sid)
    require(not keypath.is_relative_to(path.parent)
            and not any(keypath.is_relative_to(root) for root in roots)
            and keyref!=s["receipt_key"],"independent signing key outside publication and native state required")
    rc=_private_ref(s["role_config"],administrator_sid,roots,protect)
    require(not any(keypath.is_relative_to(Path(rc["gateway_config"][name]))
                    for name in ("workspace","profile","gateway_db")),
            "independent signing key outside provider state required")
    raw=keypath.read_bytes()
    require(hashlib.sha256(raw).hexdigest()==keyref["sha256"],"original signing key differs")
    key=Ed25519PrivateKey.from_private_bytes(raw)
    principal=node["review"]["principal"]
    require(key.public_key().public_bytes(Encoding.Raw,PublicFormat.Raw)==
            base64.b64decode(trust["principals"][principal]["public_key"],validate=True),
            "original enrolled independent signing key required")
    def recheck():
        return (observe(os.getpid())==identity and lane()==original
                and _private_ref(request_ref,administrator_sid,roots,protect)==request
                and sha_file(protect(keypath,sid,secret=True))==keyref["sha256"]
                and (request["live_authority"] is None or
                    _private_ref(request["live_authority"],administrator_sid,roots,protect)==live))
    def validate(value):
        return _verify_review(value,trust,node,statement)
    require(recheck(),"original independent review request changed")
    archive=_original_publication_archive(path,sid,protect)
    value=_read_original_publication(path,archive,validate,sid,protect)
    if value is None:
        gateway=open_scientific_gateway(cr,br,administrator_sid,roots,protect=protect,now_ns=now_ns,
                                        observe=observe,exchange=exchange)
        try:
            value=issue_independent_project_review(cr,administrator_sid,roots,purpose=purpose,gateway=gateway,
                private_key=key,observe_process=lambda c:c.observation(),live_authority=live,
                protect=protect,now_ns=now_ns)
        finally:
            gateway.client.close()
    require(recheck(),"original independent review request changed before publication")
    ref=_publish_recoverable_original(path,archive,value,validate,sid,protect)
    require(recheck(),"original independent review request changed after publication")
    return dict(status="INDEPENDENT_PROJECT_REVIEW_PUBLISHED",purpose=purpose,reference=ref,
                project_sha256=project_sha256(config["project"]),native_execution="NOT_RUN")


def scan_project_review_inbox(request_root,administrator_sid,roots,*,protect=protected,
                              now_ns=time.time_ns,observe=local_process_identity,exchange=None):
    """Continuous independent service consumes immutable requests, never signs as A04.
    One malformed or denied project cannot block the others in the same inbox.
    """
    roots=_coordinator_roots(roots)
    inbox=protect(request_root,administrator_sid);protect(inbox.parent,administrator_sid)
    require(inbox.is_dir() and not any(inbox.is_relative_to(p) or p.is_relative_to(inbox) for p in roots),
            "private independent review inbox required")
    identity=observe(os.getpid())
    require(identity["sid"]!=administrator_sid,"separate independent service identity required")
    results=[]
    for path in sorted(inbox.glob("*.json")):
        require(observe(os.getpid())==identity and protect(inbox,administrator_sid)==inbox,
                "independent review inbox or service identity changed")
        try:
            require(digest(path.stem),"exact content-addressed review request required")
            result=run_project_review(dict(path=str(path),sha256=path.stem),administrator_sid,roots,
                protect=protect,now_ns=now_ns,observe=observe,exchange=exchange)
            results.append(dict(request=path.name,**result))
        except EOFError as exc:
            # The original publication/turn may already exist. Leave it for
            # the next normal retained-state readback, not an immediate retry.
            results.append(dict(request=path.name,status="REQUEST_UNCONFIRMED",
                                error_type=type(exc).__name__,publication="UNKNOWN",
                                native_execution="NOT_RUN"))
        except (OSError,ValueError,KeyError,TypeError,AttributeError,RuntimeError,InvalidSignature) as exc:
            results.append(dict(request=path.name,status="REQUEST_BLOCKED",
                                error_type=type(exc).__name__,native_execution="NOT_RUN"))
    return dict(status="INDEPENDENT_REVIEW_INBOX_SCANNED",results=results,native_execution="NOT_RUN")


def run_installed_scientific_live_service(manifest_ref,bootstrap_ref,administrator_sid,*,
                                          audit_dir,endpoint_id,protect=protected,
                                          now_ns=time.time_ns,observe=local_process_identity,
                                          exchange=None):
    """Fixed local live service entry using an existing installed manifest.

    The original commissioning names the live identity/key. The existing
    separately authenticated scientific bootstrap names the private key,
    roster and isolated provider. No user-selected callback or new trust
    store. Only exact static scientific decisions are prepared before the
    pipe opens; the live evaluator reads original terminal receipts and
    rechecks evidence. Unimplemented live veto/recovery kinds HOLD rather
    than borrowing approval from the static scientific results.
    """
    import base64
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
    from cryptography.hazmat.primitives.serialization import Encoding,PublicFormat
    from .ua_host_entry import _load_installed_binding
    from .ua_production_host import read_local_resource_receipt
    from .ua_commissioning_authority import read_commissioning
    from .ua_live_authority import (_matches_live_instance,validate_enrollment,
                                    serve_enrolled_live_authority)
    from .ua_scientific_gateway import (LIVE_SCIENCE_KINDS,LiveScientificPreparation,
                                        bind_current_project_review,scientific_project_index)
    require(isinstance(manifest_ref,dict) and set(manifest_ref)=={"path","sha256"},
            "exact original installed manifest reference required")
    path,manifest,output,config_path,config=_load_installed_binding(
        manifest_ref["path"],manifest_ref["sha256"],administrator_sid)
    require(manifest["source_sha256"]==source_digest(),
            "original installed scientific service deployment differs")
    cr=manifest["host_config"];project=config["project"]
    resource=read_local_resource_receipt(config,administrator_sid,project["resource_id"],protect=protect)
    roots=_coordinator_roots(resource["roots"])
    require(output in roots,"original installed output root differs")
    require(_private_ref(manifest_ref,administrator_sid,roots,protect)==manifest
            and _private_ref(cr,administrator_sid,roots,protect)==config,
            "original protected installed service input differs")
    packet,trust,refs,retained,read=read_commissioning(config,resource,administrator_sid,
        manifest["commissioning"],protect=protect,now_ns=now_ns)
    enrollment=packet["statement"].get("live_authority")
    key=validate_enrollment(enrollment,trust,administrator_sid)
    original=read_scientific_bootstrap(cr,bootstrap_ref,administrator_sid,roots,
        protect=protect,now_ns=now_ns)
    boot_config,node,boot_trust,proof=original
    statement=proof["statement"];me=observe(os.getpid());sid=me["sid"]
    require(boot_config==config and boot_trust==trust and _matches_live_instance(enrollment,me)
            and statement["service_sid"]==sid and proof["review"]["principal"]==enrollment["principal"]
            and sid not in {administrator_sid,node["statement"]["delegate_sid"]},
            "actual commissioned independent live identity and scientific signer required")
    index_sha=content_digest(_project_evidence(statement,administrator_sid,roots,protect))
    require(index_sha==manifest["index_sha256"] and "project_review_key" in statement,
            "original commissioned scientific index and enrolled key required")
    registry=protect(config["a04_registry"],administrator_sid)
    protect(registry.parent,administrator_sid)
    registry_raw=registry.read_bytes();rows=json.loads(registry_raw)
    require(isinstance(rows,list) and rows and all(row.get("role")=="A04" and isinstance(row.get("sid"),str)
                                                  for row in rows),
            "original writer registry required")
    writers={row["sid"] for row in rows}
    require(sid not in writers and endpoint_id in {t["scope"].get("endpoint_id")
        for case in project["cases"] for t in case["trials"]},
        "actual separate live service and original writer endpoint required")
    keyref=statement["project_review_key"]
    require(isinstance(keyref,dict) and set(keyref)=={"path","sha256"} and digest(keyref["sha256"]),
            "exact original independent live signing key reference required")
    keypath=protect(keyref["path"],sid,secret=True);protect(keypath.parent,sid)
    audit=protect(audit_dir,sid);protect(audit.parent,sid)
    rc=_private_ref(statement["role_config"],administrator_sid,roots,protect)
    outside=[*roots,audit,Path(statement["review_publication_root"]),
             *(Path(rc["gateway_config"][k]) for k in ("workspace","profile","gateway_db"))]
    require(audit.is_dir() and not any(audit.is_relative_to(root) for root in roots)
            and not any(keypath.is_relative_to(p) for p in outside)
            and keyref!=statement["receipt_key"],"private live key outside provider, audit and native state required")
    raw=keypath.read_bytes()
    require(hashlib.sha256(raw).hexdigest()==keyref["sha256"],
            "original live signing key differs")
    private_key=Ed25519PrivateKey.from_private_bytes(raw)
    require(private_key.public_key().public_bytes(Encoding.Raw,PublicFormat.Raw)==
            key.public_bytes(Encoding.Raw,PublicFormat.Raw),
            "actual commissioned independent live key required")
    def recheck():
        return (observe(os.getpid())==me and now_ns()<packet["statement"]["expires_ns"]
                and _private_ref(manifest_ref,administrator_sid,roots,protect)==manifest
                and _private_ref(cr,administrator_sid,roots,protect)==config
                and read_scientific_bootstrap(cr,bootstrap_ref,administrator_sid,roots,
                    protect=protect,now_ns=now_ns)==original
                and read(manifest["commissioning"])==packet
                and all(read(refs[k])==v for k,v in retained.items())
                and protect(registry,administrator_sid).read_bytes()==registry_raw
                and sha_file(protect(keypath,sid,secret=True))==keyref["sha256"])
    require(recheck(),"original commissioned live inputs changed")
    gateway=open_scientific_gateway(cr,bootstrap_ref,administrator_sid,roots,
        protect=protect,now_ns=now_ns,observe=observe,exchange=exchange)
    try:
        require(scientific_project_index(gateway)==index_sha,"actual scientific index differs")
        # Do not turn retained scientific evidence into permission for
        # unrelated live kinds. The existing deterministic fact wrappers
        # and signed commissioning remain separate.
        base=ReviewAuthority(project["plan_sha256"],index_sha,lambda k,p:None)
        role_authorities={}
        for role,entry in manifest["roles"].items():
            if "isolation_bootstrap" in entry:
                role_authorities[role]=open_retained_native_role_authority(cr,entry,role,administrator_sid,
                    roots,base,protect=protect,now_ns=now_ns,observe=observe)
        kinds=LIVE_SCIENCE_KINDS&set(enrollment["allowed_kinds"])
        require(bool(kinds),"commissioning has no enrolled static scientific decision kinds")
        args=dict(service_sid=sid,writer_sids=writers|{node["statement"]["delegate_sid"]},
            administrator_sid=administrator_sid,native_roots=roots,
            observe_process=lambda c:c.observation(),protect=protect,kinds=kinds)
        # Both long provider turns and authenticated terminal readbacks
        # happen before the bounded challenge. Live requests recheck exact
        # retained receipt bytes and current host facts without provider RPC.
        preparation=LiveScientificPreparation(base,gateway,recheck=recheck,**args)
        preparation.refresh()
        evaluator=bind_current_project_review(preparation.authority,config,recheck=recheck)
        def verify(kind,payload):
            if not recheck():
                return None
            if kind=="ua_production_role_launch":
                authority=role_authorities.get(payload.get("role"))
                return None if authority is None else authority.verify(kind,payload)
            return evaluator.verify(kind,payload)
        guarded=ReviewAuthority(base.plan_sha256,base.index_sha256,verify)
        # An unresolved original turn may finish after startup. Its readback
        # is reconciled by the independent service, never by a live request.
        import threading
        stop=threading.Event()
        worker=None
        if preparation.pending:
            def refresh():
                while not stop.wait(2):
                    try:
                        preparation.refresh(stopped=stop.is_set)
                    except (OSError,ValueError,TypeError,KeyError,RuntimeError):
                        return
                    if not preparation.pending:
                        return
            worker=threading.Thread(target=refresh,name="ua-scientific-readback",daemon=True)
            worker.start()
        try:
            return serve_enrolled_live_authority(config_path,cr["sha256"],administrator_sid,
                manifest["commissioning"],evaluator=guarded,private_key=private_key,
                audit_dir=audit,endpoint_id=endpoint_id,installed_manifest=manifest_ref)
        finally:
            stop.set()
            if worker is not None:
                worker.join()
    finally:
        gateway.client.close()


def live_main():
    import argparse
    parser=argparse.ArgumentParser(description="Run the commissioned independent local live science service")
    parser.add_argument("--manifest",required=True)
    parser.add_argument("--manifest-sha256",required=True)
    parser.add_argument("--bootstrap",required=True)
    parser.add_argument("--bootstrap-sha256",required=True)
    parser.add_argument("--administrator-sid",required=True)
    parser.add_argument("--audit-dir",required=True)
    parser.add_argument("--endpoint-id",required=True)
    args=parser.parse_args()
    require(os.name=="nt","actual local Windows independent review service required")
    run_installed_scientific_live_service(dict(path=args.manifest,sha256=args.manifest_sha256),
        dict(path=args.bootstrap,sha256=args.bootstrap_sha256),args.administrator_sid,
        audit_dir=args.audit_dir,endpoint_id=args.endpoint_id)


def main():
    import argparse
    parser=argparse.ArgumentParser(description=__doc__)
    mode=parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--request")
    mode.add_argument("--scan-inbox")
    mode.add_argument("--watch-inbox")
    parser.add_argument("--request-sha256")
    parser.add_argument("--administrator-sid",required=True)
    parser.add_argument("--root",action="append",required=True)
    parser.add_argument("--poll-seconds",type=int,default=10)
    args=parser.parse_args()
    require(os.name=="nt","actual local Windows independent review service required")
    if args.request:
        require(digest(args.request_sha256),"exact original review request SHA-256 required")
        print(json.dumps(run_project_review(dict(path=args.request,sha256=args.request_sha256),
            args.administrator_sid,args.root),ensure_ascii=False),flush=True)
        return
    require(args.request_sha256 is None and 1<=args.poll_seconds<=300,
            "bounded local independent inbox polling required")
    while True:
        print(json.dumps(scan_project_review_inbox(args.scan_inbox or args.watch_inbox,
            args.administrator_sid,args.root),ensure_ascii=False),flush=True)
        if args.scan_inbox:
            return
        time.sleep(args.poll_seconds)


if __name__=="__main__":
    main()

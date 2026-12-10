"""Trusted operator integration entrypoint for the App Server gateway.

No automatic deployment or login; approved strict UA COMSOL host composition is supported. An independent verifier
must approve the actual executable, generated protocol schema, isolated profile,
account/network/tool inventory, and private gateway store before launch.
"""
from pathlib import Path
import hashlib
import json
from .app_protocol import AppProtocol
from .isolation_evidence import verify_isolation
from .codex_app_server import AppServer
from .host_gateway import HostGateway
from .review_authority import content_digest,require_verified,ReviewAuthority

def open_isolated_gateway(config,*,enrollment,roster,authority,environment,receipt_key,
                          isolated_launcher=None,evidence_root=None,evidence_index=None,isolation_approval_id=None,
                          observe_process=None,independent_isolation_review=None,
                          append_project_sha256=None):
    required=("executable","profile","workspace","gateway_db","schema_file")
    if any(not isinstance(config.get(k),str) or not Path(config[k]).is_absolute() for k in required):
        raise ValueError("explicit absolute isolated deployment paths required")
    paths={k:Path(config[k]).resolve(strict=k!="gateway_db") for k in required}
    if paths["gateway_db"].is_relative_to(paths["workspace"]) or paths["gateway_db"].is_relative_to(paths["profile"]):
        raise ValueError("private gateway database must be outside worker workspace/profile")
    for name in ("executable","schema_file"):
        if hashlib.sha256(paths[name].read_bytes()).hexdigest()!=config.get(name+"_sha256"):
            raise ValueError("approved executable or generated protocol schema changed")
    if config.get("mode")!="ISOLATED_READ_ONLY" or config.get("production_access") is not False:
        raise ValueError("isolated candidate only")
    if config.get("enrollment_sha256")!=content_digest(enrollment):
        raise ValueError("deployment enrollment mismatch")
    require_verified(authority,"round12_app_server_launch",config)
    require_verified(authority,"round12_gateway_isolation",enrollment)
    require_verified(authority,"round12_gateway_roster",{"enrollment_sha256":content_digest(enrollment),"roster":roster})
    # The caller must provide an independently approved launcher that actually
    # enforces external OS/tool isolation. Same-account Popen is not admission.
    if not callable(isolated_launcher) or not callable(observe_process) or (not callable(independent_isolation_review) and (evidence_root is None or evidence_index is None or not isolation_approval_id)):
        raise PermissionError("BLOCKED_EXTERNAL_ISOLATION_AND_APPROVAL_REQUIRED")
    raw_schema=paths["schema_file"].read_bytes()
    if hashlib.sha256(raw_schema).hexdigest()!=config["schema_file_sha256"]:
        raise ValueError("approved generated schema changed")
    protocol=AppProtocol(json.loads(raw_schema),config.get("permission_mode"))
    protocol.thread_start(paths["workspace"])
    protocol.turn_start("preflight","preflight",paths["workspace"])
    require_verified(authority,"round13_external_launcher",config)
    client=isolated_launcher(paths,environment,protocol)
    try:
        if not isinstance(client,AppServer) or client.protocol is not protocol:
            raise ValueError("actual approved App Server client required")
        actual_process=observe_process(client)
        if not isinstance(actual_process,dict) or actual_process.get("pid")!=client.process.pid or actual_process.get("provider_instance")!=enrollment.get("provider_instance") or actual_process.get("configuration_sha256")!=content_digest(config):
            raise ValueError("actual external process observation not bound")
        observation=dict(actual_process,initialize=client.initialize_observation)
        require_verified(authority,"round12_actual_app_server_instance",{
            "configuration_sha256":content_digest(config),**observation,"enrollment_sha256":content_digest(enrollment)})
        if not isinstance(observation["process_birth_id"],str) or not observation["process_birth_id"]:
            raise ValueError("independently observed process birth identity required")
        if callable(independent_isolation_review):
            # External reviewer may perform approved diagnostics against this
            # already isolated candidate, then return independently approved
            # evidence/index. It must not be a model approval callback.
            review=independent_isolation_review(dict(observation))
            new_authority=review["authority"]
            if not isinstance(new_authority,ReviewAuthority) or new_authority.plan_sha256!=authority.plan_sha256:
                raise ValueError("isolation review changed approved plan")
            require_verified(authority,"round13_isolation_index_transition",{"previous_index":authority.index_sha256,
                "next_index":new_authority.index_sha256,"observation":observation})
            authority=new_authority
            evidence_root,evidence_index,isolation_approval_id=review["root"],review["index"],review["approval_id"]
        result=verify_isolation(config,enrollment,observation=observation,root=evidence_root,index=evidence_index,
                         authority=authority,approval_id=isolation_approval_id)
        admission={"result":result,"observation":observation,"approval_id":isolation_approval_id,
                   "index_sha256":content_digest(evidence_index),"configuration_sha256":content_digest(config)}
        return HostGateway(paths["gateway_db"],enrollment=enrollment,roster=roster,
                           authority=authority,client=client,cwd=paths["workspace"],receipt_key=receipt_key,
                           isolation_admission=admission,append_project_sha256=append_project_sha256)
    except Exception:
        if isinstance(client,AppServer):
            client.close()
        raise

def gateway_authority(independent,gateway):
    """Combine independently approved context with authenticated durable host receipts.
    Never use the gateway MAC to approve deployment, scientific reviews or ACL."""
    def verify(kind,payload):
        if kind in {"round11_actual_provider_receipt","round10_actual_host_reply","round12_worker_receipt"}:
            return gateway.verify_receipt(payload) and independent.verify(kind,payload) is True
        return independent.verify(kind,payload) is True
    return ReviewAuthority(independent.plan_sha256,independent.index_sha256,verify)


def run_enrolled_ua_project(config_path,*,runtime,authority,administrator_sid,role_launches,
                            commissioning_ref=None,current_index_sha256=None,case_id=None):
    """Trusted integration entry: open the actual isolated role gateways and run
    the existing UA production composition.

    role_launches contains host-owned approved enrollment objects, launcher and
    process observers, not caller JSON, arbitrary executable arguments, or
    model-controlled callbacks. All existing isolation checks remain mandatory.
    An absent real ReviewAuthority or external launcher is not a bootstrap grant.
    """
    from contextlib import ExitStack
    import time
    from .pc10_host_primitives import protected
    from .ua_production_host import (run_ua_project, validate_host_configuration, signed_project_authority,
        _peer, _pending_trials, read_local_resource_receipt, verify_local_resource_receipt,
        verify_local_worker_deployment, verify_local_recovery_trust, enrolled_native_adapter_route)
    from .ua_case_cycle import _validate, project_authorized, project_sha256, APPEND_SCHEMA, selected_cases
    from .review_authority import require_permission as require
    from .autonomous_a04_review import KINDS
    from . import shared_guard

    require(runtime.require_a04_gate is True and runtime.tool_role=="operator",
            "existing strict enrolled host required")
    path=protected(config_path,administrator_sid)
    protected(path.parent,administrator_sid)
    raw=path.read_bytes()
    config=json.loads(raw)
    validate_host_configuration(config)
    resource=read_local_resource_receipt(config,administrator_sid,runtime.resource_id,protect=protected)
    if authority is None:
        require(commissioning_ref is not None,"actual signed live verifier commissioning required")
        from .ua_live_authority import open_live_authority
        authority=open_live_authority(config,resource,administrator_sid,commissioning_ref,
            index_sha256=current_index_sha256,protect=protected)
    require(isinstance(authority,ReviewAuthority),"existing independent authority required")
    require_verified(authority,"ua_production_host_configuration",config)
    if commissioning_ref is not None:
        from .ua_commissioning_authority import open_commissioned_authority
        authority=open_commissioned_authority(config,resource,authority,administrator_sid,
                                               commissioning_ref,protect=protected)
    c=shared_guard.coordinator(runtime,required=True)
    verify_local_resource_receipt(config,resource,authority,administrator_sid,c.roots(),protect=protected)
    # Verify the real signed v2 grant before opening provider services.
    project_authority=signed_project_authority(config,authority,administrator_sid,c.roots(),protect=protected)
    require(project_authorized(project_authority,config["project"]),"trusted UA project verification rejected")
    require(config["project"]["resource_id"]==c.resource_id
            and config["project"]["plan_sha256"]==authority.plan_sha256
            and type(config["project"]["expires_ns"]) is int
            and time.time_ns()<config["project"]["expires_ns"]
            and not any(path.is_relative_to(root) for root in c.roots()),
            "original resource/private host configuration required")
    # Reject wrong resource-side deployment or trust before any reviewer process.
    # The native composition rechecks these same helpers after gateway startup.
    _,registry=verify_local_worker_deployment(config,administrator_sid,c.roots())
    verify_local_recovery_trust(config,runtime,project_authority,administrator_sid,c)
    cases=selected_cases(config["project"],case_id)
    require(isinstance(cases,list) and cases and isinstance(cases[0],dict)
            and isinstance(cases[0].get("trials"),list) and cases[0]["trials"]
            and isinstance(cases[0]["trials"][0],dict)
            and isinstance(cases[0]["trials"][0].get("scope"),dict),
            "original project trial inventory required")
    peer=_peer(cases[0]["trials"][0]["scope"],registry,administrator_sid)
    _validate(config["project"],project_authority,c,time.time_ns(),protected,peer["os_identity"],case_id=case_id)
    pending=_pending_trials(config["project"],c,case_id=case_id)
    if not pending:
        # Existing claims are consumed or held by the native composition.
        # Never reopen a provider or dispatch a review merely to read them.
        require(protected(path,administrator_sid).read_bytes()==raw,
                "approved host configuration changed during original claim lookup")
        return run_ua_project(path,runtime=runtime,authority=authority,
                              administrator_sid=administrator_sid,gateways={},case_id=case_id)
    # Only claim-free selected trials need an installed strict adapter.
    # Original claims stay on the exact readback path.
    for _,trial in pending:
        enrolled_native_adapter_route(trial["scope"],trial["capability"])
    pending_peer=_peer(pending[0][1]["scope"],registry,administrator_sid)
    require(pending_peer["os_identity"]==peer["os_identity"],
            "original controller owner differs from active writer")
    require(isinstance(role_launches,dict) and set(role_launches)==set(KINDS),
            "two actual independently enrolled role launches required")
    required={"config","enrollment","roster","authority","environment","receipt_key",
              "isolated_launcher","observe_process"}
    optional={"evidence_root","evidence_index","isolation_approval_id","independent_isolation_review"}
    seen=set()
    role_paths=[]
    for role,launch in role_launches.items():
        require(isinstance(launch,dict) and required<=set(launch)<=required|optional,
                "exact existing gateway launch configuration required")
        e=launch["enrollment"]
        g=launch["config"]
        a=launch["authority"]
        require(isinstance(a,ReviewAuthority) and a.plan_sha256==authority.plan_sha256
                and e.get("roles")==[role] and e.get("native_writes") is False
                and e.get("provider_acl")=="READ_ONLY_ENFORCED"
                and g.get("production_access") is False,
                "independent role-specific non-native-write enrollment required")
        for kind,value in (("host",e.get("host_id")),("provider",e.get("provider_instance"))):
            require(isinstance(value,str) and value.strip(),"actual role identity required")
            key=(kind,value)
            require(key not in seen,"role gateways must not share enrollment")
            seen.add(key)
        current=[]
        for kind in ("profile","workspace","gateway_db"):
            value=g.get(kind)
            require(isinstance(value,str) and Path(value).is_absolute(),"actual role path required")
            p=Path(value).resolve()
            require(not any(p==q or p.is_relative_to(q) or q.is_relative_to(p) for q in role_paths)
                    and not any(p.is_relative_to(root) for root in c.roots()),
                    "role gateways must not share or overlap private/native state")
            current.append(p)
        role_paths.extend(current)
        require_verified(authority,"ua_production_role_launch",
                         {"role":role,"project_sha256":project_sha256(config["project"]),
                          "configuration":g,"enrollment":e,"roster":launch["roster"]})
    with ExitStack() as stack:
        gateways={}
        for role in KINDS:
            launch=dict(role_launches[role])
            cfg=launch.pop("config")
            if config["project"]["schema"]==APPEND_SCHEMA:
                launch["append_project_sha256"]=project_sha256(config["project"])
            gateway=open_isolated_gateway(cfg,**launch)
            stack.callback(gateway.client.close)
            gateways[role]=gateway
        # Closing a provider connection is not a claim that its original
        # turn is terminal; the durable original receipts remain authoritative.
        require(protected(path,administrator_sid).read_bytes()==raw,
                "approved host configuration changed during gateway launch")
        return run_ua_project(path,runtime=runtime,authority=authority,
                              administrator_sid=administrator_sid,gateways=gateways,case_id=case_id)

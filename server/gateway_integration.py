"""Trusted operator integration entrypoint for the App Server gateway.

No automatic deployment, login, or production solver. An independent verifier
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
                          observe_process=None,independent_isolation_review=None):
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
                           authority=authority,client=client,cwd=paths["workspace"],receipt_key=receipt_key,isolation_admission=admission)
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

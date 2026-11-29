"""Trusted operator integration entrypoint for the App Server gateway.

No automatic deployment, login, or production solver. An independent verifier
must approve the actual executable, generated protocol schema, isolated profile,
account/network/tool inventory, and private gateway store before launch.
"""
from pathlib import Path
import hashlib
from .codex_app_server import AppServer
from .host_gateway import HostGateway
from .review_authority import content_digest,require_verified,ReviewAuthority

def open_isolated_gateway(config,*,enrollment,roster,authority,environment,receipt_key):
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
    client=AppServer.launch(paths["executable"],profile=paths["profile"],cwd=paths["workspace"],env=environment)
    try:
        require_verified(authority,"round12_actual_app_server_instance",{
            "configuration_sha256":content_digest(config),"pid":client.process.pid,
            "initialize":client.initialize_observation,"enrollment_sha256":content_digest(enrollment)})
        return HostGateway(paths["gateway_db"],enrollment=enrollment,roster=roster,
                           authority=authority,client=client,cwd=paths["workspace"],receipt_key=receipt_key)
    except Exception:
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

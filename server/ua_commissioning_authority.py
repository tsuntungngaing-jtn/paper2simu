"""Consume one independently signed, protected project commissioning receipt.

No issuance, new ledger, private key, or arbitrary callback from JSON. Stable
resource/trust approvals are authenticated by the original project trust;
all live observations, vetoes, dynamic candidates, provider receipts, clock
events, and historical recovery remain with the existing independent authority.
"""
import socket
import time

from cryptography.exceptions import InvalidSignature
from .historical_evidence import _signer
from .native_first import digest
from .pc10_host_primitives import canonical, protected, read_ref
from .review_authority import ReviewAuthority, content_digest, require_permission as require
from .ua_case_cycle import APPEND_SCHEMA, project_grant, project_sha256


KINDS=frozenset({"ua_project_grant_trust_enrollment","ua_original_resource_receipt",
                 "ua_original_recovery_trust","ua_project_resource_scope"})


def commissioning_statement(config,administrator_sid,live_authority=None):
    """One exact commissioning statement for both original and delegated issuers."""
    project=config["project"]
    refs={k:config[k] for k in ("project_grant_trust","project_grant_receipt","resource_receipt","recovery_trust")}
    if "node_delegation" in config:
        refs["node_delegation"]=config["node_delegation"]
    expected=dict(purpose="UA_PROJECT_COMMISSIONING",host_id=socket.gethostname().casefold(),
        administrator_sid=administrator_sid,resource_id=project["resource_id"],
        plan_sha256=project["plan_sha256"],project_sha256=project_sha256(project),
        source_sha256=config["source_sha256"],worker_python_sha256=config["worker_python_sha256"],
        expires_ns=project["expires_ns"],**refs)
    if live_authority is not None:
        expected["live_authority"]=live_authority
    return expected


def read_commissioning(config,resource,administrator_sid,commissioning_ref,
                       *,protect=protected,now_ns=time.time_ns):
    """Resource-side verifier for fixed approvals, not a general signature oracle.

    The packet references the exact original signed project grant, original
    resource and recovery trust, and approved deployment. It does not bind a
    mutable trial list or current evidence-index digest: the existing signed
    grant/lineage and independent live verifier still check those changes.
    No permission fallback for a rejected/missing fixed approval.
    """
    project=config["project"]
    require(project["schema"]==APPEND_SCHEMA and digest(project["plan_sha256"])
            and resource.get("resource_id")==project["resource_id"]
            and resource.get("host","").casefold()==socket.gethostname().casefold()
            and resource.get("administrator_sid")==administrator_sid
            and resource.get("current_admission",{}).get("schema")=="current-resource-admission/2"
            and resource["current_admission"].get("project_sha256")==project_sha256(project)
            and resource["current_admission"].get("records")==[]
            and digest(config["source_sha256"]) and digest(config["worker_python_sha256"])
            and type(project["expires_ns"]) is int,
            "actual stable project commissioning scope required")
    roots=tuple(canonical(x) for x in resource["roots"])
    def read(ref):
        require(isinstance(ref,dict) and set(ref)=={"path","sha256"} and digest(ref["sha256"]),
                "exact protected commissioning reference required")
        if "node_delegation" in config:
            from .ua_node_delegation import read_project_artifact
            for candidate,purpose in ((config["resource_receipt"],"RESOURCE"),
                                      (config["project_grant_receipt"],"UA_PROJECT_GRANT"),
                                      (commissioning_ref,"UA_PROJECT_COMMISSIONING")):
                if ref==candidate:
                    return read_project_artifact(config,administrator_sid,ref,purpose,
                        roots=roots,protect=protect,now_ns=now_ns)[1]
        p=protect(ref["path"],administrator_sid)
        protect(p.parent,administrator_sid)
        require(p.is_file() and not any(p.is_relative_to(root) for root in roots),
                "commissioning evidence must be outside native writable roots")
        return read_ref(ref,administrator_sid,protect=protect)
    refs={k:config[k] for k in ("project_grant_trust","project_grant_receipt","resource_receipt","recovery_trust")}
    # The existing project grant trust is the only trust anchor; a packet
    # cannot select its own issuer or redefine the resource/project.
    trust=read(refs["project_grant_trust"])
    original_grant=read(refs["project_grant_receipt"])
    original_resource=read(refs["resource_receipt"])
    recovery=read(refs["recovery_trust"])
    packet=read(commissioning_ref)
    host=socket.gethostname().casefold()
    stable_sha=project_sha256(project)
    require(original_resource==resource and isinstance(trust,dict)
            and set(trust)=={"host_id","resource_id","principals"}
            and trust["host_id"]==host and trust["resource_id"]==project["resource_id"]
            and isinstance(original_grant,dict) and isinstance(original_grant.get("statement"),dict)
            and original_grant["statement"].get("purpose")=="UA_PROJECT_GRANT"
            and original_grant["statement"].get("project_sha256")==stable_sha
            and isinstance(recovery,dict) and recovery.get("host_id")==host
            and recovery.get("resource_id")==project["resource_id"],
            "original project commissioning trust or receipts differ")
    # Optional live enrollment and delegation are covered by the SAME
    # statement. Legacy packets retain their exact original shape.
    live=(packet.get("statement",{}).get("live_authority")
          if isinstance(packet,dict) and isinstance(packet.get("statement"),dict) else None)
    expected=commissioning_statement(config,administrator_sid,live)
    node=None
    if "node_delegation" in config:
        from .ua_node_delegation import read_node_delegation, delegated_packet_signers, grant_statement
        node,node_trust,template,_=read_node_delegation(config,administrator_sid,roots,protect=protect,
                                                       now_ns=now_ns,resource=resource)
        require(node_trust==trust,"original node/commissioning trust differs")
        delegated_packet_signers(original_grant,trust,
            grant_statement(config,administrator_sid,original_grant["statement"]["index_sha256"]),node)
    require(isinstance(packet,dict) and set(packet)=={"statement","review","approval"}
            and packet["statement"]==expected and now_ns()<expected["expires_ns"],
            "exact live project commissioning statement required")
    try:
        if node is None:
            reviewer=_signer(packet["review"],"independent_reviewer",trust,expected)
            approver=_signer(packet["approval"],"resource_admin",trust,expected,packet["review"])
        else:
            reviewer,approver=delegated_packet_signers(packet,trust,expected,node)
    except (KeyError,TypeError,ValueError,InvalidSignature) as exc:
        raise PermissionError("actual independent commissioning signatures rejected") from exc
    require(reviewer!=approver and packet["review"]["principal"]!=packet["approval"]["principal"]
            and packet["review"]["signed_at"]<=packet["approval"]["signed_at"],
            "distinct actual commissioning signers and chronology required")
    retained={"project_grant_trust":trust,"project_grant_receipt":original_grant,
              "resource_receipt":original_resource,"recovery_trust":recovery}
    if node is not None:
        refs.update(node_delegation=config["node_delegation"],
                    node_resource_template=node["statement"]["resource_template"])
        retained.update(node_delegation=node,node_resource_template=template)
    return packet,trust,refs,retained,read


def open_commissioned_authority(config,resource,live_authority,administrator_sid,commissioning_ref,
                                *,protect=protected,now_ns=time.time_ns):
    require(isinstance(live_authority,ReviewAuthority) and callable(live_authority.verify)
            and digest(live_authority.plan_sha256) and digest(live_authority.index_sha256)
            and config["project"]["plan_sha256"]==live_authority.plan_sha256,
            "actual independent authority required")
    packet,trust,refs,retained,read=read_commissioning(config,resource,administrator_sid,
        commissioning_ref,protect=protect,now_ns=now_ns)
    project=config["project"];expected=packet["statement"];stable_sha=expected["project_sha256"]
    recovery=retained["recovery_trust"]
    fixed={
        "ua_project_grant_trust_enrollment":dict(project_sha256=stable_sha,
            reference=refs["project_grant_trust"],trust=trust,purpose="UA_PROJECT_GRANT",
            resource_receipt=refs["resource_receipt"]),
        "ua_original_resource_receipt":dict(reference=refs["resource_receipt"],receipt=resource),
        "ua_original_recovery_trust":dict(reference=refs["recovery_trust"],
            resource_receipt=refs["resource_receipt"],trust=recovery),
        "ua_project_resource_scope":dict(project_sha256=stable_sha,project=project_grant(project),
            reference=refs["resource_receipt"],receipt=resource),
    }
    pins={kind:content_digest(payload) for kind,payload in fixed.items()}
    def verify(kind,payload):
        if kind not in KINDS:
            # In particular ua_project_grant_live, independent AI decisions,
            # native clock/terminal and cleanup never inherit a static grant.
            return live_authority.verify(kind,payload) is True
        try:
            return (now_ns()<expected["expires_ns"] and content_digest(payload)==pins[kind]
                    and read(commissioning_ref)==packet
                    and all(read(refs[k])==v for k,v in retained.items()))
        except (OSError,ValueError,TypeError,KeyError):
            return False
    return ReviewAuthority(live_authority.plan_sha256,live_authority.index_sha256,verify)

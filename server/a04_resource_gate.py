"""Resource-side admission for an independently enrolled native write endpoint.

Only the trusted local host constructs this gate and observes the actual peer.
The gate is not an OS sandbox, an issuer, or an MCP tool. A role string in a
request is never enough. Site ACLs must also exclude alternate write paths.
"""
import time
from pathlib import Path
from .review_authority import ReviewAuthority, require_verified, content_digest
from .native_first import ROUTES, digest

WRITE_OPS={"build","solve","replay","checkpoint","stop"}
FIELDS={"resource_id","case_id","operation_id","solver","route","operation","model_sha256",
        "output_root","actor_id","session_id","plan_sha256","expires_ns","endpoint_id"}
PEER={"role","actor_id","session_id","endpoint_id","os_identity","process_id","process_created_ns"}

def require_write(*, scope, authority, observe_peer, now_ns=time.time_ns):
    if not isinstance(authority,ReviewAuthority) or not callable(observe_peer):
        raise PermissionError("trusted endpoint authority and actual peer observer required")
    if not isinstance(scope,dict) or set(scope)!=FIELDS:
        raise PermissionError("exact immutable write scope required")
    if any(not isinstance(scope[k],str) or not scope[k].strip() for k in FIELDS-{"expires_ns"}):
        raise PermissionError("nonempty scoped identity required")
    if (scope["solver"] not in ROUTES or scope["route"] not in ROUTES[scope["solver"]]
            or scope["route"].endswith("_saved_solution") or scope["operation"] not in WRITE_OPS
            or not digest(scope["model_sha256"]) or scope["plan_sha256"]!=authority.plan_sha256
            or not digest(scope["plan_sha256"])):
        raise PermissionError("write route, model or plan mismatch")
    root=Path(scope["output_root"])
    if not root.is_absolute() or root.resolve(strict=True)!=root or not root.is_dir():
        raise PermissionError("canonical enrolled output root required")
    if type(scope["expires_ns"]) is not int or now_ns()>=scope["expires_ns"]:
        raise PermissionError("write grant expired")
    peer=observe_peer()
    if not isinstance(peer,dict) or set(peer)!=PEER or peer["role"]!="A04":
        raise PermissionError("actual A04 peer required")
    if any(peer[k]!=scope[k] for k in ("actor_id","session_id","endpoint_id")):
        raise PermissionError("peer does not match approved scope")
    if (not isinstance(peer["os_identity"],str) or not peer["os_identity"].strip()
            or type(peer["process_id"]) is not int or peer["process_id"]<=0
            or type(peer["process_created_ns"]) is not int or not 0<peer["process_created_ns"]<=now_ns()):
        raise PermissionError("actual OS/process identity required")
    require_verified(authority,"native_a04_endpoint_isolation",{"scope":scope,"peer":peer})
    binding={"scope":scope,"peer":peer}
    require_verified(authority,"native_a04_write_grant",binding)
    if now_ns()>=scope["expires_ns"]:
        raise PermissionError("write grant expired during verification")
    return {"binding_sha256":content_digest(binding),"binding":binding,
            "status":"SCOPED_ENDPOINT_CHECKED","native_execution_authorized":False}

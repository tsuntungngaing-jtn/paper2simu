"""Host-mediated adapter: logical intent IDs are not provider execution IDs.

Only trusted host integration code constructs this object. The two callbacks
must be backed by an enrolled supported provider; no Codex private endpoint,
subagent API, credentials, or execution evidence is invented here.
"""
from dataclasses import dataclass
import json
import math
import time
from .review_authority import content_digest, require_verified
from .readonly_dispatch import READ_ROLES

def _ident(value):
    if not isinstance(value,str) or not value.strip():
        raise ValueError("actual identity required")
    return value

@dataclass(frozen=True)
class EnrolledHost:
    enrollment: dict
    invoke_readonly: object
    lookup_original: object

    @property
    def host_id(self):
        return self.enrollment["host_id"]

def authorize(host,binding,authority,*,now=None,lookup=False):
    if not isinstance(host,EnrolledHost) or not callable(host.invoke_readonly) or not callable(host.lookup_original):
        raise ValueError("enrolled provider adapter required")
    e=host.enrollment
    now=time.time() if now is None else now
    for k in ("host_id","provider_id","provider_instance","deployment_receipt_id","acl_receipt_id"):
        _ident(e.get(k))
    if binding.get("host_id")!=e["host_id"] or binding.get("role") not in READ_ROLES or binding.get("scope") not in {"read_only","independent_review"}:
        raise ValueError("role or host outside enrollment")
    if e.get("native_writes") is not False or e.get("provider_acl")!="READ_ONLY_ENFORCED":
        raise ValueError("provider must enforce read-only scope")
    if not isinstance(e.get("roles"),list) or not set(e["roles"]).issubset(READ_ROLES) or binding["role"] not in e["roles"]:
        raise ValueError("role outside enrolled ACL")
    expiry=e.get("expires_at")
    if type(expiry) not in (float,int) or not math.isfinite(expiry) or now>=expiry:
        raise ValueError("host enrollment expired")
    require_verified(authority,"round11_host_enrollment",e)
    require_verified(authority,"round11_provider_acl",{"enrollment_sha256":content_digest(e),"binding":binding})
    require_verified(authority,"round11_original_lookup_permission" if lookup else "round11_dispatch_permission",
                     {"enrollment_sha256":content_digest(e),"binding":binding})

def validate_reply(host,binding,raw,authority):
    if not isinstance(raw,bytes) or not raw:
        raise ValueError("retained provider receipt bytes required")
    r=json.loads(raw)
    if not isinstance(r,dict) or r.get("host_binding")!=binding:
        raise ValueError("reply not bound to original logical intent")
    actual=r.get("actual_identity")
    if not isinstance(actual,dict) or set(actual)!={"provider_id","provider_instance","worker_id","thread_id","call_id"}:
        raise ValueError("provider actual identities required")
    for v in actual.values():
        _ident(v)
    if actual["provider_id"]!=host.enrollment["provider_id"] or actual["provider_instance"]!=host.enrollment["provider_instance"] or r.get("call_id")!=actual["call_id"]:
        raise ValueError("provider instance or call identity mismatch")
    _ident(r.get("receipt_id"))
    if r.get("enrollment_sha256")!=content_digest(host.enrollment):
        raise ValueError("reply enrollment mismatch")
    require_verified(authority,"round11_actual_provider_receipt",r)
    return r

def request_binding(event,node,host):
    b={k:event[k] for k in ("task_id","node_id","revision_binding","resource_domain",
                            "dispatch_id","worker_id","thread_id","plan_sha256","role","operation_id")}
    b["scope"]=node["operation_scope"]
    b["host_id"]=host.host_id
    if event.get("host_id")!=host.host_id or event.get("host_enrollment_sha256")!=content_digest(host.enrollment):
        raise ValueError("intent not bound to original host enrollment")
    b["host_enrollment_sha256"]=event["host_enrollment_sha256"]
    # Preallocated worker/thread are logical reservation IDs only.
    b["idempotency_key"]=content_digest({k:b[k] for k in ("task_id","plan_sha256","dispatch_id","operation_id","host_id")})
    return b

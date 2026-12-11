"""Bounded standing-node delegation for the existing strict project grants.

A real administrator and independent reviewer initially sign the retained
node capability. A separately enrolled delegate key may then countersign
an independently reviewed project within that capability. It is not an
administrator key, cannot self-review, and cannot authorize a native call.
All artifacts are consumed by the existing strict resource/project authority.
No automatic key generation, elevation, registration, or ledger creation.
"""
import base64
import json
import os
from pathlib import Path
import socket
import time

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat
from .historical_evidence import _signer, canonical
from .a04_windows_peer import local_process_identity
from .a04_signed_build import SID
from .native_first import digest
from .pc10_host_primitives import canonical as canonical_path, protected, read_ref
from .review_authority import require_permission as require
from .ua_case_cycle import APPEND_SCHEMA, project_grant, project_sha256

NODE_FIELDS={"purpose","host_id","resource_id","administrator_sid","trust_sha256",
             "delegate_principal","delegate_sid","not_before_ns","expires_ns",
             "plan_sha256s","routes","controller_root","max_cases","allow_first",
             "resource_template","recovery_trust"}
NODE_ADMISSION="current-resource-admission/node/1"


def _coordinator_roots(roots):
    # Coordinator stores os.path.normcase(resolve()) (Windows lowercases).
    # Reconstruct its exact filesystem spelling before applying the existing
    # strict canonical/reparse guard. Signed template paths still go through
    # canonical_path unchanged. Never accept a different resolved directory.
    result=[]
    for root in roots:
        p=Path(root)
        require(p.is_absolute(),"absolute original Coordinator root required")
        resolved=p.resolve(strict=True)
        require(resolved==p,"original Coordinator root aliases another directory")
        result.append(canonical_path(resolved))
    return tuple(result)


def _private_ref(ref,sid,roots,protect):
    require(isinstance(ref,dict) and set(ref)=={"path","sha256"} and digest(ref["sha256"]),
            "exact retained node reference required")
    p=protect(ref["path"],sid)
    protect(p.parent,sid)
    require(not any(p.is_relative_to(root) for root in roots),
            "node authority outside native writable roots required")
    return read_ref(ref,sid,protect=protect)


def _dual(packet,trust,expected,approval_role,principal=None):
    require(isinstance(packet,dict) and set(packet)=={"statement","review","approval"}
            and packet["statement"]==expected,"exact signed authorization statement required")
    try:
        reviewer=_signer(packet["review"],"independent_reviewer",trust,expected)
        approver=_signer(packet["approval"],approval_role,trust,expected,packet["review"])
    except (KeyError,TypeError,ValueError,InvalidSignature) as exc:
        raise PermissionError("actual independent authorization signatures rejected") from exc
    require(reviewer!=approver and packet["review"]["principal"]!=packet["approval"]["principal"]
            and packet["review"]["signed_at"]<=packet["approval"]["signed_at"]
            and (principal is None or packet["approval"]["principal"]==principal),
            "distinct enrolled authorization signers and chronology required")
    return reviewer,approver


def read_node_delegation(config,administrator_sid,roots,*,protect=protected,now_ns=time.time_ns,
                         resource=None):
    """Authenticate the original standing capability and bound the actual project.

    The capability is not selected by a native request. The same protected
    project trust and explicit signed node reference are retained by both
    issuer and consumers. Scope includes explicit approved plan digests,
    routes, controller root, deadline and per-project case count.
    """
    roots=_coordinator_roots(roots)
    project=config["project"]
    require(project["schema"]==APPEND_SCHEMA,"delegation requires strict appendable project")
    trust=_private_ref(config["project_grant_trust"],administrator_sid,roots,protect)
    packet=_private_ref(config["node_delegation"],administrator_sid,roots,protect)
    statement=packet["statement"]
    host=socket.gethostname().casefold()
    require(isinstance(trust,dict) and set(trust)=={"host_id","resource_id","principals"}
            and trust["host_id"]==host and trust["resource_id"]==project["resource_id"]
            and isinstance(statement,dict) and set(statement) in (NODE_FIELDS,NODE_FIELDS|{"publication_root"})
            and statement["purpose"]=="UA_NODE_DELEGATION"
            and statement["host_id"]==host and statement["resource_id"]==project["resource_id"]
            and statement["administrator_sid"]==administrator_sid
            and statement["trust_sha256"]==config["project_grant_trust"]["sha256"]
            and type(statement["not_before_ns"]) is int and type(statement["expires_ns"]) is int
            and type(project["expires_ns"]) is int
            and 0<statement["not_before_ns"]<=now_ns()<project["expires_ns"]<=statement["expires_ns"],
            "actual current local node delegation required")
    reviewer,admin=_dual(packet,trust,statement,"resource_admin")
    entry=trust["principals"].get(statement["delegate_principal"])
    require(isinstance(entry,dict) and set(entry)=={"role","public_key"}
            and entry["role"]=="node_delegate"
            and isinstance(statement["delegate_sid"],str) and SID.fullmatch(statement["delegate_sid"])
            and statement["delegate_sid"]!=administrator_sid,
            "actual separately enrolled delegate required")
    delegate_key=base64.b64decode(entry["public_key"],validate=True)
    require(len(delegate_key)==32 and delegate_key not in {reviewer,admin},
            "delegate must not possess either root approval identity")
    plans=statement["plan_sha256s"]; routes=statement["routes"]
    require(isinstance(plans,list) and bool(plans) and all(digest(x) for x in plans)
            and len(plans)==len(set(plans)) and project["plan_sha256"] in plans
            and isinstance(routes,list) and bool(routes)
            and all(isinstance(x,str) and x for x in routes) and len(routes)==len(set(routes))
            and type(statement["max_cases"]) is int and statement["max_cases"]>0
            and type(statement["allow_first"]) is bool
            and isinstance(project["cases"],list) and 0<len(project["cases"])<=statement["max_cases"]
            and project["controller_root"]==statement["controller_root"]
            and config["recovery_trust"]==statement["recovery_trust"],
            "project outside original node delegation scope")
    controller=canonical_path(statement["controller_root"])
    require(controller.is_dir() and not any(controller.is_relative_to(root) for root in roots),
            "original private delegated controller root required")
    registry=protect(config["a04_registry"],administrator_sid)
    protect(registry.parent,administrator_sid)
    require(not any(registry.is_relative_to(root) for root in roots),
            "original protected writer registry required")
    rows=json.loads(registry.read_bytes())
    require(isinstance(rows,list) and bool(rows) and all(isinstance(row,dict)
            and row.get("role")=="A04" and isinstance(row.get("sid"),str) for row in rows)
            and all(row["sid"]!=statement["delegate_sid"] for row in rows),
            "delegate must not share the original native writer identity")
    for case in project["cases"]:
        spec=case["spec"]
        require(spec.get("execution_profile")=="STRICT_MULTI_AGENT"
                and spec.get("review_requirement")=="INDEPENDENT_REQUIRED"
                and spec.get("interaction_mode")=="AI_ONLY"
                and ("clock_origin" not in case or
                     (case["clock_origin"]=="FIRST" and statement["allow_first"]))
                and case["candidate_scope"]["native_scope"]["route"] in routes,
                "delegation cannot change strict scientific contract or FIRST scope")
        for trial in case["trials"]:
            s=trial["scope"]
            require(s["route"] in routes and s["plan_sha256"]==project["plan_sha256"]
                    and s["resource_id"]==project["resource_id"]
                    and canonical_path(s["output_root"]) in roots,
                    "trial outside original delegated resource scope")
    # The physical allocation, license and exclusion evidence originate in
    # the actual administrator's signed template, never the incoming project.
    template=_private_ref(statement["resource_template"],administrator_sid,roots,protect)
    _private_ref(statement["recovery_trust"],administrator_sid,roots,protect)
    admission=template["current_admission"]
    require(template["resource_id"]==project["resource_id"]
            and template["host"].casefold()==host
            and template["administrator_sid"]==administrator_sid
            and template["disposition"]=="EXCLUSIVE_ADMITTED"
            and {canonical_path(x) for x in template["roots"]}==set(roots)
            and isinstance(template["observations"],list) and bool(template["observations"])
            and isinstance(admission,dict) and set(admission)=={
                "schema","epoch_id","resource_id","host","roots","license_type",
                "license_evidence","coverage_evidence","excluded_entries","records"}
            and admission["schema"]==NODE_ADMISSION and admission["records"]==[]
            and admission["resource_id"]==project["resource_id"]
            and admission["host"].casefold()==host
            and {canonical_path(x) for x in admission["roots"]}==set(roots),
            "actual original standing resource template required")
    derived=dict(template,current_admission=dict(admission,
                 schema="current-resource-admission/2",project_sha256=project_sha256(project)))
    if "publication_root" in statement:
        publication=protect(statement["publication_root"],statement["delegate_sid"])
        protect(publication.parent,administrator_sid)
        require(publication.is_dir()
                and not any(publication.is_relative_to(root) or root.is_relative_to(publication)
                            for root in (*roots,controller))
                and not any(Path(ref["path"]).is_relative_to(publication) for ref in
                            (config["node_delegation"],config["project_grant_trust"],
                             statement["resource_template"],statement["recovery_trust"]))
                and not registry.is_relative_to(publication),
                "signed delegate publication root must be separate from authority and native state")
    if resource is not None:
        require(resource==derived,"derived project resource receipt differs from original delegation")
    return packet,trust,template,derived


def _project_publication_target(root,config,administrator_sid,purpose,node,trust,protect):
    """Keep original grant/resource and additive signed deployment receipts.

    Technical version changes do not change the original project grant.
    Authenticate the original commissioning before selecting an additive
    source/interpreter slot. Downgrade selects original bytes. Existing
    consumers still check the exact current live enrollment.
    """
    from .review_authority import content_digest
    from .ua_commissioning_authority import commissioning_statement
    base=root/(project_sha256(config["project"])+"-"+purpose.lower()+".json")
    if purpose!="UA_PROJECT_COMMISSIONING":
        return base
    sid=node["statement"]["delegate_sid"]
    pins={k:config[k] for k in ("source_sha256","worker_python_sha256")}
    require(all(digest(x) for x in pins.values()),"exact deployment fingerprints required")
    variant=root/(base.stem+"-"+content_digest(pins)+".json")
    backup=root/".original-publications"/base.name
    def validate_original(actual):
        require(isinstance(actual,dict) and set(actual)=={"statement","review","approval"}
                and isinstance(actual["statement"],dict) and set(pins)<=set(actual["statement"]),
                "invalid original deployment commissioning receipt")
        statement=actual["statement"]
        original_pins={k:statement[k] for k in pins}
        require(all(digest(x) for x in original_pins.values()),
                "original commissioning deployment fingerprints required")
        expected=commissioning_statement(dict(config,**original_pins),administrator_sid,
                                         statement.get("live_authority"))
        delegated_packet_signers(actual,trust,expected,node)
        return True
    if backup.parent.exists():
        protect(backup.parent,sid)
    original=_read_original_publication(base,backup,validate_original,sid,protect)
    if original is None:
        require(not any(root.glob(base.stem+"-*.json"))
                and not any(backup.parent.glob(base.stem+"-*.json")),
                "original deployment commissioning unavailable; reconcile")
        return base
    if all(original["statement"][k]==v for k,v in pins.items()):
        return base
    return variant


def read_project_artifact(config,administrator_sid,ref,purpose,*,roots=None,protect=protected,
                          now_ns=time.time_ns):
    """Load an exact protected reference from the signed publication lane.

    Administrator-held legacy artifacts keep their original ACL. New delegated
    artifacts may be written by the enrolled delegate only in the explicitly
    signed project-addressed namespace. This loader does not confer permission:
    grant/commissioning consumers still verify signatures and full scope, and
    RESOURCE must exactly equal the original administrator template derivation.
    """
    require(purpose in {"RESOURCE","UA_PROJECT_GRANT","UA_PROJECT_COMMISSIONING"},
            "exact project artifact purpose required")
    if "node_delegation" not in config:
        path=protect(ref["path"],administrator_sid)
        protect(path.parent,administrator_sid)
        return path,read_ref(ref,administrator_sid,protect=protect)
    if roots is None:
        # Before opening the Coordinator, find only the original pinned
        # administrator-held resource template. Its roots are checked again
        # against the actual Coordinator at the existing consumption boundary.
        packet=_private_ref(config["node_delegation"],administrator_sid,(),protect)
        template=_private_ref(packet["statement"]["resource_template"],administrator_sid,(),protect)
        roots=template["roots"]
    roots=_coordinator_roots(roots)
    node,trust,_,derived=read_node_delegation(config,administrator_sid,roots,protect=protect,now_ns=now_ns)
    statement=node["statement"]
    if "publication_root" in statement:
        sid=statement["delegate_sid"]
        root=protect(statement["publication_root"],sid)
        expected=_project_publication_target(root,config,administrator_sid,purpose,node,trust,protect)
        require(Path(ref["path"])==expected and str(ref["path"])==str(expected),
                "artifact outside exact signed delegate publication slot")
    else:
        sid=administrator_sid
    path=protect(ref["path"],sid)
    value=_private_ref(ref,sid,roots,protect)
    if purpose=="RESOURCE":
        require(value==derived,"derived project resource receipt differs from original delegation")
    return path,value


def grant_statement(config,administrator_sid,index_sha256):
    grant=project_grant(config["project"])
    expected=dict(purpose="UA_PROJECT_GRANT",host_id=socket.gethostname().casefold(),
        resource_id=grant["resource_id"],administrator_sid=administrator_sid,
        plan_sha256=grant["plan_sha256"],index_sha256=index_sha256,
        project_sha256=project_sha256(config["project"]),project=grant,
        trust_sha256=config["project_grant_trust"]["sha256"])
    if "node_delegation" in config:
        expected["node_delegation"]=config["node_delegation"]
    return expected


def delegated_packet_signers(packet,trust,expected,node):
    """Use the existing signature format, but not the original admin's role."""
    return _dual(packet,trust,expected,"node_delegate",node["statement"]["delegate_principal"])


def _delegate_identity(node,trust,private_key):
    n=node["statement"];principal=n["delegate_principal"]
    identity=local_process_identity(os.getpid())
    require(identity["sid"]==n["delegate_sid"] and isinstance(private_key,Ed25519PrivateKey)
            and private_key.public_key().public_bytes(Encoding.Raw,PublicFormat.Raw)==
                base64.b64decode(trust["principals"][principal]["public_key"],validate=True),
            "actual enrolled delegate service identity and signing key required")
    return identity


def reviewable_delegated_statement(config,administrator_sid,roots,*,purpose,index_sha256,
                                   live_authority=None,protect=protected,now_ns=time.time_ns):
    """Original deterministic statement builder for BOTH independent reviewer
    and resource delegate. This authenticates scope, not a scientific decision.
    """
    require(digest(index_sha256),"exact current evidence index required")
    roots=_coordinator_roots(roots)
    _,resource=read_project_artifact(config,administrator_sid,config["resource_receipt"],"RESOURCE",
                                     roots=roots,protect=protect,now_ns=now_ns)
    node,trust,_,_=read_node_delegation(config,administrator_sid,roots,protect=protect,
                                      now_ns=now_ns,resource=resource)
    if purpose=="UA_PROJECT_GRANT":
        require(live_authority is None,"project grant does not select a live verifier")
        statement=grant_statement(config,administrator_sid,index_sha256)
    elif purpose=="UA_PROJECT_COMMISSIONING":
        from .ua_commissioning_authority import commissioning_statement
        from .ua_live_authority import validate_enrollment
        _,grant=read_project_artifact(config,administrator_sid,config["project_grant_receipt"],
                                      "UA_PROJECT_GRANT",roots=roots,protect=protect,now_ns=now_ns)
        delegated_packet_signers(grant,trust,grant_statement(config,administrator_sid,index_sha256),node)
        validate_enrollment(live_authority,trust,administrator_sid)
        registry=protect(config["a04_registry"],administrator_sid)
        protect(registry.parent,administrator_sid)
        writers={row["sid"] for row in json.loads(registry.read_bytes())}
        require(live_authority["server_identity"]["sid"] not in
                    writers|{node["statement"]["delegate_sid"],administrator_sid},
                "delegate, writer and independent live evaluator must be separate")
        statement=commissioning_statement(config,administrator_sid,live_authority)
    else:
        raise PermissionError("unsupported delegated packet purpose")
    return node,trust,statement


def issue_delegated_packet(config,administrator_sid,roots,*,purpose,index_sha256,
                           review,private_key,live_authority=None,protect=protected,now_ns=time.time_ns):
    """Resource delegate service-side producer, with a real independent review.

    Return the original project grant or commissioning packet for protected
    publication by the enrolled service. A trusted caller first obtains the
    exact statement for independent review. It cannot pass an arbitrary
    statement, signer callback, or a self-issued authority. The same packet
    validation is used by the existing consuming path. No credentials stored.
    """
    require(digest(index_sha256),"exact current evidence index required")
    config=json.loads(canonical(config))
    review=json.loads(canonical(review))
    live_authority=json.loads(canonical(live_authority))
    roots=_coordinator_roots(roots)
    node,trust,statement=reviewable_delegated_statement(config,administrator_sid,roots,
        purpose=purpose,index_sha256=index_sha256,live_authority=live_authority,
        protect=protect,now_ns=now_ns)
    n=node["statement"];principal=n["delegate_principal"]
    identity=_delegate_identity(node,trust,private_key)
    # The independent project reviewer signs the exact intended statement
    # BEFORE the resource-side delegate countersigns it.
    try:
        _signer(review,"independent_reviewer",trust,statement)
    except (KeyError,TypeError,ValueError,InvalidSignature) as exc:
        raise PermissionError("actual independent project review required") from exc
    at=time.time()
    body=dict(protocol="paper2simu-reconciliation-v1",role="node_delegate",statement=statement,
              principal=principal,signed_at=at,review=review)
    approval=dict(principal=principal,signed_at=at,
                  signature=base64.b64encode(private_key.sign(canonical(body))).decode())
    packet=dict(statement=statement,review=review,approval=approval)
    delegated_packet_signers(packet,trust,statement,node)
    current=reviewable_delegated_statement(config,administrator_sid,roots,
        purpose=purpose,index_sha256=index_sha256,live_authority=live_authority,
        protect=protect,now_ns=now_ns)
    require(current==(node,trust,statement) and local_process_identity(os.getpid())==identity,
            "original node delegation or delegate identity changed during issuance")
    return packet


# A one-shot service entry, suitable for an already authorized local task
# runner. It publishes existing consumer artifacts; it neither installs a
# service nor changes ACLs. Startup configuration is independently pinned.
SERVICE_SCHEMA="ua-node-delegate-service/1"
REQUEST_SCHEMA="ua-node-delegate-request/1"
SERVICE_FIELDS={"schema","administrator_sid","node_delegation","project_grant_trust",
                "recovery_trust","roots","key_path","publication_root","source_sha256"}
REQUEST_FIELDS={"schema","host_config","purpose","index_sha256","review","live_authority"}
PURPOSES={"RESOURCE","UA_PROJECT_GRANT","UA_PROJECT_COMMISSIONING"}


def _publish_original(target,value,validate,administrator_sid,protect):
    """Atomic no-replace publication and validated replay, no new ledger.

    The actual service must already have legal write access to the protected
    directory. A conflicting file is never deleted, replaced or treated as
    an authorization. A lost response can read the same valid original.
    """
    import hashlib
    import tempfile
    root=protect(target.parent,administrator_sid)
    require(root==target.parent and root.is_dir(),"original publication root required")
    def existing():
        p=protect(target,administrator_sid)
        raw=p.read_bytes()
        actual=json.loads(raw)
        require(validate(actual) is True,"conflicting original delegated artifact")
        return dict(path=str(p),sha256=hashlib.sha256(raw).hexdigest())
    if os.path.lexists(target):
        return existing()
    require(value is not None,"previously observed original publication disappeared; reconcile")
    fd,name=tempfile.mkstemp(prefix=".ua-delegate-",suffix=".tmp",dir=root)
    stage=Path(name)
    try:
        with os.fdopen(fd,"wb") as stream:
            stream.write(canonical(value));stream.flush();os.fsync(stream.fileno())
        protect(stage,administrator_sid)
        try:
            if os.name=="nt":
                os.rename(stage,target)
            else:
                os.link(stage,target)
                stage.unlink()
        except FileExistsError:
            # Another issuance may already have won. Validate that exact
            # immutable original rather than replacing it.
            pass
        return existing()
    finally:
        if stage.exists():
            stage.unlink()


def _original_publication_archive(target,sid,protect):
    """A byte-for-byte retained original, in the existing signer's private lane."""
    root=protect(target.parent,sid)
    require(root.is_dir() and root==target.parent,"original private publication root required")
    archive=root/".original-publications"
    if not os.path.lexists(archive):
        try:
            archive.mkdir()
        except FileExistsError:
            pass
    require(protect(archive,sid)==archive and archive.is_dir(),"private original publication archive required")
    return archive/target.name


def _read_original_publication(target,archive,validate,sid,protect):
    found=[]
    for path in (target,archive):
        if os.path.lexists(path):
            raw=protect(path,sid).read_bytes()
            value=json.loads(raw)
            require(canonical(value)==raw and validate(value) is True,
                    "original signed publication bytes or scope differs")
            found.append((raw,value))
    require(not found or all(raw==found[0][0] for raw,_ in found),
            "conflicting retained original signed publications")
    return None if not found else found[0][1]


def _publish_recoverable_original(target,archive,value,validate,sid,protect):
    """Commit the original bytes before publishing the consumer-facing name.
    Recovery of either surviving copy never calls a signer or changes a hash.
    Concurrent original issuance selects the retained winner, not new evidence.
    """
    from .pc10_host_primitives import sha_file
    retained=_read_original_publication(target,archive,validate,sid,protect)
    if retained is not None:
        value=retained
    require(value is not None,"original signed publication unavailable; reconcile")
    ref=_publish_original(archive,value,validate,sid,protect)
    retained=read_ref(ref,sid,protect=protect)
    ref2=_publish_original(target,retained,
        lambda actual:validate(actual) is True and canonical(actual)==canonical(retained),sid,protect)
    require(ref2["sha256"]==ref["sha256"]==sha_file(protect(archive,sid)),
            "original publication copy differs")
    return ref2


def publish_immutable_request(root,value,administrator_sid,*,protect=protected):
    """Publish an exact content-addressed request using the existing atomic lane."""
    import hashlib
    root=protect(root,administrator_sid);protect(root.parent,administrator_sid)
    require(root.is_dir(),"original private request root required")
    key=hashlib.sha256(canonical(value)).hexdigest()
    ref=_publish_original(root/(key+".json"),value,
        lambda actual:canonical(actual)==canonical(value),administrator_sid,protect)
    require(ref["sha256"]==key,"original immutable request bytes differ")
    return ref


def _delegate_startup(service_ref,administrator_sid,protect):
    from .pc10_host_primitives import source_digest
    startup=read_ref(service_ref,administrator_sid,protect=protect)
    require(isinstance(startup,dict) and set(startup) in (SERVICE_FIELDS,SERVICE_FIELDS|{"request_root"})
            and startup["schema"]==SERVICE_SCHEMA
            and startup["administrator_sid"]==administrator_sid
            and startup["source_sha256"]==source_digest(),
            "original enrolled node delegate deployment required")
    roots=_coordinator_roots(startup["roots"])
    require(_private_ref(service_ref,administrator_sid,roots,protect)==startup,
            "original delegate startup changed")
    return startup,roots


def _delegate_request_root(startup,administrator_sid,roots,protect):
    require("request_root" in startup,"no original enrolled delegate request inbox")
    root=protect(startup["request_root"],administrator_sid)
    protect(root.parent,administrator_sid)
    others=[*roots,Path(startup["publication_root"]),Path(startup["key_path"]).parent]
    require(root.is_dir() and all(not root.is_relative_to(p) and not p.is_relative_to(root) for p in others)
            and all(not Path(startup[name]["path"]).is_relative_to(root)
                    for name in ("node_delegation","project_grant_trust","recovery_trust")),
            "delegate inbox must be separate from native, publication and trust state")
    return root


def run_delegate_request(service_ref,request_ref,administrator_sid,*,protect=protected,
                         now_ns=time.time_ns):
    """Run an actual enrolled delegate request using retained protected inputs.

    The startup pin fixes trust, capability, key, output directory and loaded
    deployment. A request cannot choose a signer, command or output path.
    Existing approved resource, grant and commissioning consumers take the
    published references; no native execution is authorized by this entry.
    """
    from .ua_production_host import validate_host_configuration
    startup,roots=_delegate_startup(service_ref,administrator_sid,protect)
    if "request_root" in startup:
        inbox=_delegate_request_root(startup,administrator_sid,roots,protect)
        require(isinstance(request_ref,dict) and digest(request_ref.get("sha256"))
                and request_ref.get("path")==str(inbox/(request_ref["sha256"]+".json")),
                "exact immutable original delegate inbox request required")
    request=_private_ref(request_ref,administrator_sid,roots,protect)
    require(isinstance(request,dict) and set(request) in (REQUEST_FIELDS,REQUEST_FIELDS|{"review_bootstrap"})
            and request["schema"]==REQUEST_SCHEMA and request["purpose"] in PURPOSES
            and digest(request["index_sha256"]),"exact delegated task request required")
    config=_private_ref(request["host_config"],administrator_sid,roots,protect)
    validate_host_configuration(config)
    require(config["source_sha256"]==startup["source_sha256"]
            and all(config[k]==startup[k] for k in
                    ("node_delegation","project_grant_trust","recovery_trust")),
            "task cannot select a different node delegation or deployment")
    node,trust,_,resource=read_node_delegation(config,administrator_sid,roots,
                                                protect=protect,now_ns=now_ns)
    sid=node["statement"]["delegate_sid"]
    require(local_process_identity(os.getpid())["sid"]==sid,
            "actual enrolled delegate service identity required")
    key_path=protect(startup["key_path"],sid,secret=True)
    protect(key_path.parent,sid)
    require(node["statement"].get("publication_root")==startup["publication_root"],
            "actual signed delegate publication root required")
    root=protect(startup["publication_root"],sid)
    require(root.is_dir() and all(not p.is_relative_to(r) for p in (key_path,root) for r in roots)
            and not key_path.is_relative_to(root) and not root.is_relative_to(key_path.parent),
            "separate private delegate key and publication root required")
    key=Ed25519PrivateKey.from_private_bytes(key_path.read_bytes())
    identity=_delegate_identity(node,trust,key)
    purpose=request["purpose"]
    project_digest=project_sha256(config["project"])
    target=_project_publication_target(root,config,administrator_sid,purpose,node,trust,protect)
    archive=_original_publication_archive(target,sid,protect)
    if purpose=="RESOURCE":
        require(request["review"] is None and request["live_authority"] is None
                and "review_bootstrap" not in request,
                "resource derivation is not a review or project grant")
        value=resource
        validate=lambda actual: canonical(actual)==canonical(resource)
    else:
        # A missing review reference is a restore-only request. Both original
        # signatures and exact current scope must be authenticated; it can
        # never produce a new grant or ask the scientific provider again.
        restore_only=request["review"] is None
        if restore_only:
            require("review_bootstrap" not in request,"restore cannot select another bootstrap")
            review=None
        elif "review_bootstrap" in request:
            from .ua_gateway_bootstrap import read_project_review_artifact
            review=read_project_review_artifact(request["host_config"],request["review_bootstrap"],
                request["review"],administrator_sid,roots,purpose=purpose,index_sha256=request["index_sha256"],
                live_authority=request["live_authority"],protect=protect,now_ns=now_ns)
        else:
            review=_private_ref(request["review"],administrator_sid,roots,protect)
        _,_,statement=reviewable_delegated_statement(config,administrator_sid,roots,purpose=purpose,
            index_sha256=request["index_sha256"],live_authority=request["live_authority"],
            protect=protect,now_ns=now_ns)
        def validate(actual):
            delegated_packet_signers(actual,trust,statement,node)
            return restore_only or canonical(actual["review"])==canonical(review)
        value=_read_original_publication(target,archive,validate,sid,protect)
        if value is None:
            require(not restore_only,"original signed publication unavailable; reconcile")
            value=issue_delegated_packet(config,administrator_sid,roots,purpose=purpose,
                index_sha256=request["index_sha256"],review=review,private_key=key,
                live_authority=request["live_authority"],protect=protect,now_ns=now_ns)
    def recheck():
        if "review_bootstrap" in request:
            if read_project_review_artifact(request["host_config"],request["review_bootstrap"],request["review"],
                administrator_sid,roots,purpose=purpose,index_sha256=request["index_sha256"],
                live_authority=request["live_authority"],protect=protect,now_ns=now_ns)!=review:
                return False
        elif purpose!="RESOURCE" and not restore_only and _private_ref(request["review"],administrator_sid,roots,protect)!=review:
            return False
        if purpose!="RESOURCE" and restore_only:
            if reviewable_delegated_statement(config,administrator_sid,roots,purpose=purpose,
                    index_sha256=request["index_sha256"],live_authority=request["live_authority"],
                    protect=protect,now_ns=now_ns)!=(node,trust,statement):
                return False
        return (_private_ref(service_ref,administrator_sid,roots,protect)==startup
                and _private_ref(request_ref,administrator_sid,roots,protect)==request
                and _private_ref(request["host_config"],administrator_sid,roots,protect)==config
                and read_node_delegation(config,administrator_sid,roots,protect=protect,
                                         now_ns=now_ns)[0]==node
                and local_process_identity(os.getpid())==identity)
    require(recheck(),"original delegate request changed before publication")
    ref=_publish_recoverable_original(target,archive,value,validate,sid,protect)
    require(recheck(),"original delegate request changed after publication")
    return dict(status="DELEGATED_ARTIFACT_PUBLISHED",purpose=purpose,project_sha256=project_digest,
                reference=ref,native_execution="NOT_RUN")


def advance_project_publication(service_ref,config_ref,administrator_sid,*,purpose,index_sha256,
                                review_bootstrap=None,review_request_root=None,live_authority_ref=None,
                                protect=protected,now_ns=time.time_ns,original_only=False):
    """Produce the next actual existing request, or authenticate its published result.

    The planner supplies the original protected project configuration, not a
    grant or signature. Separate reviewer/delegate services consume the
    requests under their own identities. No synchronous impersonation,
    replacement signing, new queue ledger, native execution or new budget.
    """
    from .ua_production_host import validate_host_configuration
    from .ua_gateway_bootstrap import (_review_lane,read_project_review_artifact,
                                       REVIEW_REQUEST_SCHEMA)
    from .pc10_host_primitives import sha_file
    require(purpose in PURPOSES and digest(index_sha256),"exact original project publication purpose required")
    startup,roots=_delegate_startup(service_ref,administrator_sid,protect)
    inbox=_delegate_request_root(startup,administrator_sid,roots,protect)
    config=_private_ref(config_ref,administrator_sid,roots,protect)
    validate_host_configuration(config)
    require(config["source_sha256"]==startup["source_sha256"]
            and all(config[k]==startup[k] for k in ("node_delegation","project_grant_trust","recovery_trust")),
            "project cannot select another node or deployment")
    node,trust,_,resource=read_node_delegation(config,administrator_sid,roots,
        protect=protect,now_ns=now_ns)
    n=node["statement"];project_id=project_sha256(config["project"])
    root=protect(startup["publication_root"],n["delegate_sid"])
    require(n.get("publication_root")==str(root),"original delegate publication lane differs")
    target=_project_publication_target(root,config,administrator_sid,purpose,node,trust,protect)
    request=dict(schema=REQUEST_SCHEMA,host_config=config_ref,purpose=purpose,index_sha256=index_sha256,
                 review=None,live_authority=None)
    def recheck():
        require(_delegate_startup(service_ref,administrator_sid,protect)[0]==startup
                and _private_ref(config_ref,administrator_sid,roots,protect)==config
                and read_node_delegation(config,administrator_sid,roots,protect=protect,now_ns=now_ns)[0]==node,
                "original project publication inputs changed")
    def result(status,reference):
        recheck()
        return dict(status=status,purpose=purpose,project_sha256=project_id,reference=reference,
                    native_execution="NOT_RUN")
    if original_only:
        require(purpose!="RESOURCE" and review_bootstrap is None and review_request_root is None,
                "original-only lookup cannot issue new work")
    archive=root/".original-publications"/target.name
    # Every caller, including the ordinary publication path, recovers an
    # existing signed decision before consulting the retired review lane.
    has_original=os.path.lexists(target) or os.path.lexists(archive)
    if original_only or (purpose!="RESOURCE" and has_original):
        live=None if live_authority_ref is None else _private_ref(live_authority_ref,administrator_sid,roots,protect)
        _,_,statement=reviewable_delegated_statement(config,administrator_sid,roots,purpose=purpose,
            index_sha256=index_sha256,live_authority=live,protect=protect,now_ns=now_ns)
        sid=n["delegate_sid"]
        if os.path.lexists(archive.parent):
            protect(archive.parent,sid)
        def validate_original(actual):
            delegated_packet_signers(actual,trust,statement,node)
            return True
        original=_read_original_publication(target,archive,validate_original,sid,protect)
        recheck()
        require((live_authority_ref is None or _private_ref(live_authority_ref,administrator_sid,roots,protect)==live)
                and reviewable_delegated_statement(config,administrator_sid,roots,purpose=purpose,
                    index_sha256=index_sha256,live_authority=live,protect=protect,now_ns=now_ns)==(node,trust,statement),
                "original project authorization scope changed")
        if original is None:
            require(original_only and not has_original,"observed original signed publication disappeared; reconcile")
            return None
        if os.path.lexists(target):
            ref=dict(path=str(target),sha256=sha_file(protect(target,sid)))
            _,actual=read_project_artifact(config,administrator_sid,ref,purpose,roots=roots,
                protect=protect,now_ns=now_ns)
            require(actual==original,"original published authorization changed")
            return result("DELEGATED_ARTIFACT_PUBLISHED",ref)
        # Only the original enrolled delegate may restore its original bytes.
        request.update(live_authority=live)
        return result("AWAITING_DELEGATE",publish_immutable_request(inbox,request,administrator_sid,protect=protect))
    if purpose=="RESOURCE":
        require(review_bootstrap is None and live_authority_ref is None,
                "resource derivation has no scientific signature")
    else:
        require(review_bootstrap is not None and review_request_root is not None,
                "actual independent review lane required")
        live=None if live_authority_ref is None else _private_ref(live_authority_ref,administrator_sid,roots,protect)
        _,_,_,proof,statement,review_path=_review_lane(config_ref,review_bootstrap,administrator_sid,
            roots,purpose=purpose,index_sha256=index_sha256,live_authority=live,protect=protect,now_ns=now_ns)
        sid=proof["statement"]["service_sid"]
        if not os.path.lexists(review_path):
            if os.path.lexists(target):
                # Existing grant fixes the exact review. Only restoration of
                # its retained independent bytes is admissible.
                ref=dict(path=str(target),sha256=sha_file(protect(target,n["delegate_sid"])))
                _,original=read_project_artifact(config,administrator_sid,ref,purpose,roots=roots,
                    protect=protect,now_ns=now_ns)
                delegated_packet_signers(original,trust,statement,node)
                backup=review_path.parent/".original-publications"/review_path.name
                require(os.path.lexists(backup)
                        and protect(backup,sid).read_bytes()==canonical(original["review"]),
                        "original published grant lacks its original independent review")
            review_root=protect(review_request_root,administrator_sid)
            require(not any(review_root.is_relative_to(p) or p.is_relative_to(review_root)
                       for p in (*roots,root,Path(config["project"]["controller_root"]),review_path.parent,inbox)),
                    "separate independent review inbox required")
            review_request=dict(schema=REVIEW_REQUEST_SCHEMA,host_config=config_ref,
                bootstrap=review_bootstrap,purpose=purpose,live_authority=live_authority_ref)
            recheck()
            return result("AWAITING_INDEPENDENT_REVIEW",
                publish_immutable_request(review_root,review_request,administrator_sid,protect=protect))
        review_ref=dict(path=str(review_path),sha256=sha_file(protect(review_path,sid)))
        review=read_project_review_artifact(config_ref,review_bootstrap,review_ref,
            administrator_sid,roots,purpose=purpose,index_sha256=index_sha256,live_authority=live,
            protect=protect,now_ns=now_ns)
        request.update(review=review_ref,review_bootstrap=review_bootstrap,live_authority=live)
    if os.path.lexists(target):
        ref=dict(path=str(target),sha256=sha_file(protect(target,n["delegate_sid"])))
        _,actual=read_project_artifact(config,administrator_sid,ref,purpose,roots=roots,
            protect=protect,now_ns=now_ns)
        if purpose=="RESOURCE":
            require(actual==resource,"original resource derivation differs")
        else:
            delegated_packet_signers(actual,trust,statement,node)
            require(actual["review"]==review,"original published independent review differs")
        return result("DELEGATED_ARTIFACT_PUBLISHED",ref)
    recheck()
    return result("AWAITING_DELEGATE",
        publish_immutable_request(inbox,request,administrator_sid,protect=protect))


def scan_delegate_inbox(service_ref,administrator_sid,*,protect=protected,now_ns=time.time_ns):
    """Sweep retained requests, not a new queue DB or grant.
    Invalid individual requests are isolated; global enrollment loss stops.
    """
    startup,roots=_delegate_startup(service_ref,administrator_sid,protect)
    inbox=_delegate_request_root(startup,administrator_sid,roots,protect)
    node=_private_ref(startup["node_delegation"],administrator_sid,roots,protect)
    trust=_private_ref(startup["project_grant_trust"],administrator_sid,roots,protect)
    statement=node["statement"]
    _dual(node,trust,statement,"resource_admin")
    sid=statement["delegate_sid"]
    require(statement["purpose"]=="UA_NODE_DELEGATION"
            and statement["host_id"]==trust["host_id"]==socket.gethostname().casefold()
            and statement["administrator_sid"]==administrator_sid
            and statement["trust_sha256"]==startup["project_grant_trust"]["sha256"]
            and statement["recovery_trust"]==startup["recovery_trust"]
            and statement["publication_root"]==startup["publication_root"]
            and statement["not_before_ns"]<=now_ns()<statement["expires_ns"]
            and local_process_identity(os.getpid())["sid"]==sid,
            "actual current local delegate service enrollment required")
    keypath=protect(startup["key_path"],sid,secret=True)
    protect(keypath.parent,sid)
    identity=_delegate_identity(node,trust,Ed25519PrivateKey.from_private_bytes(keypath.read_bytes()))
    results=[]
    for entry in sorted(inbox.iterdir(),key=lambda p:p.name):
        if entry.suffix!=".json":
            continue
        require(_delegate_startup(service_ref,administrator_sid,protect)[0]==startup
                and _private_ref(startup["node_delegation"],administrator_sid,roots,protect)==node
                and _private_ref(startup["project_grant_trust"],administrator_sid,roots,protect)==trust
                and local_process_identity(os.getpid())==identity
                and now_ns()<statement["expires_ns"],"original delegate service enrollment changed")
        try:
            require(digest(entry.stem),"immutable request digest filename required")
            result=run_delegate_request(service_ref,dict(path=str(entry),sha256=entry.stem),
                administrator_sid,protect=protect,now_ns=now_ns)
            results.append(dict(request=entry.name,**result))
        except EOFError as exc:
            # The original publication/turn may already exist. Leave it for
            # the next normal retained-state readback, not an immediate retry.
            results.append(dict(request=entry.name,status="REQUEST_UNCONFIRMED",
                                error_type=type(exc).__name__,publication="UNKNOWN",
                                native_execution="NOT_RUN"))
        except (OSError,ValueError,KeyError,TypeError,AttributeError,InvalidSignature) as exc:
            results.append(dict(request=entry.name,status="REQUEST_BLOCKED",error_type=type(exc).__name__,
                                native_execution="NOT_RUN"))
    return dict(status="DELEGATE_INBOX_SCANNED",results=results,native_execution="NOT_RUN")


def main():
    import argparse
    parser=argparse.ArgumentParser(description="Publish authorized local node delegate artifacts")
    parser.add_argument("--service",required=True)
    parser.add_argument("--service-sha256",required=True)
    mode=parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--request")
    mode.add_argument("--scan-inbox",action="store_true")
    mode.add_argument("--watch-inbox",action="store_true")
    parser.add_argument("--request-sha256")
    parser.add_argument("--administrator-sid",required=True)
    parser.add_argument("--poll-seconds",type=int,default=10)
    args=parser.parse_args()
    require(os.name=="nt","actual local Windows delegate service required")
    service=dict(path=args.service,sha256=args.service_sha256)
    if args.request:
        require(digest(args.request_sha256),"exact original request SHA-256 required")
        print(json.dumps(run_delegate_request(service,dict(path=args.request,sha256=args.request_sha256),
            args.administrator_sid),ensure_ascii=False),flush=True)
        return
    require(args.request_sha256 is None and 1<=args.poll_seconds<=300,"bounded local inbox polling required")
    while True:
        result=scan_delegate_inbox(service,args.administrator_sid)
        print(json.dumps(result,ensure_ascii=False),flush=True)
        if not args.watch_inbox:
            return
        time.sleep(args.poll_seconds)


if __name__=="__main__":
    main()

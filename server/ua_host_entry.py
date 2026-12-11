"""Installed trusted resource-host entry for an already commissioned UA project.

Consume protected site configuration, actual role services and independent
signed live authority. No account, task, remote listener, privilege, key,
resource ledger or native operation is enrolled by this entry.
"""
import argparse
import hashlib
import json
import os
import socket
from pathlib import Path

from .a04_windows_peer import local_process_identity
from .gateway_integration import run_enrolled_ua_project
from .native_first import digest
from .pc10_host_primitives import canonical,protected,read_ref,sha_file,source_digest
from .review_authority import content_digest,require_permission as require
from .runtime import Runtime
from .ua_live_authority import open_live_authority
from .ua_production_host import validate_host_configuration,read_local_resource_receipt
from .ua_role_service import RoleAppServer,SCHEMA as ROLE_SCHEMA,FIELDS as ROLE_FIELDS,PIN_FIELDS
from .ua_case_cycle import APPEND_SCHEMA

SCHEMA="ua-installed-host/1"
FIELDS={"schema","administrator_sid","host_id","source_sha256","host_config",
        "commissioning","index_sha256","coordination_db","output_root","roles"}
ROLE_ENTRY_FIELDS={"role_config","transport","receipt_key","evidence_root","evidence_index",
                   "isolation_approval_id"}


def _private_bytes(ref,sid,roots):
    require(isinstance(ref,dict) and set(ref)=={"path","sha256"} and digest(ref["sha256"]),
            "exact retained host reference required")
    path=protected(ref["path"],sid)
    protected(path.parent,sid)
    require(path.is_file() and not any(path.is_relative_to(root) for root in roots),
            "original private host reference differs")
    raw=path.read_bytes()
    require(hashlib.sha256(raw).hexdigest()==ref["sha256"],
            "original private host reference differs")
    return path,raw


def _load(ref,sid,roots):
    _,raw=_private_bytes(ref,sid,roots)
    return json.loads(raw)


def _role_launches(entries,config,resource,administrator_sid,state_sid,commissioning,roots,
                   *,config_ref=None,project_authority=None):
    if entries=={}:
        # Existing no-new-work branch verifies original claims without roles.
        return None
    require(isinstance(entries,dict) and set(entries)=={"A05","A07"},
            "two actual separately enrolled role services required")
    result={}
    sids={administrator_sid,state_sid}
    for role,entry in entries.items():
        require(isinstance(entry,dict) and set(entry) in (ROLE_ENTRY_FIELDS,ROLE_ENTRY_FIELDS|{"isolation_bootstrap"}),
                "exact enrolled role transport references required")
        rc=_load(entry["role_config"],administrator_sid,roots)
        pin=entry["transport"]
        require(isinstance(rc,dict) and set(rc)==ROLE_FIELDS and rc["schema"]==ROLE_SCHEMA
                and rc["role"]==role and rc["administrator_sid"]==administrator_sid
                and rc["writer_sid"]==state_sid and rc["role_sid"] not in sids
                and rc["source_sha256"]==config["source_sha256"]
                and isinstance(rc["registry"],dict)
                and rc["registry"].get("path")==config["a04_registry"]
                and rc["endpoint_id"] in {t["scope"]["endpoint_id"]
                    for case in config["project"]["cases"] for t in case["trials"]}
                and isinstance(pin,dict) and set(pin)==PIN_FIELDS
                and pin["role_config_sha256"]==entry["role_config"]["sha256"]
                and pin["pipe"]==rc["pipe"]
                and pin["server_identity"]["sid"]==pin["provider_identity"]["sid"]==rc["role_sid"],
                "original independent role transport/configuration differs")
        sids.add(rc["role_sid"])
        g=dict(rc["gateway_config"],role_transport=pin)
        e=rc["enrollment"];roster=rc["roster"]
        _,key=_private_bytes(entry["receipt_key"],state_sid,roots)
        require(len(key)>=32,"original private Gateway receipt authentication key required")
        index=_load(entry["evidence_index"],administrator_sid,roots)
        evidence_root=protected(entry["evidence_root"],administrator_sid)
        require(evidence_root.is_dir() and not any(evidence_root.is_relative_to(root) for root in roots)
                and isinstance(index,dict) and isinstance(entry["isolation_approval_id"],str)
                and entry["isolation_approval_id"] in index,
                "actual role isolation evidence required")
        if "isolation_bootstrap" in entry:
            from .ua_gateway_bootstrap import open_retained_native_role_authority
            require(config_ref is not None and project_authority is not None,
                    "original commissioned project authority required for native role")
            authority=open_retained_native_role_authority(config_ref,entry,role,administrator_sid,
                roots,project_authority,protect=protected)
        else:
            authority=open_live_authority(config,resource,administrator_sid,commissioning,
                                         index_sha256=content_digest(index),protect=protected)
        # This is the fixed real adapter; configuration cannot supply a
        # Python callback, shell command, credentials or arbitrary RPC.
        def launch(paths,environment,protocol,*,pin=pin,g=g,e=e,roster=roster):
            return RoleAppServer(pin=pin,configuration=g,enrollment=e,roster=roster,protocol=protocol)
        result[role]=dict(config=g,enrollment=e,roster=roster,authority=authority,
            environment={},receipt_key=key,isolated_launcher=launch,
            observe_process=lambda client:client.observation(),evidence_root=evidence_root,
            evidence_index=index,isolation_approval_id=entry["isolation_approval_id"])
    return result


def _windows_host():
    return os.name=="nt"


def _load_installed_binding(manifest_path, manifest_sha256, administrator_sid, expected_execution_host=None):
    """Resolve original protected references on the Agent's own computer.

    No resource, clock, Runtime, reviewer or Worker is opened here.
    A mismatch of current source is technical evidence, not a new grant.
    """
    local = socket.gethostname().casefold()
    require(_windows_host() and (expected_execution_host is None or
            (isinstance(expected_execution_host,str) and expected_execution_host.casefold()==local)),
            "actual expected resource execution host required")
    path=protected(manifest_path,administrator_sid)
    protected(path.parent,administrator_sid)
    raw=path.read_bytes()
    require(digest(manifest_sha256) and hashlib.sha256(raw).hexdigest()==manifest_sha256,
            "original fixed installed-host manifest required")
    m=json.loads(raw)
    require(isinstance(m,dict) and set(m)==FIELDS and m["schema"]==SCHEMA
            and m["administrator_sid"]==administrator_sid and m["host_id"]==local
            and digest(m["source_sha256"]) and digest(m["index_sha256"]),
            "original approved installed-host binding differs")
    output=canonical(m["output_root"])
    config_path,raw=_private_bytes(m["host_config"],administrator_sid,[output])
    config=json.loads(raw)
    validate_host_configuration(config)
    project=config["project"]
    require(project["schema"]==APPEND_SCHEMA and config["source_sha256"]==m["source_sha256"],
            "strict commissioned appendable project required")
    return path,m,output,config_path,config


def _scientific_role_template(config,template_ref,config_root,administrator_sid,roots,service_sid,
                              protect,now_ns):
    from .ua_node_delegation import _private_ref
    from .ua_role_service import SCIENTIFIC_CALLER,ROLE_CONFIG_FIELDS
    from .a04_pipe_host import _pipe
    template=_private_ref(template_ref,administrator_sid,roots,protect)
    role=template["role"];enrollment=template["enrollment"];g=template["gateway_config"]
    require(isinstance(template,dict) and set(template)==ROLE_FIELDS|{"caller_role"}
            and template["schema"]==ROLE_SCHEMA and template["caller_role"]==SCIENTIFIC_CALLER
            and template["administrator_sid"]==administrator_sid
            and template["source_sha256"]==config["source_sha256"]==source_digest()
            and role in {"A05","A07"} and enrollment["roles"]==[role]
            and template["writer_sid"]==service_sid
            and len({administrator_sid,template["role_sid"],template["writer_sid"]})==3
            and template["endpoint_id"] in {t["scope"]["endpoint_id"] for case in config["project"]["cases"]
                                             for t in case["trials"]}
            and set(g)==ROLE_CONFIG_FIELDS and g["mode"]=="ISOLATED_READ_ONLY"
            and g["production_access"] is False and g["enrollment_sha256"]==content_digest(enrollment),
            "original separate scientific role configuration required")
    _pipe(template["pipe"])
    writer_registry=protect(config["a04_registry"],administrator_sid)
    protect(writer_registry.parent,administrator_sid)
    writers={r["sid"] for r in json.loads(writer_registry.read_bytes()) if r.get("role")=="A04"}
    require(writers and not {template["role_sid"],template["writer_sid"]}&writers,
            "scientific role and live service cannot share native writer identity")
    caller_registry=_private_ref(template["registry"],administrator_sid,roots,protect)
    require(isinstance(caller_registry,list) and caller_registry and all(
        row.get("role")==SCIENTIFIC_CALLER and row.get("sid")==template["writer_sid"]
        and row.get("endpoint_id")==template["endpoint_id"] and type(row.get("expires_ns")) is int
        and now_ns()<row["expires_ns"] for row in caller_registry),
        "original live service caller registry required")
    for name in ("executable","schema_file"):
        p=canonical(g[name])
        require(sha_file(p)==g[name+"_sha256"],"original role executable or schema changed")
    workspace=canonical(g["workspace"]);profile=canonical(g["profile"])
    gateway_db=canonical(g["gateway_db"],False)
    root=protect(config_root,administrator_sid);protect(root.parent,administrator_sid)
    require(root.is_dir() and all(not root.is_relative_to(p) and not p.is_relative_to(root)
                    for p in (*roots,workspace,profile,gateway_db))
            and not gateway_db.is_relative_to(workspace) and not gateway_db.is_relative_to(profile),
            "separate private scientific role configuration root required")
    return template,workspace,root


def publish_commissioned_scientific_role(request_ref,administrator_sid,*,protect=protected,now_ns=None):
    """Produce the exact existing role-service configuration for a planned project.
    The protected template fixes its actual enrolled account, executable,
    schema, paths, and caller registry. No caller-defined command or OS grant.
    Independent isolation proof must still bind the resulting live instance.
    """
    import time
    from .ua_node_delegation import _private_ref,_coordinator_roots,publish_immutable_request
    from .ua_commissioning_authority import read_commissioning
    from .ua_scientific_gateway import build_commissioned_scientific_roster
    from .ua_role_service import SCIENTIFIC_CALLER,ROLE_CONFIG_FIELDS
    from .a04_pipe_host import _pipe
    now_ns=time.time_ns if now_ns is None else now_ns
    request=_private_ref(request_ref,administrator_sid,(),protect)
    require(isinstance(request,dict) and set(request)=={
        "schema","host_config","commissioning","project_index","evidence_root","evidence_ids",
        "role_template","role_config_root"} and request["schema"]=="ua-scientific-role-intake/1",
        "exact original scientific role preparation request required")
    config=_private_ref(request["host_config"],administrator_sid,(),protect)
    validate_host_configuration(config)
    resource=read_local_resource_receipt(config,administrator_sid,config["project"]["resource_id"],protect=protect)
    roots=_coordinator_roots(resource["roots"])
    require(_private_ref(request_ref,administrator_sid,roots,protect)==request
            and _private_ref(request["host_config"],administrator_sid,roots,protect)==config,
            "original private role preparation inputs required")
    packet,trust,refs,retained,read=read_commissioning(config,resource,administrator_sid,
        request["commissioning"],protect=protect,now_ns=now_ns)
    live=packet["statement"]["live_authority"]
    template,workspace,root=_scientific_role_template(config,request["role_template"],
        request["role_config_root"],administrator_sid,roots,live["server_identity"]["sid"],protect,now_ns)
    role=template["role"];enrollment=template["enrollment"]
    generated=build_commissioned_scientific_roster(request["host_config"],request["commissioning"],
        administrator_sid,roots,project_index_ref=request["project_index"],evidence_root=request["evidence_root"],
        workspace=workspace,evidence_ids=request["evidence_ids"],enrollment=enrollment,previous=template["roster"],
        protect=protect,now_ns=now_ns)
    role_config=dict(template,roster=generated["roster"])
    require(read(request["commissioning"])==packet and all(read(refs[k])==v for k,v in retained.items())
            and _private_ref(request_ref,administrator_sid,roots,protect)==request
            and _private_ref(request["role_template"],administrator_sid,roots,protect)==template,
            "original scientific role inputs changed during publication")
    ref=publish_immutable_request(root,role_config,administrator_sid,protect=protect)
    return dict(status="SCIENTIFIC_ROLE_CONFIG_PUBLISHED",role=role,role_config=ref,
                project_sha256=generated["project_sha256"],task_count=len(generated["tasks"]),
                isolation="NOT_EVALUATED",native_execution="NOT_RUN",native_execution_authorized=False)


def publish_installed_manifest(config_ref,commissioning_ref,administrator_sid,*,index_sha256,
                               coordination_db,output_root,roles,manifest_root,
                               protect=protected,now_ns=None):
    """Reconstruct the original installed manifest from retained signed artifacts.
    No database initialization, new clock, task registration or role launch.
    A manifest is a locator, not permission; the original consumer revalidates
    actual isolated services, current resource and independent decisions.
    """
    import time
    from .ua_commissioning_authority import read_commissioning
    from .ua_node_delegation import _private_ref,_coordinator_roots,publish_immutable_request
    from .ua_case_cycle import project_sha256
    now_ns=time.time_ns if now_ns is None else now_ns
    output=canonical(output_root)
    config=_private_ref(config_ref,administrator_sid,(output,),protect)
    validate_host_configuration(config)
    project=config["project"]
    require(project["schema"]==APPEND_SCHEMA and config["source_sha256"]==source_digest()
            and digest(index_sha256),"original compatible strict project required")
    resource=read_local_resource_receipt(config,administrator_sid,project["resource_id"],protect=protect)
    roots=_coordinator_roots(resource["roots"])
    require(output in roots and _private_ref(config_ref,administrator_sid,roots,protect)==config,
            "original admitted output root/configuration differs")
    packet,trust,refs,retained,read=read_commissioning(config,resource,administrator_sid,
        commissioning_ref,protect=protect,now_ns=now_ns)
    require(packet["statement"]["project_sha256"]==project_sha256(project)
            and packet["statement"].get("live_authority") is not None
            and retained["project_grant_receipt"]["statement"]["index_sha256"]==index_sha256,
            "original commissioned grant/index binding required")
    root=protect(manifest_root,administrator_sid);protect(root.parent,administrator_sid)
    registry=protect(config["a04_registry"],administrator_sid)
    protect(registry.parent,administrator_sid)
    rows=json.loads(registry.read_bytes())
    writers={row["sid"] for row in rows if row.get("role")=="A04"}
    require(len(writers)==1,"one original writer identity required for manifest")
    ledger=protect(coordination_db,next(iter(writers)));protect(ledger.parent,next(iter(writers)))
    require(ledger.is_file() and root.is_dir()
            and not any(p.is_relative_to(r) or (p.is_dir() and r.is_relative_to(p))
                        for p in (root,ledger) for r in roots)
            and not ledger.is_relative_to(root),
            "private original Coordinator and separate manifest root required")
    require(isinstance(roles,dict) and set(roles) in (set(),{"A05","A07"}),
            "original installed role inventory required")
    # Validate exact protected references here; the installed consumer
    # separately verifies isolation, process pins and live authority.
    for role,entry in roles.items():
        require(isinstance(entry,dict) and set(entry) in (ROLE_ENTRY_FIELDS,ROLE_ENTRY_FIELDS|{"isolation_bootstrap"}),
                "exact original role entry required")
        rc=_private_ref(entry["role_config"],administrator_sid,roots,protect)
        require(rc["role"]==role and rc["administrator_sid"]==administrator_sid
                and rc["source_sha256"]==config["source_sha256"]
                and entry["transport"]["role_config_sha256"]==entry["role_config"]["sha256"],
                "original role entry/configuration differs")
        _private_ref(entry["evidence_index"],administrator_sid,roots,protect)
        if "isolation_bootstrap" in entry:
            from .ua_gateway_bootstrap import read_scientific_bootstrap
            _,_,_,proof=read_scientific_bootstrap(config_ref,entry["isolation_bootstrap"],administrator_sid,
                roots,protect=protect,now_ns=now_ns)
            require(all(proof["statement"][k]==entry[k] for k in ("role_config","transport","receipt_key",
                "evidence_root","evidence_index","isolation_approval_id")),
                "original native role proof differs from manifest")
    manifest=dict(schema=SCHEMA,administrator_sid=administrator_sid,host_id=socket.gethostname().casefold(),
        source_sha256=config["source_sha256"],host_config=config_ref,commissioning=commissioning_ref,
        index_sha256=index_sha256,coordination_db=str(ledger),output_root=str(output),roles=roles)
    require(read(commissioning_ref)==packet and all(read(refs[k])==v for k,v in retained.items())
            and _private_ref(config_ref,administrator_sid,roots,protect)==config,
            "original commissioning changed before manifest publication")
    ref=publish_immutable_request(root,manifest,administrator_sid,protect=protect)
    return dict(status="MANIFEST_PUBLISHED",manifest=ref,project_sha256=project_sha256(project),
                task_origin="UNKNOWN",native_execution="NOT_RUN",native_execution_authorized=False)


def rebind_installed_manifest(request_ref,administrator_sid,*,protect=protected,now_ns=None):
    """Rebind a technical deployment to the original authorized project.

    This is the existing manifest publisher, not a migration of ledger
    contents. The old signed commissioning is independently authenticated
    before consuming the newly commissioned deployment. All original case,
    trial, grant, recovery trust, clock and Coordinator identities are
    inherited, never supplied as replacement paths by the new request.
    """
    import time
    from .coordination import Coordinator
    from .ua_case_cycle import _assert_no_prior_case_execution
    from .ua_production_host import _pending_trials
    from .ua_node_delegation import _private_ref,_coordinator_roots
    from .ua_commissioning_authority import read_commissioning
    now_ns=time.time_ns if now_ns is None else now_ns
    request=_private_ref(request_ref,administrator_sid,(),protect)
    require(isinstance(request,dict) and set(request)=={
        "schema","original_manifest","host_config","commissioning","roles","manifest_root"}
        and request["schema"]=="ua-deployment-rebind/1",
        "exact original deployment rebind request required")
    original=request["original_manifest"]
    require(isinstance(original,dict) and set(original)=={"path","sha256"},
            "exact retained original manifest reference required")
    path,m,output,old_path,old=_load_installed_binding(original["path"],original["sha256"],administrator_sid)
    project=old["project"]
    resource=read_local_resource_receipt(old,administrator_sid,project["resource_id"],protect=protect)
    roots=_coordinator_roots(resource["roots"])
    require(_private_ref(request_ref,administrator_sid,roots,protect)==request
            and output in roots,"original private deployment rebind request required")
    packet,trust,refs,retained,read=read_commissioning(old,resource,administrator_sid,
        m["commissioning"],protect=protect,now_ns=now_ns)
    new=_private_ref(request["host_config"],administrator_sid,roots,protect)
    validate_host_configuration(new)
    require(new["project"]==project and all(new.get(k)==old.get(k) for k in (
        "project_grant_receipt","project_grant_trust","node_delegation","recovery_trust",
        "resource_receipt","project_index_lineage","a04_registry")),
        "deployment rebind cannot change original project, authority or controller scope")
    require(new["source_sha256"]==source_digest()
            and read_local_resource_receipt(new,administrator_sid,project["resource_id"],
                                             protect=protect)==resource,
            "actual newly commissioned deployment required")
    registry=protect(old["a04_registry"],administrator_sid);protect(registry.parent,administrator_sid)
    registry_raw=registry.read_bytes()
    writers={row["sid"] for row in json.loads(registry_raw) if row.get("role")=="A04"}
    require(len(writers)==1,"one original private native writer required")
    sid=next(iter(writers))
    ledger=protect(m["coordination_db"],sid);protect(ledger.parent,sid)
    require(ledger.is_file() and not any(ledger.is_relative_to(r) for r in roots),
            "original private Coordinator required")
    st=ledger.stat();identity=(st.st_dev,st.st_ino)
    c=Coordinator(ledger,project["resource_id"],read_only=True)
    require(set(_coordinator_roots(c.roots()))==set(roots),"original Coordinator resource scope differs")
    pending={trial["scope"]["operation_id"] for _,trial in _pending_trials(project,c)}
    operations={t["scope"]["operation_id"] for case in project["cases"] for t in case["trials"]}
    require(set(old["operations"])==operations==set(new["operations"]),
            "original operation composition inventory differs")
    for oid in operations:
        before=old["operations"][oid];after=new["operations"][oid]
        if oid not in pending:
            require(before==after,"original claimed operation composition cannot change")
        else:
            # A new technical phase review and reviewer binding may be
            # needed, but model, parameter, output and audit ownership stay.
            require(set(before)==set(after) and all(before[k]==after[k] for k in before
                if k not in {"phase_review","review_policy","review_bindings"}),
                "deployment rebind cannot change original preparation or history paths")
    controller=protect(project["controller_root"],sid)
    require(controller.is_dir() and not any(controller.is_relative_to(r) for r in roots),
            "original private controller required")
    for case in project["cases"]:
        clock=Path(case["clock_path"])
        if os.path.lexists(clock):
            require(protect(clock,sid).is_file(),"original native clock unavailable")
        else:
            require(case.get("clock_origin")=="FIRST","original RESTORE clock unavailable")
            _assert_no_prior_case_execution(case,c)
        snapshot=controller/(case["case_id"]+".json")
        if os.path.lexists(snapshot):
            state=json.loads(protect(snapshot,sid).read_bytes())
            require(state["case_id"]==case["case_id"]
                    and state.get("initial_spec",state.get("spec"))==case["spec"],
                    "original retained case contract differs")
            require(clock.is_file(),"original case snapshot exists without clock")
    def recheck():
        now=ledger.stat()
        require((now.st_dev,now.st_ino)==identity
                and sha_file(protect(path,administrator_sid))==original["sha256"]
                and sha_file(protect(old_path,administrator_sid))==m["host_config"]["sha256"]
                and protect(registry,administrator_sid).read_bytes()==registry_raw
                and read(m["commissioning"])==packet
                and all(read(refs[k])==v for k,v in retained.items())
                and _private_ref(request_ref,administrator_sid,roots,protect)==request
                and _private_ref(request["host_config"],administrator_sid,roots,protect)==new,
                "original deployment or retained authority changed during rebind")
    recheck()
    result=publish_installed_manifest(request["host_config"],request["commissioning"],administrator_sid,
        index_sha256=m["index_sha256"],coordination_db=str(ledger),output_root=str(output),
        roles=request["roles"],manifest_root=request["manifest_root"],protect=protect,now_ns=now_ns)
    recheck()
    return dict(result,previous_manifest=original,original_coordinator=str(ledger),
                pending_original_claims=[r["operation_id"] for r in c.inspect() if not r["released"]],
                state_migration="ORIGINAL_PATHS_RETAINED",native_execution_authorized=False)


def _match_original_operation(config,case_id,operation_id):
    """One identity selector for discovery and the actual execution entry."""
    require(all(isinstance(v,str) and v.strip() for v in (case_id,operation_id)),
            "exact original case and operation required")
    project=config["project"]
    cases=project["cases"]
    require(isinstance(cases,list) and cases,"original case inventory required")
    matches=[(case,trial) for case in cases for trial in case["trials"]
             if trial["scope"]["operation_id"]==operation_id]
    if not matches:
        return None
    require(len(matches)==1 and matches[0][0]["case_id"]==case_id
            and matches[0][1]["scope"]["case_id"]==case_id
            and matches[0][1]["scope"]["resource_id"]==project["resource_id"]
            and operation_id in config["operations"],"original task identity conflicts")
    return matches[0][1]["scope"]


def discover_installed_host(manifest_path,manifest_sha256,administrator_sid,*,case_id,operation_id):
    """Read an already known local manifest by exact original task identity.

    This is a scoped lookup, not proof of complete host registration inventory,
    FIRST, authority, live services or compatible execution. It never starts
    Runtime and never creates or repairs any OS action or clock.
    """
    result=dict(execution_host=socket.gethostname(),execution_profile="STRICT_MULTI_AGENT",
                case_id=case_id,operation_id=operation_id,task_origin="UNKNOWN",
                native_execution="NOT_RUN",native_execution_authorized=False,
                resource_admission="NOT_EVALUATED",scope="EXACT_PROTECTED_MANIFEST")
    if not all(isinstance(v,str) and v.strip() for v in (case_id,operation_id)):
        return dict(result,status="UNKNOWN",reason="exact original case and operation required")
    try:
        path,m,output,config_path,config=_load_installed_binding(
            manifest_path,manifest_sha256,administrator_sid)
        project=config["project"]
        scope=_match_original_operation(config,case_id,operation_id)
        if scope is None:
            return dict(result,status="NOT_FOUND_IN_QUERIED_SCOPE")
        require(sha_file(protected(path,administrator_sid))==manifest_sha256
                and sha_file(protected(config_path,administrator_sid))==m["host_config"]["sha256"],
                "original installed-host input changed")
        observed=source_digest()
        return dict(result,status="FOUND_UNVERIFIED" if m["source_sha256"]==observed
                    else "DEPLOYMENT_INCOMPATIBLE",
                    manifest=dict(path=str(path),sha256=manifest_sha256),
                    administrator_sid=administrator_sid,
                    resource_id=project["resource_id"],route=scope["route"],
                    registered_source_sha256=m["source_sha256"],observed_source_sha256=observed,
                    entry="server.ua_host_entry")
    except FileNotFoundError as exc:
        return dict(result,status="NOT_FOUND_IN_QUERIED_SCOPE",reason=str(exc))
    except PermissionError as exc:
        # A protected binding mismatch is not automatically an OS ACL denial.
        return dict(result,status="ACCESS_DENIED" if getattr(exc,"winerror",None)==5
                    or getattr(exc,"errno",None)==13 else "UNKNOWN",reason=str(exc))
    except (OSError,ValueError,RuntimeError,KeyError,TypeError,AttributeError) as exc:
        return dict(result,status="UNKNOWN",reason=str(exc))


def _installed_role_launches(m,config,resource,administrator_sid,writer_sid,roots,authority,*,case_id=None):
    """Do not reopen fresh role admission for an already claimed operation."""
    if any("isolation_bootstrap" in entry for entry in m["roles"].values()):
        from .coordination import Coordinator
        from .ua_production_host import _pending_trials
        c=Coordinator(m["coordination_db"],config["project"]["resource_id"],read_only=True)
        if not _pending_trials(config["project"],c,case_id=case_id):
            # The actual integration entry independently rechecks original
            # claims. A missing or changed claim cannot authorize a launch.
            return None
    return _role_launches(m["roles"],config,resource,administrator_sid,writer_sid,
                          m["commissioning"],roots,config_ref=m["host_config"],project_authority=authority)


def run_installed_host(manifest_path,manifest_sha256,administrator_sid,expected_execution_host=None,*,case_id=None,operation_id=None):
    """Execute through the existing enrolled production composition.

    The immutable launch manifest is pinned by the actual site's fixed OS
    action. Live project/role/operation approval still uses the original
    signed commissioning and independent verifier. No fallback to baseline.
    """
    path,m,output,config_path,config=_load_installed_binding(
        manifest_path,manifest_sha256,administrator_sid,expected_execution_host)
    require(m["source_sha256"]==source_digest(),"original approved installed-host deployment differs")
    if operation_id is not None:
        require(_match_original_operation(config,case_id,operation_id) is not None,
                "original requested operation not present")
    project=config["project"]
    if case_id is None and len(project.get("cases",[]))>1:
        return run_installed_batch(manifest_path,manifest_sha256,administrator_sid,expected_execution_host)
    me=local_process_identity(os.getpid())
    runtime=Runtime(output_root=output)
    try:
        # Preserve actual existing environment enrollment; never overwrite it
        # from a controller-supplied manifest or register a missing resource.
        require(runtime.require_a04_gate is True and runtime.tool_role=="operator"
                and runtime.resource_id==project["resource_id"]
                and runtime.coordination_path is not None
                and canonical(runtime.coordination_path)==canonical(m["coordination_db"]),
                "actual original strict runtime/resource enrollment required")
        resource=read_local_resource_receipt(config,administrator_sid,runtime.resource_id,protect=protected)
        roots=[canonical(root) for root in resource["roots"]]
        require(output in roots and not any(path.is_relative_to(root) for root in roots)
                and not any(config_path.is_relative_to(root) for root in roots),
                "private host configuration outside native outputs required")
        authority=open_live_authority(config,resource,administrator_sid,m["commissioning"],
                                      index_sha256=m["index_sha256"],protect=protected)
        launches=_installed_role_launches(m,config,resource,administrator_sid,me["sid"],
                                         roots,authority,case_id=case_id)
        require(sha_file(protected(path,administrator_sid))==manifest_sha256
                and sha_file(config_path)==m["host_config"]["sha256"],
                "original installed-host input changed")
        return run_enrolled_ua_project(config_path,runtime=runtime,authority=authority,
            administrator_sid=administrator_sid,role_launches=launches,
            commissioning_ref=m["commissioning"],**({"case_id":case_id} if case_id is not None else {}))
    finally:
        runtime.executor.shutdown(wait=False,cancel_futures=True)


def run_installed_batch(manifest_path,manifest_sha256,administrator_sid,expected_execution_host=None):
    """Advance original cases through the existing selected-case entry.

    Each case reopens the pinned manifest and original ledger. Local HOLD
    or exception does not suppress other cases; shared-resource fencing
    remains mandatory. No replacement IDs, clocks or claims.
    """
    _,manifest,_,_,config=_load_installed_binding(manifest_path,manifest_sha256,
        administrator_sid,expected_execution_host)
    require(manifest["source_sha256"]==source_digest(),
            "original approved installed-host deployment differs")
    from .ua_case_cycle import project_sha256
    project=config["project"]
    cases=project["cases"]
    require(isinstance(cases,list) and cases,"original batch case inventory required")
    ids=[c["case_id"] for c in cases]
    require(all(isinstance(cid,str) and cid.strip() for cid in ids)
            and len({cid.casefold() for cid in ids})==len(ids),
            "distinct original batch cases required")
    results=[]
    settled={"APPROVED_CASES_COMPLETED","APPROVED_CASES_SETTLED_WITH_FAILURE"}
    for cid in ids:
        try:
            value=run_installed_host(manifest_path,manifest_sha256,administrator_sid,
                                     expected_execution_host,case_id=cid)
            require(isinstance(value,dict) and isinstance(value.get("status"),str),
                    "original case execution result required")
            results.append(dict(case_id=cid,status=value["status"],result=value))
        except (OSError,ValueError,TypeError,KeyError,AttributeError,RuntimeError,EOFError) as exc:
            # Failure may follow native reservation; never claim NOT_RUN
            # or resubmit here. Later passes read the original effect ledger.
            results.append(dict(case_id=cid,status="ORIGINAL_CASE_UNRESOLVED",
                                error_type=type(exc).__name__,error=str(exc),
                                native_execution="UNKNOWN"))
    complete=all(r["status"] in settled for r in results)
    return dict(status="BATCH_SETTLED" if complete else "BATCH_PENDING",
                project_sha256=project_sha256(project),cases=results,
                expires_ns=project["expires_ns"],scientific_acceptance="NOT_ESTABLISHED",
                native_execution_authorized=False)


def _strict_manifest_successor(previous,current):
    """Select a strictly additive locator, never grant permission.

    Both inputs are already loaded from their protected content-addressed
    manifest files. A strict prefix comparison is deliberately narrower
    than deployment/index migration. The chosen entry still authenticates
    the grant, roles, inventory, live decisions and original ledger.
    Equal or divergent versions are ambiguous; do not fall back to an
    older locator when the newest candidate is denied or unresolved.
    """
    _,old_manifest,_,_,old=previous
    _,new_manifest,_,_,new=current
    from .ua_case_cycle import project_grant
    a=old["project"];b=new["project"]
    if (a.get("schema")!=APPEND_SCHEMA or b.get("schema")!=APPEND_SCHEMA
            or set(old_manifest)!=FIELDS or set(new_manifest)!=FIELDS
            or project_grant(a)!=project_grant(b)):
        return False
    if ({k:v for k,v in old_manifest.items() if k not in {"host_config","roles"}}
            !={k:v for k,v in new_manifest.items() if k not in {"host_config","roles"}}
            or set(old_manifest["roles"])!=set(new_manifest["roles"])
            or {k:v for k,v in old.items() if k not in {"project","operations"}}
            !={k:v for k,v in new.items() if k not in {"project","operations"}}):
        return False
    if not a["cases"] or len(a["cases"])!=len(b["cases"]):
        return False
    advanced=False
    for before,after in zip(a["cases"],b["cases"]):
        x=before["trials"];y=after["trials"]
        if (not isinstance(x,list) or not isinstance(y,list)
                or type(before["sealed"]) is not bool or type(after["sealed"]) is not bool
                or y[:len(x)]!=x or (before["sealed"] and after!=before)):
            return False
        advanced=advanced or len(y)>len(x) or (after["sealed"] and not before["sealed"])
    if not advanced:
        return False
    def inventory(project):
        return [t["scope"]["operation_id"] for case in project["cases"] for t in case["trials"]]
    old_ids=inventory(a);new_ids=inventory(b)
    return (len(set(old_ids))==len(old_ids) and len(set(new_ids))==len(new_ids)
            and set(old["operations"])==set(old_ids) and set(new["operations"])==set(new_ids)
            and all(new["operations"].get(k)==v for k,v in old["operations"].items()))


def scan_installed_projects(root,administrator_sid,expected_execution_host=None):
    """Advance already-published manifests using the original writer entry.

    The publisher's protected content-addressed directory is the intake.
    No new queue or authorization is inferred from a file. Old deployment
    manifests are retained. Only a unique strict additive successor may be
    selected among current manifests; equal or divergent versions hold.
    """
    from .ua_case_cycle import project_sha256
    require(_windows_host(),"actual local installed execution host required")
    root=protected(root,administrator_sid);protected(root.parent,administrator_sid)
    require(root.is_dir(),"original private installed manifest directory required")
    observed_source=source_digest()
    reports=[];groups={};loaded={}
    for path in sorted(root.glob("*.json")):
        try:
            require(digest(path.stem),"exact content-addressed installed manifest required")
            binding=_load_installed_binding(path,path.stem,administrator_sid,expected_execution_host)
            _,m,output,_,cfg=binding
            require(not root.is_relative_to(output) and not output.is_relative_to(root),
                    "manifest intake overlaps native outputs")
            project=cfg["project"];pid=project_sha256(project)
            if m["source_sha256"]!=observed_source:
                reports.append(dict(manifest=path.name,project_sha256=pid,
                                    status="DEPLOYMENT_INCOMPATIBLE",native_execution="NOT_RUN"))
                continue
            groups.setdefault(pid,[]).append(path)
            loaded[path]=binding
        except (OSError,ValueError,TypeError,KeyError,AttributeError,RuntimeError) as exc:
            reports.append(dict(manifest=path.name,status="MANIFEST_BLOCKED",
                                error_type=type(exc).__name__,native_execution="NOT_RUN"))
    for pid,paths in groups.items():
        if len(paths)!=1:
            try:
                successors=[p for p in paths if all(
                    q==p or _strict_manifest_successor(loaded[q],loaded[p]) for q in paths)]
            except (ValueError,TypeError,KeyError,AttributeError):
                successors=[]
            if len(successors)!=1:
                reports.append(dict(project_sha256=pid,manifests=[p.name for p in paths],
                                    status="AMBIGUOUS_CURRENT_MANIFEST",native_execution="NOT_RUN"))
                continue
            path=successors[0]
            for predecessor in paths:
                if predecessor!=path:
                    reports.append(dict(manifest=predecessor.name,project_sha256=pid,
                        status="RETAINED_ADDITIVE_PREDECESSOR",native_execution="NOT_RUN"))
        else:
            path=paths[0]
        try:
            require(source_digest()==observed_source,"deployment changed during batch scan")
            result=run_installed_batch(path,path.stem,administrator_sid,expected_execution_host)
            require(result["project_sha256"]==pid,"original project identity changed")
            reports.append(dict(manifest=path.name,**result))
        except (OSError,ValueError,TypeError,KeyError,AttributeError,RuntimeError,EOFError) as exc:
            reports.append(dict(manifest=path.name,project_sha256=pid,
                                status="ORIGINAL_PROJECT_UNRESOLVED",error_type=type(exc).__name__,
                                native_execution="UNKNOWN"))
    return dict(status="INSTALLED_PROJECTS_SCANNED",projects=reports,
                scientific_acceptance="NOT_ESTABLISHED",native_execution_authorized=False)


def discover_published_strict_entry(root,administrator_sid,case_id,operation_id):
    """Consume the existing protected manifest publisher's directory, read-only.

    This is a site locator, not an enrollment or an authority decision.
    A missing directory or operation is never evidence of FIRST.
    """
    result=dict(execution_host=socket.gethostname(),execution_profile="STRICT_MULTI_AGENT",
                case_id=case_id,operation_id=operation_id,task_origin="UNKNOWN",
                scope="PROTECTED_MANIFEST_PUBLICATION_DIRECTORY",native_execution="NOT_RUN",
                native_execution_authorized=False)
    try:
        require(_windows_host() and all(isinstance(v,str) and v.strip()
                for v in (administrator_sid,case_id,operation_id)),
                "exact local publication locator and task identity required")
        root=protected(root,administrator_sid)
        protected(root.parent,administrator_sid)
        require(root.is_dir(),"original protected manifest publication directory required")
        candidates=[]
        for path in sorted(root.iterdir()):
            if path.suffix!=".json":
                continue
            require(digest(path.stem),"content-addressed original manifest required")
            binding=_load_installed_binding(path,path.stem,administrator_sid)
            _,_,output,_,config=binding
            require(not root.is_relative_to(output) and not output.is_relative_to(root),
                    "manifest publication directory overlaps native outputs")
            if _match_original_operation(config,case_id,operation_id) is not None:
                candidates.append(binding)
        if not candidates:
            return dict(result,status="NOT_FOUND_IN_QUERIED_SCOPE",candidate_count=0)
        if len(candidates)!=1:
            successors=[p for p in candidates if all(q is p or
                _strict_manifest_successor(q,p) for q in candidates)]
            if len(successors)!=1:
                return dict(result,status="UNKNOWN",reason="conflicting original published manifests",
                            candidate_count=len(candidates))
            candidates=successors
        path,_,_,_,_=candidates[0]
        match=discover_installed_host(path,path.stem,administrator_sid,
            case_id=case_id,operation_id=operation_id)
        return dict(result,status=match["status"],candidate_count=1,
                    match=dict(match,locator_source="PROTECTED_MANIFEST_PUBLICATION_DIRECTORY"))
    except PermissionError as exc:
        return dict(result,status="ACCESS_DENIED" if getattr(exc,"winerror",None)==5
                    or getattr(exc,"errno",None)==13 else "UNKNOWN",reason=str(exc))
    except (OSError,ValueError,TypeError,KeyError,AttributeError,RuntimeError) as exc:
        return dict(result,status="UNKNOWN",reason=str(exc))


LOCAL_LOCATOR_ENV=("PAPER2SIMU_UA_HOST_MANIFEST","PAPER2SIMU_UA_HOST_MANIFEST_SHA256",
                   "PAPER2SIMU_UA_HOST_ADMINISTRATOR_SID")


def resolve_local_strict_entry(case_id,operation_id):
    """Use an existing local deployment locator if scheduler metadata is absent.

    The durable machine site registry is preferred to transient process hints
    after scoped scheduler absence or pre-inventory backend unavailability.
    Only the durable registry may substitute for an unavailable backend.
    Each locator is only a locator, not a trust anchor. Discovery never
    provisions anything, asserts FIRST, or authorizes native execution.
    Do not resolve around an ambiguous, inaccessible or incompatible entry.
    """
    from .local_execution_entry import discover_local_strict_task
    report=discover_local_strict_task(case_id,operation_id)
    scheduler_status=report.get("status")
    if scheduler_status not in {"NOT_FOUND_IN_QUERIED_SCOPE","BACKEND_UNAVAILABLE"}:
        return report
    from .ua_site_locator import read_site_locator
    try:
        site=read_site_locator()
    except (OSError,ValueError,TypeError,KeyError) as exc:
        return dict(report,status="ACCESS_DENIED" if getattr(exc,"winerror",None)==5
                    or getattr(exc,"errno",None)==13 else "UNKNOWN",
                    locator_stage="machine_site_registry",locator_error=str(exc),scheduler_discovery=report)
    if site is not None:
        found=discover_published_strict_entry(site["manifest_root"],site["administrator_sid"],case_id,operation_id)
        return dict(found,locator_source="MACHINE_SITE_REGISTRY",scheduler_status=report["status"],
                    scheduler_discovery=report)
    if scheduler_status=="BACKEND_UNAVAILABLE":
        # No scheduler inventory was observed. Only an existing durable site
        # locator can replace this unavailable discovery transport.
        return dict(report,locator_stage="machine_site_registry",
                    locator_configuration="MISSING_MACHINE_SITE_LOCATOR",
                    scheduler_discovery=report)
    supplied=[os.environ.get(key) for key in LOCAL_LOCATOR_ENV]
    # Reuse the protected publication directory instead of requiring a
    # separately supplied manifest locator for every project.
    root=os.environ.get("PAPER2SIMU_UA_HOST_MANIFEST_ROOT")
    if root and not any(supplied[:2]):
        if not supplied[2]:
            return dict(report,status="UNKNOWN",reason="publication locator lacks original administrator SID")
        found=discover_published_strict_entry(root,supplied[2],case_id,operation_id)
        return dict(found,scheduler_status=report["status"],scheduler_discovery=report)
    if not any(supplied):
        return dict(report,locator_stage="local_deployment_locator",
                    locator_configuration="MISSING_MACHINE_AND_PROCESS_LOCATORS",
                    scheduler_discovery=report)
    result=dict(report,scope="EXACT_LOCAL_DEPLOYMENT_LOCATOR",
                scheduler_status=report["status"],scheduler_discovery=report,task_origin="UNKNOWN",
                native_execution_authorized=False,native_execution="NOT_RUN")
    if not all(supplied):
        return dict(result,status="UNKNOWN",reason="incomplete local deployment locator")
    match=discover_installed_host(*supplied,case_id=case_id,operation_id=operation_id)
    status=match["status"]
    return dict(result,status=status,match=dict(match,locator_source="LOCAL_DEPLOYMENT_LOCATOR"),
                candidate_count=1 if status in {"FOUND_UNVERIFIED","DEPLOYMENT_INCOMPATIBLE"} else 0)


def run_discovered_host(case_id,operation_id,expected_execution_host=None):
    """Locate and consume the original strict entry with the caller's existing rights.

    The operation is a locator for its approved case cycle, not an instruction
    to force a native call. Discovery is not authority. No scheduler Run,
    elevation, registration, account creation, fallback or retry is attempted.
    """
    report=resolve_local_strict_entry(case_id,operation_id)
    try:
        require(report.get("status")=="FOUND_UNVERIFIED",
                "original local strict entry unavailable: "+str(report.get("status")))
    except PermissionError as exc:
        exc.entry_discovery=report
        raise
    match=report.get("match")
    require(isinstance(match,dict) and match.get("status")=="FOUND_UNVERIFIED"
            and match.get("case_id")==case_id and match.get("operation_id")==operation_id
            and isinstance(match.get("manifest"),dict)
            and set(match["manifest"])=={"path","sha256"}
            and isinstance(match.get("administrator_sid"),str),
            "exact original local strict entry locator required")
    return run_installed_host(match["manifest"]["path"],match["manifest"]["sha256"],
        match["administrator_sid"],expected_execution_host,case_id=case_id,
        operation_id=operation_id)


def advance_commissioned_project(request_ref,administrator_sid,*,protect=protected,now_ns=None):
    """Advance an already planned project through the existing publication chain.
    The immutable intake names the original site enrollment and independent
    bootstrap artifacts. It does not contain reviewer decisions or keys.
    Each pass derives its next state from authentic retained files, not from
    an extra status ledger. Missing original publication after a later stage
    exists is a recovery conflict, never an invitation to issue a new grant.
    """
    import time
    from .ua_node_delegation import (_private_ref,_delegate_startup,_publish_original,
        advance_project_publication)
    from .ua_case_cycle import project_sha256
    from .ua_gateway_bootstrap import read_scientific_bootstrap,_project_evidence
    from .historical_evidence import canonical as encoded
    now_ns=time.time_ns if now_ns is None else now_ns
    request=_private_ref(request_ref,administrator_sid,(),protect)
    fields={"schema","service","host_config","grant_bootstrap","commissioning_bootstrap",
            "live_authority","review_request_root","composition_root","manifest_root",
            "coordination_db","output_root","roles"}
    staged_fields=(fields-{"grant_bootstrap","commissioning_bootstrap"})|{
        "project_index","evidence_root","evidence_ids","role_template","role_config_root","bootstrap_root"}
    staged=isinstance(request,dict) and request.get("schema")=="ua-project-intake/2"
    require(isinstance(request,dict) and ((staged and set(request) in (staged_fields,staged_fields|{"role_service_layout"})) or
                (request.get("schema")=="ua-project-intake/1" and set(request)==fields)),
            "exact original planned-project intake required")
    startup,roots=_delegate_startup(request["service"],administrator_sid,protect)
    require(_private_ref(request_ref,administrator_sid,roots,protect)==request,
            "original private intake changed")
    config=_private_ref(request["host_config"],administrator_sid,roots,protect)
    validate_host_configuration(config)
    if staged:
        # Start with only legal node delegation and original scientific input.
        # Project-specific isolation, review and grant must not be prerequisites
        # for deriving the deterministic RESOURCE receipt.
        index=_private_ref(request["project_index"],administrator_sid,roots,protect)
        require(isinstance(index,dict) and index,"original scientific project index required")
        index_sha=content_digest(index)
    else:
        _,_,_,proof=read_scientific_bootstrap(request["host_config"],request["grant_bootstrap"],
            administrator_sid,roots,protect=protect,now_ns=now_ns)
        index_sha=content_digest(_project_evidence(proof["statement"],administrator_sid,roots,protect))
    pid=project_sha256(config["project"])
    root=protect(request["composition_root"],administrator_sid);protect(root.parent,administrator_sid)
    others=(*roots,Path(startup["publication_root"]),Path(startup["request_root"]),
            Path(request["review_request_root"]),Path(request["manifest_root"]))
    require(root.is_dir() and not any(root.is_relative_to(p) or p.is_relative_to(root) for p in others),
            "separate original project composition root required")
    if staged:
        from .ua_node_delegation import publish_immutable_request,read_node_delegation
        from .ua_scientific_gateway import build_project_review_roster,build_commissioned_scientific_roster
        from .ua_live_authority import validate_enrollment
        live=_private_ref(request["live_authority"],administrator_sid,roots,protect)
        node,trust,_,_=read_node_delegation(config,administrator_sid,roots,protect=protect,now_ns=now_ns)
        validate_enrollment(live,trust,administrator_sid)
        service_sid=live["server_identity"]["sid"]
        require(service_sid!=node["statement"]["delegate_sid"],"independent scientific service required")
        template,workspace,role_root=_scientific_role_template(config,request["role_template"],
            request["role_config_root"],administrator_sid,roots,service_sid,protect,now_ns)
        boot_root=protect(request["bootstrap_root"],administrator_sid)
        protect(boot_root.parent,administrator_sid)
        require(boot_root.is_dir() and not any(boot_root.is_relative_to(p) or p.is_relative_to(boot_root)
                for p in (*others,root,role_root,workspace,Path(template["gateway_config"]["profile"]),
                          Path(template["gateway_config"]["gateway_db"]))),
                "separate independent isolation publication root required")
        def stage_role(cr,purpose,previous,commissioning=None,*,published=False):
            if commissioning is None:
                generated=build_project_review_roster(cr,administrator_sid,roots,purpose=purpose,
                    project_index_ref=request["project_index"],evidence_root=request["evidence_root"],
                    workspace=workspace,evidence_ids=request["evidence_ids"],enrollment=template["enrollment"],
                    previous=previous,live_authority=live if purpose=="UA_PROJECT_COMMISSIONING" else None,
                    protect=protect,now_ns=now_ns)
            else:
                generated=build_commissioned_scientific_roster(cr,commissioning,administrator_sid,roots,
                    project_index_ref=request["project_index"],evidence_root=request["evidence_root"],
                    workspace=workspace,evidence_ids=request["evidence_ids"],enrollment=template["enrollment"],
                    previous=previous,protect=protect,now_ns=now_ns)
            roster=generated["roster"]
            require(_private_ref(request_ref,administrator_sid,roots,protect)==request
                    and _private_ref(request["role_template"],administrator_sid,roots,protect)==template
                    and _private_ref(request["project_index"],administrator_sid,roots,protect)==index,
                    "original staged task inputs changed")
            if published:
                # Retain the exact prior scientific tasks for additive Gateway
                # continuity, but never start a retired role just to replay
                # an already authenticated original project authorization.
                return None,roster,None
            role_ref=publish_immutable_request(role_root,dict(template,roster=roster),administrator_sid,protect=protect)
            slot=boot_root/(role_ref["sha256"]+"-bootstrap.json")
            if not os.path.lexists(slot):
                waiting=dict(status="AWAITING_INDEPENDENT_ISOLATION",purpose=purpose,
                    project_sha256=pid,host_config=cr,role_config=role_ref,bootstrap_slot=str(slot),
                    native_execution="NOT_RUN",native_execution_authorized=False)
                if "role_service_layout" in request:
                    from .local_execution_entry import ensure_enrolled_services
                    layout_ref=request["role_service_layout"]
                    _private_ref(layout_ref,administrator_sid,roots,protect)
                    require(_private_ref(request_ref,administrator_sid,roots,protect)==request,
                            "original role startup intake changed")
                    waiting["role_service"]=ensure_enrolled_services(layout_ref,administrator_sid,
                        protect=protect,role_ref=role_ref)
                return None,roster,waiting
            br=dict(path=str(slot),sha256=sha_file(protect(slot,administrator_sid)))
            _,_,_,packet=read_scientific_bootstrap(cr,br,administrator_sid,roots,protect=protect,now_ns=now_ns)
            s=packet["statement"]
            require(s["role_config"]==role_ref and s["service_sid"]==service_sid
                    and s.get("project_evidence_index")==request["project_index"]
                    and _project_evidence(s,administrator_sid,roots,protect)==index,
                    "independent isolation proof does not bind generated role and original evidence")
            return br,roster,None
    resource_path=root/(pid+"-resource-config.json")
    grant_path=root/(pid+"-grant-config.json")
    def retain(path,value):
        require(_private_ref(request_ref,administrator_sid,roots,protect)==request,
                "original project intake changed")
        return _publish_original(path,value,lambda actual:encoded(actual)==encoded(value),
                                 administrator_sid,protect)
    def advance(cr,purpose,**extra):
        return advance_project_publication(request["service"],cr,administrator_sid,
            purpose=purpose,index_sha256=index_sha,protect=protect,now_ns=now_ns,**extra)
    # Check any retained later-stage config before requesting a producer.
    # If an earlier publication vanished and its independently owned backup
    # is also absent or different, do not turn the old project into new work.
    def require_retained_copy(stage,field):
        if not os.path.lexists(stage):
            return
        old=json.loads(protect(stage,administrator_sid).read_bytes())
        ref=old[field]
        publication=Path(startup["publication_root"])
        require(Path(ref["path"]).parent==publication,
                "original retained stage references another publication lane")
        target=Path(ref["path"])
        backup=publication/".original-publications"/target.name
        node=_private_ref(config["node_delegation"],administrator_sid,roots,protect)
        sid=node["statement"]["delegate_sid"]
        for p in (target,backup):
            if os.path.lexists(p):
                require(sha_file(protect(p,sid))==ref["sha256"],
                        "original retained stage publication differs")
        require(os.path.lexists(target) or os.path.lexists(backup),
                "original publication and retained copy both unavailable; reconcile")
    require_retained_copy(resource_path,"resource_receipt")
    require_retained_copy(grant_path,"project_grant_receipt")
    resource=advance(request["host_config"],"RESOURCE")
    if resource["status"]!="DELEGATED_ARTIFACT_PUBLISHED":
        return resource
    cfg=dict(config,resource_receipt=resource["reference"])
    cr=retain(resource_path,cfg)
    grant=advance(cr,"UA_PROJECT_GRANT",original_only=True) if staged else None
    if grant is not None and grant["status"]!="DELEGATED_ARTIFACT_PUBLISHED":
        return grant
    if staged:
        grant_bootstrap,grant_roster,waiting=stage_role(cr,"UA_PROJECT_GRANT",template["roster"],
            published=grant is not None)
        if waiting is not None:
            return waiting
    else:
        grant_bootstrap=request["grant_bootstrap"]
    if grant is None:
        grant=advance(cr,"UA_PROJECT_GRANT",review_bootstrap=grant_bootstrap,
            review_request_root=request["review_request_root"])
    if grant["status"]!="DELEGATED_ARTIFACT_PUBLISHED":
        return grant
    cr=retain(grant_path,dict(cfg,project_grant_receipt=grant["reference"]))
    commission=advance(cr,"UA_PROJECT_COMMISSIONING",original_only=True,
        live_authority_ref=request["live_authority"]) if staged else None
    if commission is not None and commission["status"]!="DELEGATED_ARTIFACT_PUBLISHED":
        return commission
    if staged:
        commissioning_bootstrap,commission_roster,waiting=stage_role(cr,"UA_PROJECT_COMMISSIONING",grant_roster,
            published=commission is not None)
        if waiting is not None:
            return waiting
    else:
        commissioning_bootstrap=request["commissioning_bootstrap"]
    if commission is None:
        if commissioning_bootstrap is None:
            return dict(status="AWAITING_COMMISSIONING_BOOTSTRAP",project_sha256=pid,host_config=cr,
                        native_execution="NOT_RUN")
        commission=advance(cr,"UA_PROJECT_COMMISSIONING",review_bootstrap=commissioning_bootstrap,
            review_request_root=request["review_request_root"],live_authority_ref=request["live_authority"])
    if commission["status"]!="DELEGATED_ARTIFACT_PUBLISHED":
        return commission
    if staged:
        live_bootstrap,_,waiting=stage_role(cr,"LIVE_SCIENCE",commission_roster,commission["reference"])
        if waiting is not None:
            return waiting
    result=publish_installed_manifest(cr,commission["reference"],administrator_sid,index_sha256=index_sha,
        coordination_db=request["coordination_db"],output_root=request["output_root"],roles=request["roles"],
        manifest_root=request["manifest_root"],protect=protect,now_ns=now_ns)
    return dict(result,live_bootstrap=live_bootstrap) if staged else result


def scan_commissioned_projects(root,administrator_sid,*,protect=protected,now_ns=None):
    """Advance separate immutable prepared projects; one rejected project does not stop the rest."""
    root=protect(root,administrator_sid);protect(root.parent,administrator_sid)
    require(root.is_dir(),"original protected project intake root required")
    results=[]
    for path in sorted(root.glob("*.json")):
        try:
            require(digest(path.stem),"content-addressed project intake required")
            result=advance_commissioned_project(dict(path=str(path),sha256=path.stem),
                administrator_sid,protect=protect,now_ns=now_ns)
            results.append(dict(request=path.name,**result))
        except EOFError as exc:
            # The original publication/turn may already exist. Leave it for
            # the next normal retained-state readback, not an immediate retry.
            results.append(dict(request=path.name,status="REQUEST_UNCONFIRMED",
                                error_type=type(exc).__name__,publication="UNKNOWN",
                                native_execution="NOT_RUN"))
        except (OSError,ValueError,TypeError,KeyError,AttributeError,RuntimeError) as exc:
            results.append(dict(request=path.name,status="PROJECT_BLOCKED",error_type=type(exc).__name__,
                                native_execution="NOT_RUN"))
    return dict(status="PROJECT_INTAKE_SCANNED",results=results,native_execution="NOT_RUN")


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--manifest")
    parser.add_argument("--manifest-sha256")
    parser.add_argument("--administrator-sid")
    parser.add_argument("--expected-execution-host",help="optional legacy local host assertion")
    parser.add_argument("--case",help="execute only this originally approved case on the local host")
    parser.add_argument("--operation",help="locate the original approved case by this operation (not a forced solve)")
    parser.add_argument("--discover-case")
    parser.add_argument("--discover-operation")
    mode=parser.add_mutually_exclusive_group()
    mode.add_argument("--register-site-locator", metavar="PROTECTED_MANIFEST_ROOT")
    mode.add_argument("--advance-project")
    mode.add_argument("--prepare-live-role")
    mode.add_argument("--rebind-manifest")
    mode.add_argument("--scan-projects")
    mode.add_argument("--watch-projects")
    mode.add_argument("--ensure-services")
    mode.add_argument("--watch-services")
    mode.add_argument("--scan-manifests")
    mode.add_argument("--watch-manifests")
    mode.add_argument("--batch",action="store_true",help="advance original cases separately")
    mode.add_argument("--watch-batch",action="store_true",help="revisit original cases until settled or authorization expires")
    parser.add_argument("--project-sha256")
    parser.add_argument("--poll-seconds",type=int,default=10)
    args=parser.parse_args()
    try:
        if args.register_site_locator:
            require(not any((args.manifest,args.manifest_sha256,args.administrator_sid,args.case,args.operation,
                             args.discover_case,args.discover_operation,args.project_sha256,args.expected_execution_host)),
                    "site registration takes only the original protected manifest root")
            from .ua_site_locator import register_site_locator
            result=register_site_locator(args.register_site_locator)
        elif args.advance_project or args.prepare_live_role or args.rebind_manifest or args.scan_projects or args.watch_projects:
            require(_windows_host() and args.administrator_sid and not any(
                (args.manifest,args.manifest_sha256,args.case,args.operation,args.discover_case,args.discover_operation)),
                "actual local protected project intake required")
            if args.rebind_manifest:
                require(digest(args.project_sha256),"exact deployment rebind SHA-256 required")
                result=rebind_installed_manifest(dict(path=args.rebind_manifest,sha256=args.project_sha256),
                                                 args.administrator_sid)
            elif args.prepare_live_role:
                require(digest(args.project_sha256),"exact scientific role intake SHA-256 required")
                result=publish_commissioned_scientific_role(
                    dict(path=args.prepare_live_role,sha256=args.project_sha256),args.administrator_sid)
            elif args.advance_project:
                require(digest(args.project_sha256),"exact project intake SHA-256 required")
                result=advance_commissioned_project(dict(path=args.advance_project,sha256=args.project_sha256),
                    args.administrator_sid)
            else:
                import time
                require(args.project_sha256 is None and 1<=args.poll_seconds<=300,"bounded project scan required")
                while True:
                    result=scan_commissioned_projects(args.scan_projects or args.watch_projects,args.administrator_sid)
                    if args.scan_projects:
                        break
                    print(json.dumps(result,ensure_ascii=False,allow_nan=False),flush=True)
                    time.sleep(args.poll_seconds)
        elif args.ensure_services or args.watch_services:
            import time
            from .local_execution_entry import ensure_enrolled_services
            require(_windows_host() and args.administrator_sid and digest(args.project_sha256)
                    and not any((args.manifest,args.manifest_sha256,args.case,args.operation,
                                 args.discover_case,args.discover_operation)) and 1<=args.poll_seconds<=300,
                    "exact local enrolled service layout required")
            while True:
                result=ensure_enrolled_services(dict(path=args.ensure_services or args.watch_services,
                    sha256=args.project_sha256),args.administrator_sid)
                if args.ensure_services:
                    break
                print(json.dumps(result,ensure_ascii=False,allow_nan=False),flush=True)
                time.sleep(args.poll_seconds)
        elif args.scan_manifests or args.watch_manifests:
            import time
            require(args.administrator_sid and not any((args.manifest,args.manifest_sha256,
                args.case,args.operation,args.discover_case,args.discover_operation,args.project_sha256))
                and 1<=args.poll_seconds<=300,"exact installed manifest directory required")
            while True:
                result=scan_installed_projects(args.scan_manifests or args.watch_manifests,
                    args.administrator_sid,args.expected_execution_host)
                if args.scan_manifests:
                    break
                print(json.dumps(result,ensure_ascii=False,allow_nan=False),flush=True)
                time.sleep(args.poll_seconds)
        elif args.batch or args.watch_batch:
            import time
            supplied=[args.manifest,args.manifest_sha256,args.administrator_sid]
            require(all(supplied) and not any((args.case,args.operation,args.discover_case,
                    args.discover_operation,args.project_sha256)) and 1<=args.poll_seconds<=300,
                    "exact original installed batch manifest required")
            while True:
                result=run_installed_batch(*supplied,args.expected_execution_host)
                if args.batch or result["status"]=="BATCH_SETTLED":
                    break
                if time.time_ns()>=result["expires_ns"]:
                    result=dict(result,status="BATCH_AUTHORIZATION_EXPIRED")
                    break
                print(json.dumps(result,ensure_ascii=False,allow_nan=False),flush=True)
                time.sleep(args.poll_seconds)
        elif args.discover_case is not None or args.discover_operation is not None:
            if not (args.discover_case and args.discover_operation):
                parser.error("both --discover-case and --discover-operation required")
            supplied=[args.manifest,args.manifest_sha256,args.administrator_sid]
            if all(supplied):
                result=discover_installed_host(*supplied,
                    case_id=args.discover_case,operation_id=args.discover_operation)
            elif not any(supplied):
                result=resolve_local_strict_entry(args.discover_case,args.discover_operation)
            else:
                parser.error("manifest, manifest-sha256 and administrator-sid must be supplied together")
        else:
            supplied=[args.manifest,args.manifest_sha256,args.administrator_sid]
            if args.operation is not None and not args.case:
                parser.error("--operation requires --case")
            if all(supplied):
                result=run_installed_host(*supplied,args.expected_execution_host,case_id=args.case,
                    **({"operation_id":args.operation} if args.operation is not None else {}))
            elif not any(supplied) and args.case and args.operation:
                result=run_discovered_host(args.case,args.operation,args.expected_execution_host)
            else:
                parser.error("execution requires the exact original manifest binding or case and operation")
        print(json.dumps(result,ensure_ascii=False,allow_nan=False))
    except (ValueError,PermissionError,OSError,RuntimeError,KeyError,TypeError) as exc:
        failure=dict(status="BLOCKED",error_type=type(exc).__name__,error=str(exc),execution_host=socket.gethostname())
        if hasattr(exc,"entry_discovery"):
            failure["entry_discovery"]=exc.entry_discovery
        parser.exit(1,json.dumps(failure,ensure_ascii=False)+"\n")


if __name__=="__main__":
    main()

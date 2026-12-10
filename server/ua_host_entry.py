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


def _role_launches(entries,config,resource,administrator_sid,state_sid,commissioning,roots):
    if entries=={}:
        # Existing no-new-work branch verifies original claims without roles.
        return None
    require(isinstance(entries,dict) and set(entries)=={"A05","A07"},
            "two actual separately enrolled role services required")
    result={}
    sids={administrator_sid,state_sid}
    for role,entry in entries.items():
        require(isinstance(entry,dict) and set(entry)==ROLE_ENTRY_FIELDS,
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
    me=local_process_identity(os.getpid())
    project=config["project"]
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
        launches=_role_launches(m["roles"],config,resource,administrator_sid,me["sid"],
                               m["commissioning"],roots)
        require(sha_file(protected(path,administrator_sid))==manifest_sha256
                and sha_file(config_path)==m["host_config"]["sha256"],
                "original installed-host input changed")
        return run_enrolled_ua_project(config_path,runtime=runtime,authority=authority,
            administrator_sid=administrator_sid,role_launches=launches,
            commissioning_ref=m["commissioning"],**({"case_id":case_id} if case_id is not None else {}))
    finally:
        runtime.executor.shutdown(wait=False,cancel_futures=True)


LOCAL_LOCATOR_ENV=("PAPER2SIMU_UA_HOST_MANIFEST","PAPER2SIMU_UA_HOST_MANIFEST_SHA256",
                   "PAPER2SIMU_UA_HOST_ADMINISTRATOR_SID")


def resolve_local_strict_entry(case_id,operation_id):
    """Use an existing local deployment locator if scheduler metadata is absent.

    The optional environment triple is a locator, not a trust anchor; it is
    equivalent to the existing explicit manifest CLI arguments. Discovery
    never provisions anything, asserts FIRST, or authorizes native execution.
    Do not resolve around an ambiguous, inaccessible or incompatible entry.
    """
    from .local_execution_entry import discover_local_strict_task
    report=discover_local_strict_task(case_id,operation_id)
    if report.get("status")!="NOT_FOUND_IN_QUERIED_SCOPE":
        return report
    supplied=[os.environ.get(key) for key in LOCAL_LOCATOR_ENV]
    if not any(supplied):
        return report
    result=dict(report,scope="EXACT_LOCAL_DEPLOYMENT_LOCATOR",
                scheduler_status=report["status"],task_origin="UNKNOWN",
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
    require(report.get("status")=="FOUND_UNVERIFIED",
            "original local strict entry unavailable: "+str(report.get("status")))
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
    args=parser.parse_args()
    try:
        if args.discover_case is not None or args.discover_operation is not None:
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
        parser.exit(1,json.dumps(dict(status="BLOCKED",error_type=type(exc).__name__,
                                      error=str(exc),execution_host=socket.gethostname()),
                                 ensure_ascii=False)+"\n")


if __name__=="__main__":
    main()

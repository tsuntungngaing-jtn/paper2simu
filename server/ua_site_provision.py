"""Explicit one-time site enrollment from actual administrator-owned inputs.

Create missing scheduler objects from protected reviewed definitions and publish
an observed layout for the existing consumer. Never create accounts, grant
resource/scientific authority, update existing tasks, or start native work.
"""
import argparse
import getpass
import hashlib
import json
import re
import socket
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace
from xml.etree import ElementTree as ET

from .local_execution_entry import SERVICE_EXECUTABLES, _service_action, _failure
from .native_first import digest
from .pc10_host_primitives import protected, read_ref, source_digest, windows_admin
from .review_authority import require_permission as require
from .ua_node_delegation import publish_immutable_request
from .ua_site_locator import register_site_locator, read_site_locator, _write_lock

SCHEMA="ua-site-install/1"
FIELDS={"schema","administrator_sid","host_id","source_sha256","manifest_root","layout_root","services"}
SERVICE_FIELDS={"kind","task_name","service_sid","executable_sha256","dynamic_role"}
ACTION_FIELDS={"executable","arguments","logon","boot"}
FOLDER=r"\Paper2Simu"


def _sid(value):
    return isinstance(value,str) and re.fullmatch(r"S-1-[0-9]+(?:-[0-9]+)+",value) is not None


def _xml_identity(xml):
    # Task Scheduler may fill registration URI/date. They do not affect the
    # principal, executable, arguments, triggers, conditions or settings.
    tree=ET.fromstring(xml)
    for info in tree.findall("{*}RegistrationInfo"):
        for tag in ("URI","Date"):
            for node in info.findall("{*}"+tag):
                info.remove(node)
        if not len(info) and not (info.text or "").strip():
            tree.remove(info)
    return ET.canonicalize(ET.tostring(tree,encoding="unicode"),strip_text=True)


def _definition_ref(ref,admin,protect):
    require(isinstance(ref,dict) and set(ref)=={"path","sha256"} and digest(ref["sha256"]),
            "exact protected task definition required")
    path=protect(ref["path"],admin); protect(path.parent,admin)
    raw=path.read_bytes()
    require(hashlib.sha256(raw).hexdigest()==ref["sha256"],"original task definition changed")
    return raw.decode("utf-16" if raw.startswith((b"\xff\xfe",b"\xfe\xff")) else "utf-8-sig")


def _prepare_definition(scheduler,spec,admin,protect):
    definition=scheduler.NewTask(0)
    if "definition" in spec:
        definition.XmlText=_definition_ref(spec["definition"],admin,protect)
        return definition
    # Fresh setup constructs the fixed task definition from actual site
    # inputs; no pre-registered task or pre-generated XML is needed.
    action=spec["action"]
    from pathlib import PureWindowsPath
    require(isinstance(action,dict) and set(action)==ACTION_FIELDS
            and isinstance(action["executable"],str) and PureWindowsPath(action["executable"]).is_absolute()
            and isinstance(action["arguments"],list) and all(isinstance(v,str) and v and
                not any(c in v for c in ("\r","\n","\0",'"')) for v in action["arguments"])
            and action["logon"] in {"PASSWORD","S4U"} and type(action["boot"]) is bool
            and (not spec["dynamic_role"] or not action["boot"]),
            "exact approved fixed service action required")
    args=action["arguments"]
    if spec["dynamic_role"]:
        require(args.count("$(Arg0)")==args.count("$(Arg1)")==1
                and all("$(" not in v or v in {"$(Arg0)","$(Arg1)"} for v in args),
                "exact dynamic role placeholders required")
    else:
        require(all("$(" not in v for v in args),"unexpected scheduler parameter substitution")
    definition.RegistrationInfo.Description="Paper2Simu strict site "+spec["kind"]
    principal=definition.Principal
    principal.UserId=spec["service_sid"]
    principal.LogonType=1 if action["logon"]=="PASSWORD" else 2
    principal.RunLevel=0
    settings=definition.Settings
    settings.Enabled=True;settings.MultipleInstances=2;settings.ExecutionTimeLimit="PT0S"
    settings.AllowDemandStart=True;settings.StartWhenAvailable=True
    settings.DisallowStartIfOnBatteries=False;settings.StopIfGoingOnBatteries=False
    exe=definition.Actions.Create(0);exe.Path=action["executable"]
    exe.Arguments=" ".join('"'+v+'"' if v in {"$(Arg0)","$(Arg1)"} else
                           subprocess.list2cmdline([v]) for v in args)
    if action["boot"]:
        definition.Triggers.Create(8)
    return definition


def _entry(spec,xml):
    return dict(kind=spec["kind"],task_name=spec["task_name"],service_sid=spec["service_sid"],
                executable_sha256=spec["executable_sha256"],
                definition_sha256=hashlib.sha256(xml.encode("utf-8")).hexdigest())


def _check_task(task,spec,admin):
    entry=_entry(spec,task.Xml)
    _service_action(task,entry,admin,dynamic_role=spec["dynamic_role"])
    definition=task.Definition
    logon=int(definition.Principal.LogonType)
    # S4U cannot access network or encrypted files. A networked provider must
    # be enrolled with an actual account logon; do not silently choose S4U.
    require(logon in {1,2} and (spec["kind"]!="role" or logon==1)
            and int(definition.Principal.RunLevel)==0
            and definition.Settings.ExecutionTimeLimit=="PT0S",
            "original least-privilege unattended logon and nonterminating task required")
    require(all(int(definition.Triggers.Item(i).Type)==8
                for i in range(1,int(definition.Triggers.Count)+1))
            and (not spec["dynamic_role"] or int(definition.Triggers.Count)==0),
            "only boot triggers for fixed services; dynamic roles are demand-started")
    return entry,logon


def _password(sid):
    require(sys.stdin.isatty(),"actual local account credential enrollment required; use the authorized local installer")
    value=getpass.getpass("Windows service account credential for "+sid+": ")
    require(bool(value),"empty account credential not accepted")
    return value


def _sddl(admin,service_sids):
    # Only fixed site identities may read/start. Administrator/System own
    # enrollment; no generic Users or Everyone write/start access is added.
    return "D:P(A;;GA;;;SY)(A;;GA;;;BA)(A;;GA;;;"+admin+")"+"".join(
        "(A;;GRGX;;;"+sid+")" for sid in sorted(set(service_sids)))


def provision_site(request_ref,*,protect=protected,password_provider=_password):
    admin=windows_admin()["sid"]
    request=read_ref(request_ref,admin,protect=protect)
    protect(Path(request_ref["path"]).parent,admin)
    require(isinstance(request,dict) and set(request)==FIELDS and request["schema"]==SCHEMA
            and request["administrator_sid"]==admin and request["host_id"]==socket.gethostname().casefold()
            and request["source_sha256"]==source_digest() and isinstance(request["services"],list)
            and bool(request["services"]),"actual original administrator site installation request required")
    manifest=protect(request["manifest_root"],admin);protect(manifest.parent,admin)
    layout_root=protect(request["layout_root"],admin);protect(layout_root.parent,admin)
    require(manifest.is_dir() and layout_root.is_dir() and not manifest.is_relative_to(layout_root)
            and not layout_root.is_relative_to(manifest),"separate protected manifest and layout directories required")
    import win32com.client
    import pywintypes
    scheduler=win32com.client.Dispatch("Schedule.Service");scheduler.Connect()
    prepared=[]; names=set(); role_sids=set()
    # Validate every requested definition before creating any scheduler object.
    for spec in request["services"]:
        require(isinstance(spec,dict) and set(spec) in (SERVICE_FIELDS|{"definition"},SERVICE_FIELDS|{"action"}) and spec["kind"] in SERVICE_EXECUTABLES
                and isinstance(spec["task_name"],str) and re.fullmatch(r"[A-Za-z0-9_-]{1,120}",spec["task_name"])
                and spec["task_name"].casefold() not in names and _sid(spec["service_sid"])
                and spec["service_sid"] not in {admin,"S-1-5-18","S-1-5-19","S-1-5-20"}
                and digest(spec["executable_sha256"]) and type(spec["dynamic_role"]) is bool
                and (not spec["dynamic_role"] or spec["kind"]=="role"),"exact distinct site service definition required")
        names.add(spec["task_name"].casefold())
        if spec["kind"]=="role":
            require(spec["service_sid"] not in role_sids,"independent role service identities must differ")
            role_sids.add(spec["service_sid"])
        definition=_prepare_definition(scheduler,spec,admin,protect)
        xml=definition.XmlText
        _,logon=_check_task(SimpleNamespace(Xml=xml,Definition=definition),spec,admin)
        prepared.append((spec,definition,_xml_identity(xml),logon))
    require(not (role_sids & {s["service_sid"] for s in request["services"] if s["kind"]!="role"}),
            "independent provider cannot share another service identity")
    acl=_sddl(admin,[s["service_sid"] for s in request["services"]])
    intake_sids={s["service_sid"] for s in request["services"] if s["kind"]=="project_intake"}
    # TASK_CREATE only; never update/replace a conflicting original action.
    # TASK_IGNORE_REGISTRATION_TRIGGERS prevents unintended start on install.
    entries=[]
    with _write_lock():
        locator=read_site_locator()
        require(locator is None or (locator["manifest_root"]==str(manifest) and locator["administrator_sid"]==admin),
                "conflicting original site locator; reconcile before registration")
        try:
            folder=scheduler.GetFolder(FOLDER)
        except pywintypes.com_error as exc:
            if _failure(exc,"folder")["status"]!="NOT_FOUND_IN_QUERIED_SCOPE": raise
            scheduler.GetFolder("\\").CreateFolder("Paper2Simu",acl)
            folder=scheduler.GetFolder(FOLDER)
        for spec,definition,expected,logon in prepared:
            name=spec["task_name"]
            if "definition" in spec:
                _definition_ref(spec["definition"],admin,protect)
            require(read_ref(request_ref,admin,protect=protect)==request
                    and source_digest()==request["source_sha256"]
                    and _xml_identity(definition.XmlText)==expected,
                    "original site installation input changed")
            try:
                task=folder.GetTask(name)
            except pywintypes.com_error as exc:
                if _failure(exc,"task")["status"]!="NOT_FOUND_IN_QUERIED_SCOPE": raise
                secret=password_provider(spec["service_sid"]) if logon==1 else None
                try:
                    folder.RegisterTaskDefinition(name,definition,2|32,spec["service_sid"],secret,logon,
                        _sddl(admin,{spec["service_sid"],*intake_sids}))
                finally:
                    del secret
                # Any lost response aborts this invocation. Next invocation
                # reads the original object, never blindly retries a write.
                task=folder.GetTask(name)
            observed,actual_logon=_check_task(task,spec,admin)
            require(_xml_identity(task.Xml)==expected and actual_logon==logon,
                    "conflicting original scheduler definition; reconcile")
            entries.append(observed)
        require(read_ref(request_ref,admin,protect=protect)==request
                and source_digest()==request["source_sha256"],"original site request changed before publication")
        layout=dict(schema="ua-enrolled-service-layout/1",administrator_sid=admin,
                    host_id=request["host_id"],source_sha256=request["source_sha256"],services=entries)
        ref=publish_immutable_request(layout_root,layout,admin,protect=protect)
        locator_receipt=register_site_locator(manifest,protect=protect)
    return dict(status="SITE_SERVICES_REGISTERED",layout=ref,locator=locator_receipt["locator"],
                service_readiness="UNVERIFIED",native_execution="NOT_RUN",native_execution_authorized=False)


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--request",required=True);parser.add_argument("--sha256",required=True)
    args=parser.parse_args()
    try:
        result=provision_site(dict(path=args.request,sha256=args.sha256))
        print(json.dumps(result,ensure_ascii=False))
    except Exception as exc:
        # Never emit raw COM exception text or credential arguments from
        # registration. Retain HRESULT fields for local diagnosis instead.
        report=dict(status="SITE_REGISTRATION_BLOCKED",error_type=type(exc).__name__)
        if hasattr(exc,"hresult"):
            report.update(_failure(exc,"site_registration"))
        elif isinstance(exc,(PermissionError,ValueError,OSError)):
            report["error"]=str(exc)
        parser.exit(1,json.dumps(report,ensure_ascii=False)+"\n")


if __name__=="__main__":
    main()

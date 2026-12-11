"""Local fixed-action discovery and request: metadata is not authorization.

The Agent's computer is the execution host. This module does not select remote
hosts, enroll tasks, change permissions, or create state. Only the existing
fixed advisory action can be requested here; strict UA must use its own
authenticated composition. Absence in one lookup is not proof of FIRST.
"""
import re
import socket
from pathlib import Path


STRICT_COMPONENTS = (
    "ua_host_entry", "ua_case_cycle", "ua_commissioning_authority",
    "ua_live_authority", "ua_native_review", "ua_production_host",
    "ua_role_service", "pc10_host_primitives", "acceptance_contract", "ua_site_locator", "ua_site_provision",
)


def package_entry_inventory():
    """Report source presence at this loaded package, not live availability."""
    root = Path(__file__).resolve().parent
    profiles = {}
    for profile, modules in (("BASELINE_SINGLE_WRITER", ("pc10_native_entry",)),
                             ("STRICT_MULTI_AGENT", STRICT_COMPONENTS)):
        missing = [name for name in modules if not (root / (name + ".py")).is_file()]
        profiles[profile] = {"status": "MISSING_COMPONENTS" if missing else "PRESENT_UNVERIFIED",
                             "missing_modules": missing}
    return {"execution_host": socket.gethostname(), "scope": "LOCAL_PACKAGE_ONLY",
            "profiles": profiles, "native_execution_authorized": False}


def _unsigned(value):
    if type(value) is int and -(1 << 31) <= value < (1 << 32):
        return value & 0xffffffff
    return None


def _failure(exc, stage):
    outer = _unsigned(getattr(exc, "hresult", None))
    info = getattr(exc, "excepinfo", None)
    inner = _unsigned(info[5]) if isinstance(info, (tuple, list)) and len(info) == 6 else None
    # Only IDispatch's exception envelope delegates to EXCEPINFO.scode.
    effective = inner if outer == 0x80020009 and inner is not None else outer
    if stage in {"run", "instance"}:
        # A missing path after Run is not proof the operation never started.
        status = "ACCESS_DENIED" if stage == "run" and effective == 0x80070005 else "REQUEST_UNCONFIRMED"
    elif effective == 0x80070005:
        status = "ACCESS_DENIED"
    elif stage in {"folder", "task"} and effective in {0x80070002, 0x80070003}:
        status = "NOT_FOUND_IN_QUERIED_SCOPE"
    elif effective in {0x800706BA, 0x80010108}:
        status = "UNREACHABLE"
    elif effective == 0x80040154 and stage == "dispatch":
        status = "BACKEND_UNAVAILABLE"
    else:
        status = "UNKNOWN"
    return {"status": status, "stage": stage,
            "outer_hresult": None if outer is None else f"0x{outer:08X}",
            "inner_hresult": None if inner is None else f"0x{inner:08X}",
            "effective_hresult": None if effective is None else f"0x{effective:08X}"}


def _lookup(policy_sha256):
    if not isinstance(policy_sha256, str) or not re.fullmatch("[0-9a-f]{64}", policy_sha256):
        raise PermissionError("exact registered policy SHA-256 required")
    report = {"execution_host": socket.gethostname(), "profile": "BASELINE_SINGLE_WRITER",
              "policy_sha256": policy_sha256, "folder": r"\Paper2Simu",
              "task_name": "run-" + policy_sha256, "native_execution": "UNVERIFIED",
              "task_origin": "UNKNOWN"}
    try:
        import win32com.client
        import pywintypes
    except ImportError as exc:
        return dict(report, status="BACKEND_UNAVAILABLE", stage="import",
                    error_type=type(exc).__name__), None, None, exc
    stage = "dispatch"
    try:
        scheduler = win32com.client.Dispatch("Schedule.Service")
        stage = "connect"
        scheduler.Connect()
        stage = "folder"
        folder = scheduler.GetFolder(report["folder"])
        stage = "task"
        task = folder.GetTask(report["task_name"])
    except pywintypes.com_error as exc:
        return dict(report, **_failure(exc, stage)), None, pywintypes.com_error, exc
    return dict(report, status="FOUND_UNVERIFIED", stage="task"), task, pywintypes.com_error, None


def discover_fixed_action(policy_sha256):
    """Only read the exact local scheduler locator; do not call Run."""
    report, _, _, _ = _lookup(policy_sha256)
    return report


def _raise_report(report, cause):
    status = report["status"]
    code = report.get("effective_hresult")
    detail = f" ({report['stage']}; HRESULT {code})" if code else f" ({report['stage']})"
    if status == "ACCESS_DENIED":
        exc = PermissionError("fixed action access denied by Task Scheduler" + detail)
    elif status == "NOT_FOUND_IN_QUERIED_SCOPE":
        exc = FileNotFoundError("original fixed action not found in queried scope" + detail)
    else:
        exc = RuntimeError("fixed action request unconfirmed" + detail +
                           "; inspect original task and operation before retrying")
    exc.entry_discovery = report
    raise exc from cause


def request_fixed_action(policy_sha256):
    """Resolve and request the SAME object once; no fallback or auto-registration."""
    report, task, error_type, cause = _lookup(policy_sha256)
    if task is None:
        _raise_report(report, cause)
    stage = "run"
    try:
        instance = task.Run(None)
        stage = "instance"
        instance_id = str(instance.InstanceGuid)
    except error_type as exc:
        _raise_report(dict(report, **_failure(exc, stage)), exc)
    return {"status": "REGISTERED_ACTION_REQUESTED", "instance": instance_id,
            "policy_sha256": policy_sha256, "native_execution": "UNVERIFIED"}


SERVICE_EXECUTABLES={
    "delegate":"paper2simu-ua-node-delegate.exe",
    "project_review":"paper2simu-ua-science-review.exe",
    "role":"paper2simu-ua-role.exe",
    "live":"paper2simu-ua-science-live.exe",
    "project_intake":"paper2simu-ua-host.exe",
    "manifest_writer":"paper2simu-ua-host.exe",
}
SERVICE_MODULES={"delegate":"server.ua_node_delegation",
                 "project_review":"server.ua_gateway_bootstrap","role":"server.ua_role_service",
                 "project_intake":"server.ua_host_entry","manifest_writer":"server.ua_host_entry"}


def _service_action(task,entry,administrator_sid,*,dynamic_role=False):
    """Check original pinned definition, executable, principal and fixed CLI."""
    import hashlib
    from pathlib import PureWindowsPath
    from .pc10_host_primitives import canonical,sha_file
    from .review_authority import require_permission as require
    from .native_first import digest
    require(hashlib.sha256(task.Xml.encode("utf-8")).hexdigest()==entry["definition_sha256"],
            "original enrolled service task definition changed")
    definition=task.Definition
    require(definition.Actions.Count==1 and definition.Settings.MultipleInstances==2
            and bool(definition.Settings.Enabled),
            "one enabled original service action with ignore-new instance policy required")
    action=definition.Actions.Item(1)
    require(action.Type==0 and isinstance(action.Path,str)
            and PureWindowsPath(action.Path).is_absolute()
            and digest(entry["executable_sha256"])
            and sha_file(canonical(action.Path))==entry["executable_sha256"],
            "original pinned service executable required")
    import win32security
    principal=definition.Principal.UserId
    if principal.startswith("S-1-"):
        sid=win32security.ConvertSidToStringSid(win32security.ConvertStringSidToSid(principal))
    else:
        sid=win32security.ConvertSidToStringSid(win32security.LookupAccountName(None,principal)[0])
    require(sid==entry["service_sid"] and sid!=administrator_sid,
            "original separately enrolled service account required")
    name=PureWindowsPath(action.Path).name.casefold()
    args=_windows_argv(action.Arguments or "")
    kind=entry["kind"]
    if name in {"python.exe","pythonw.exe"}:
        require(kind in SERVICE_MODULES and args[:3]==["-I","-m",SERVICE_MODULES[kind]],
                "original fixed service module required")
        args=args[3:]
    else:
        require(name==SERVICE_EXECUTABLES[kind],"original fixed service entry required")
    if dynamic_role:
        require(kind=="role" and args==["--config","$(Arg0)","--config-sha256","$(Arg1)",
                "--administrator-sid",administrator_sid]
                and '"$(Arg0)"' in action.Arguments and '"$(Arg1)"' in action.Arguments,
                "original parameterized role action required")
        return
    pairs={
        "delegate":{"--service","--service-sha256","--administrator-sid","--poll-seconds"},
        "project_review":{"--watch-inbox","--root","--administrator-sid","--poll-seconds"},
        "role":{"--config","--config-sha256","--administrator-sid"},
        "live":{"--manifest","--manifest-sha256","--bootstrap","--bootstrap-sha256",
                "--administrator-sid","--audit-dir","--endpoint-id"},
        "project_intake":{"--watch-projects","--administrator-sid","--poll-seconds"},
        "manifest_writer":{"--watch-manifests","--administrator-sid","--poll-seconds"},
    }[kind]
    required=pairs-{"--poll-seconds"}
    flags={};watch=False;i=0
    while i<len(args):
        arg=args[i];i+=1
        if kind=="delegate" and arg=="--watch-inbox" and not watch:
            watch=True;continue
        require(arg in pairs and i<len(args) and args[i] and not args[i].startswith("--")
                and (arg not in flags or (kind=="project_review" and arg=="--root")),
                "unexpected original service argument")
        flags.setdefault(arg,[]).append(args[i]);i+=1
    require(required<=set(flags) and flags["--administrator-sid"]==[administrator_sid]
            and (kind!="delegate" or watch),"exact original service watcher arguments required")
    for arg,values in flags.items():
        if arg.endswith("-sha256"):
            require(all(digest(v) for v in values),"original service input fingerprint required")
        elif arg in {"--service","--config","--manifest","--bootstrap","--audit-dir","--watch-inbox","--root",
                     "--watch-projects","--watch-manifests"}:
            require(all(PureWindowsPath(v).is_absolute() for v in values),"absolute original service input required")
        elif arg=="--poll-seconds":
            require(len(values)==1 and values[0].isdigit() and 1<=int(values[0])<=300,
                    "bounded original service watcher required")


def ensure_enrolled_services(layout_ref,administrator_sid,*,protect=None,role_ref=None):
    """Start existing pinned services, never register, elevate or infer isolation.

    A generated role may select an existing site-pinned parameterized task;
    the ordinary fixed-action sweep must never start it without arguments.
    A Run request is unverified. Unknown requests are not repeated within
    a pass; a later pass observes actual scheduler state with ignore-new.
    """
    from .pc10_host_primitives import protected,read_ref,source_digest
    from .review_authority import require_permission as require
    from .native_first import digest
    protect=protected if protect is None else protect
    layout=read_ref(layout_ref,administrator_sid,protect=protect)
    protect(Path(layout_ref["path"]).parent,administrator_sid)
    require(isinstance(layout,dict) and set(layout)=={"schema","administrator_sid","host_id","source_sha256","services"}
            and layout["schema"]=="ua-enrolled-service-layout/1"
            and layout["administrator_sid"]==administrator_sid
            and layout["host_id"]==socket.gethostname().casefold()
            and layout["source_sha256"]==source_digest()
            and isinstance(layout["services"],list) and layout["services"],
            "original local enrolled service layout required")
    names=set()
    for entry in layout["services"]:
        require(isinstance(entry,dict) and set(entry)=={"kind","task_name","definition_sha256",
                    "executable_sha256","service_sid"} and entry["kind"] in SERVICE_EXECUTABLES
                and isinstance(entry["task_name"],str)
                and re.fullmatch(r"[A-Za-z0-9_-]{1,120}",entry["task_name"])
                and entry["task_name"].casefold() not in names
                and digest(entry["definition_sha256"]) and digest(entry["executable_sha256"])
                and isinstance(entry["service_sid"],str) and re.fullmatch(r"S-1-[0-9]+(?:-[0-9]+)+",entry["service_sid"]),
                "exact distinct original service task required")
        names.add(entry["task_name"].casefold())
    entries=layout["services"]
    role=None
    if role_ref is not None:
        from .ua_role_service import FIELDS,SCHEMA,SCIENTIFIC_CALLER
        role=read_ref(role_ref,administrator_sid,protect=protect)
        path=protect(role_ref["path"],administrator_sid);protect(path.parent,administrator_sid)
        require(isinstance(role,dict) and set(role)==FIELDS|{"caller_role"}
                and role["schema"]==SCHEMA and role["caller_role"]==SCIENTIFIC_CALLER
                and role["administrator_sid"]==administrator_sid
                and role["source_sha256"]==layout["source_sha256"]
                and role["role"] in {"A05","A07"}
                and len({role["role_sid"],role["writer_sid"],administrator_sid})==3
                and path.name==role_ref["sha256"]+".json"
                and not any(c in str(path) for c in ('"', "\r", "\n", "$(")),
                "exact protected generated scientific role configuration required")
        entries=[e for e in entries if e["kind"]=="role" and e["service_sid"]==role["role_sid"]]
        require(len(entries)==1,"exact one existing enrolled dynamic role task required")
    import win32com.client
    import pywintypes
    scheduler=win32com.client.Dispatch("Schedule.Service");scheduler.Connect()
    folder=scheduler.GetFolder(r"\Paper2Simu")
    results=[]
    for entry in entries:
        result=dict(kind=entry["kind"],task_name=entry["task_name"],service_identity="UNVERIFIED")
        stage="task"
        try:
            require(read_ref(layout_ref,administrator_sid,protect=protect)==layout,
                    "original service layout changed")
            task=folder.GetTask(entry["task_name"])
            _service_action(task,entry,administrator_sid,dynamic_role=role is not None)
            stage="instance"
            state=int(task.State);instances=int(task.GetInstances(0).Count)
            if state in {2,4} or instances>0:
                results.append(dict(result,status="ORIGINAL_SERVICE_ACTIVE_OR_QUEUED"))
                continue
            require(state==3 and instances==0,"original service state is not ready")
            _service_action(task,entry,administrator_sid,dynamic_role=role is not None)
            require(read_ref(layout_ref,administrator_sid,protect=protect)==layout
                    and int(task.State)==3 and int(task.GetInstances(0).Count)==0,
                    "original service state changed before request")
            if role is not None:
                require(read_ref(role_ref,administrator_sid,protect=protect)==role,
                        "original generated role configuration changed")
            stage="run"
            instance=task.Run(None if role is None else (str(path),role_ref["sha256"]))
            stage="instance"
            instance_id=str(instance.InstanceGuid)
            require(bool(instance_id),"service request instance unknown")
            results.append(dict(result,status="ORIGINAL_SERVICE_START_REQUESTED",instance=instance_id))
        except pywintypes.com_error as exc:
            results.append(dict(result,**_failure(exc,stage)))
        except (OSError,ValueError,TypeError,KeyError,AttributeError,RuntimeError) as exc:
            results.append(dict(result,status="REQUEST_UNCONFIRMED" if stage in {"run","instance"}
                                else "SERVICE_BLOCKED",error_type=type(exc).__name__))
    return dict(status="ENROLLED_SERVICES_CHECKED",services=results,native_execution_authorized=False)


def _windows_argv(arguments):
    """Use the actual Windows parser; do not interpret shell syntax."""
    import ctypes
    from ctypes import wintypes
    shell=ctypes.windll.shell32
    kernel=ctypes.windll.kernel32
    parser=shell.CommandLineToArgvW
    parser.argtypes=[wintypes.LPCWSTR,ctypes.POINTER(ctypes.c_int)]
    parser.restype=ctypes.POINTER(wintypes.LPWSTR)
    kernel.LocalFree.argtypes=[ctypes.c_void_p]
    kernel.LocalFree.restype=ctypes.c_void_p
    count=ctypes.c_int()
    raw=parser("paper2simu "+arguments,ctypes.byref(count))
    if not raw:
        raise OSError("Windows argument parsing failed")
    try:
        return [raw[i] for i in range(1,count.value)]
    finally:
        kernel.LocalFree(raw)


def _strict_action_locator(path, argv, case_id, operation_id=None):
    """Recognize only literal installed strict entry arguments, never execute."""
    from pathlib import PureWindowsPath
    if not isinstance(path,str) or not PureWindowsPath(path).is_absolute():
        return None
    name=PureWindowsPath(path).name.casefold()
    if name in {"python.exe","pythonw.exe"}:
        if argv[:3]!=["-I","-m","server.ua_host_entry"]:
            return None
        argv=argv[3:]
    elif name!="paper2simu-ua-host.exe":
        return None
    allowed={"--manifest","--manifest-sha256","--administrator-sid","--expected-execution-host","--case","--operation"}
    if len(argv)%2:
        return None
    fields={}
    for flag,value in zip(argv[::2],argv[1::2]):
        if flag not in allowed or flag in fields or not value or value.startswith("--"):
            return None
        fields[flag]=value
    if not {"--manifest","--manifest-sha256","--administrator-sid"}<=fields.keys():
        return None
    if not PureWindowsPath(fields["--manifest"]).is_absolute():
        return None
    if not re.fullmatch("[0-9a-f]{64}",fields["--manifest-sha256"]):
        return None
    if not re.fullmatch(r"S-1-[0-9]+(?:-[0-9]+)+",fields["--administrator-sid"]):
        return None
    if fields.get("--expected-execution-host",socket.gethostname()).casefold()!=socket.gethostname().casefold():
        return None
    if fields.get("--case",case_id)!=case_id:
        return None
    if "--operation" in fields and fields["--operation"]!=operation_id:
        return None
    return (fields["--manifest"],fields["--manifest-sha256"],fields["--administrator-sid"])


def discover_local_strict_task(case_id,operation_id):
    """Read visible local fixed actions and resolve their original manifest refs.

    The existing scheduler folder is just one discovery source, not a required
    transport or proof of complete enrollment. No action is requested, no
    permission is inferred, no search of user files, no registration.
    """
    result=dict(execution_host=socket.gethostname(),execution_profile="STRICT_MULTI_AGENT",
                case_id=case_id,operation_id=operation_id,task_origin="UNKNOWN",
                native_execution="NOT_RUN",native_execution_authorized=False,
                scope="VISIBLE_LOCAL_PAPER2SIMU_SCHEDULED_ACTIONS",folder=r"\Paper2Simu")
    if not all(isinstance(v,str) and v.strip() for v in (case_id,operation_id)):
        return dict(result,status="UNKNOWN",reason="exact original case and operation required")
    try:
        import win32com.client
        import pywintypes
    except ImportError:
        return dict(result,status="BACKEND_UNAVAILABLE",stage="import")
    stage="dispatch"
    try:
        scheduler=win32com.client.Dispatch("Schedule.Service")
        stage="connect"
        scheduler.Connect()
        stage="folder"
        folder=scheduler.GetFolder(result["folder"])
        stage="inventory"
        tasks=folder.GetTasks(1)  # include hidden tasks visible to this caller
        from .ua_host_entry import discover_installed_host
        matches=[]
        uncertain=[]
        seen=set()
        for task in tasks:
            actions=task.Definition.Actions
            if actions.Count!=1:
                continue
            action=actions.Item(1)
            if action.Type!=0:  # TASK_ACTION_EXEC
                continue
            argv=_windows_argv(action.Arguments or "")
            locator=_strict_action_locator(action.Path,argv,case_id,operation_id)
            if locator is None:
                continue
            if locator in seen:
                continue
            seen.add(locator)
            report=discover_installed_host(*locator,case_id=case_id,operation_id=operation_id)
            status=report["status"]
            if status in {"FOUND_UNVERIFIED","DEPLOYMENT_INCOMPATIBLE"}:
                matches.append(dict(report,locator_source="SCHEDULED_ACTION_METADATA"))
            elif status!="NOT_FOUND_IN_QUERIED_SCOPE":
                uncertain.append(status)
        if len(matches)==1 and not uncertain:
            return dict(result,status=matches[0]["status"],match=matches[0],candidate_count=1)
        if len(matches)>1:
            return dict(result,status="UNKNOWN",reason="multiple original entry candidates",candidate_count=len(matches))
        if uncertain:
            return dict(result,status="ACCESS_DENIED" if not matches and set(uncertain)=={"ACCESS_DENIED"}
                        else "UNKNOWN",candidate_count=len(matches),unresolved=uncertain)
        return dict(result,status="NOT_FOUND_IN_QUERIED_SCOPE",candidate_count=0)
    except pywintypes.com_error as exc:
        return dict(result,**_failure(exc,stage))
    except (OSError,ValueError,RuntimeError,TypeError,AttributeError) as exc:
        return dict(result,status="UNKNOWN",stage=stage,reason=type(exc).__name__)

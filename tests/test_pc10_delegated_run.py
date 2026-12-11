"""The delegated caller can request only an OS-enrolled fixed action."""
import contextlib
import io
import sys
import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch

from server import pc10_native_entry as entry


class DelegatedRun(unittest.TestCase):
    digest = "1" * 64

    def test_caller_has_no_control_over_action_or_service_arguments(self):
        client = Mock()
        modules = {"pywintypes": SimpleNamespace(com_error=OSError), "win32com": SimpleNamespace(client=client), "win32com.client": client}
        with patch.dict(sys.modules, modules):
            result = entry.request_registered_run(self.digest)
        scheduler = client.Dispatch.return_value
        scheduler.Connect.assert_called_once_with()
        scheduler.GetFolder.assert_called_once_with(r"\Paper2Simu")
        folder = scheduler.GetFolder.return_value
        folder.GetTask.assert_called_once_with("run-" + self.digest)
        folder.GetTask.return_value.Run.assert_called_once_with(None)
        self.assertEqual(result["native_execution"], "UNVERIFIED")

    def test_scheduler_denial_propagates_without_fallback_or_registration(self):
        client = Mock()
        class Denied(OSError):
            hresult = -2147024891
        modules = {"win32com": SimpleNamespace(client=client), "win32com.client": client,
                   "pywintypes": SimpleNamespace(com_error=Denied)}
        task = client.Dispatch.return_value.GetFolder.return_value.GetTask.return_value
        task.Run.side_effect = Denied()
        with patch.dict(sys.modules, modules), patch.object(entry, "run") as direct:
            with self.assertRaisesRegex(PermissionError, "access denied"):
                entry.request_registered_run(self.digest)
        task.Run.assert_called_once_with(None)
        direct.assert_not_called()

    def test_invalid_selector_never_opens_scheduler(self):
        for invalid in (None, "", "../other", self.digest + "/another"):
            with self.subTest(invalid=invalid), self.assertRaises(PermissionError):
                entry.request_registered_run(invalid)

    def test_trusted_action_rechecks_exact_approved_policy(self):
        policy = SimpleNamespace(sha=self.digest, data={"schema": "pc10-native-policy/1"})
        for digest, schema, allowed in ((self.digest, policy.data["schema"], True),
                                        ("0"*64, policy.data["schema"], False),
                                        (self.digest, "pc10-independent-fixtures/1", False)):
            policy.data["schema"] = schema
            argv = ["pc10", "run-registered", "--policy", "original", "--policy-sha256", digest]
            with patch.object(sys, "argv", argv), patch.object(entry, "LocalPolicy", return_value=policy), \
                    patch.object(entry, "run", return_value={}) as run, contextlib.redirect_stdout(io.StringIO()):
                if allowed:
                    entry.main()
                    run.assert_called_once_with(policy)
                else:
                    with self.assertRaises(SystemExit):
                        entry.main()
                    run.assert_not_called()


class SchedulerFailureRegression(unittest.TestCase):
    digest = "2" * 64

    def exercise(self, stage, outer, inner, expected):
        client = Mock()
        class COMError(OSError):
            hresult = outer
            excepinfo = (0, None, None, None, 0, inner) if inner is not None else None
        scheduler = client.Dispatch.return_value
        folder = scheduler.GetFolder.return_value
        task = folder.GetTask.return_value
        targets = {"connect": scheduler.Connect, "folder": scheduler.GetFolder,
                   "task": folder.GetTask, "run": task.Run}
        targets[stage].side_effect = COMError()
        modules = {"pywintypes": SimpleNamespace(com_error=COMError),
                   "win32com": SimpleNamespace(client=client), "win32com.client": client}
        with patch.dict(sys.modules, modules), patch.object(entry, "run") as direct:
            with self.assertRaises(expected):
                entry.request_registered_run(self.digest)
            direct.assert_not_called()
        if stage == "run":
            task.Run.assert_called_once_with(None)
        else:
            task.Run.assert_not_called()

    def test_wrapped_missing_folder(self):
        self.exercise("folder", -2147352567, -2147024894, FileNotFoundError)

    def test_wrapped_access_denied(self):
        self.exercise("task", -2147352567, -2147024891, PermissionError)

    def test_connect_missing_is_not_missing_registration(self):
        self.exercise("connect", -2147024894, None, RuntimeError)

    def test_run_missing_is_not_missing_registration(self):
        self.exercise("run", -2147024894, None, RuntimeError)


class LocalEntryDiscovery(unittest.TestCase):
    digest = "3" * 64

    def test_discovery_is_read_only_and_request_resolves_again(self):
        from server.local_execution_entry import discover_fixed_action
        client = Mock()
        modules = {"pywintypes": SimpleNamespace(com_error=OSError),
                   "win32com": SimpleNamespace(client=client), "win32com.client": client}
        task = client.Dispatch.return_value.GetFolder.return_value.GetTask.return_value
        with patch.dict(sys.modules, modules):
            report = discover_fixed_action(self.digest)
            self.assertEqual(report["status"], "FOUND_UNVERIFIED")
            self.assertEqual(report["task_origin"], "UNKNOWN")
            self.assertEqual(report["native_execution"], "UNVERIFIED")
            task.Run.assert_not_called()
            entry.request_registered_run(self.digest)
        self.assertEqual(client.Dispatch.call_count, 2)
        task.Run.assert_called_once_with(None)

    def test_wrapped_missing_retains_both_codes_and_scope(self):
        from server.local_execution_entry import discover_fixed_action
        client = Mock()
        class Missing(OSError):
            hresult = -2147352567
            excepinfo = (0, None, None, None, 0, -2147024894)
        client.Dispatch.return_value.GetFolder.side_effect = Missing()
        modules = {"pywintypes": SimpleNamespace(com_error=Missing),
                   "win32com": SimpleNamespace(client=client), "win32com.client": client}
        with patch.dict(sys.modules, modules):
            report = discover_fixed_action(self.digest)
            self.assertEqual(report["status"], "NOT_FOUND_IN_QUERIED_SCOPE")
            self.assertEqual(report["stage"], "folder")
            self.assertEqual(report["outer_hresult"], "0x80020009")
            self.assertEqual(report["inner_hresult"], "0x80070002")
            self.assertEqual(report["task_origin"], "UNKNOWN")
            with self.assertRaises(FileNotFoundError) as ctx:
                entry.request_registered_run(self.digest)
            self.assertEqual(ctx.exception.entry_discovery, report)
        client.Dispatch.return_value.GetFolder.return_value.GetTask.assert_not_called()

    def test_non_envelope_does_not_take_unrelated_inner_code(self):
        from server.local_execution_entry import _failure
        err = SimpleNamespace(hresult=0x80004005, excepinfo=(0, None, None, None, 0, 0x80070002))
        self.assertEqual(_failure(err, "folder")["status"], "UNKNOWN")

    def test_instance_readback_loss_never_retries(self):
        from unittest.mock import PropertyMock
        client = Mock()
        class Denied(OSError):
            hresult = -2147024891
        modules = {"pywintypes": SimpleNamespace(com_error=Denied),
                   "win32com": SimpleNamespace(client=client), "win32com.client": client}
        task = client.Dispatch.return_value.GetFolder.return_value.GetTask.return_value
        instance = task.Run.return_value
        with patch.dict(sys.modules, modules), patch.object(type(instance), "InstanceGuid",
                new_callable=PropertyMock, create=True, side_effect=Denied()):
            with self.assertRaises(RuntimeError) as ctx:
                entry.request_registered_run(self.digest)
        self.assertEqual(ctx.exception.entry_discovery["status"], "REQUEST_UNCONFIRMED")
        self.assertEqual(ctx.exception.entry_discovery["stage"], "instance")
        task.Run.assert_called_once_with(None)

    def test_inventory_never_claims_live_authority(self):
        from pathlib import Path
        from server import local_execution_entry as local
        result = local.package_entry_inventory()
        expected = [name for name in local.STRICT_COMPONENTS
                    if not (Path(local.__file__).resolve().parent / (name + ".py")).is_file()]
        strict = result["profiles"]["STRICT_MULTI_AGENT"]
        self.assertEqual(strict["missing_modules"], expected)
        self.assertEqual(strict["status"], "MISSING_COMPONENTS" if expected else "PRESENT_UNVERIFIED")
        self.assertIs(result["native_execution_authorized"], False)

    def test_actual_discover_cli_does_not_request_action(self):
        import json
        client = Mock()
        modules = {"pywintypes": SimpleNamespace(com_error=OSError),
                   "win32com": SimpleNamespace(client=client), "win32com.client": client}
        out = io.StringIO()
        with patch.dict(sys.modules, modules), patch.object(sys, "argv",
             ["pc10", "discover-run", "--policy-sha256", self.digest]), contextlib.redirect_stdout(out):
            entry.main()
        self.assertEqual(json.loads(out.getvalue())["status"], "FOUND_UNVERIFIED")
        client.Dispatch.return_value.GetFolder.return_value.GetTask.return_value.Run.assert_not_called()


    def test_strict_package_component_loss_is_visible(self):
        from pathlib import Path
        from tempfile import TemporaryDirectory
        from server import local_execution_entry as local
        with TemporaryDirectory() as d:
            root = Path(d)
            for name in local.STRICT_COMPONENTS:
                (root / (name + ".py")).touch()
            with patch.object(local, "__file__", str(root / "local_execution_entry.py")):
                complete = local.package_entry_inventory()
                self.assertEqual(complete["profiles"]["STRICT_MULTI_AGENT"]["status"], "PRESENT_UNVERIFIED")
                (root / "ua_host_entry.py").unlink()
                missing = local.package_entry_inventory()
                self.assertEqual(missing["profiles"]["STRICT_MULTI_AGENT"]["status"], "MISSING_COMPONENTS")
                self.assertEqual(missing["profiles"]["STRICT_MULTI_AGENT"]["missing_modules"], ["ua_host_entry"])
                self.assertFalse(missing["native_execution_authorized"])


class StrictLocalDiscovery(unittest.TestCase):
    def test_reads_visible_action_without_requesting_or_creating_any_task(self):
        from server import local_execution_entry as local
        from server import ua_host_entry as host
        import json
        client=Mock()
        folder=client.Dispatch.return_value.GetFolder.return_value
        task=Mock()
        action=SimpleNamespace(Type=0,Path=r"C:\Agent\venv\Scripts\python.exe",Arguments="literal")
        task.Definition.Actions=SimpleNamespace(Count=1,Item=lambda i:action)
        folder.GetTasks.return_value=[task]
        modules={"pywintypes":SimpleNamespace(com_error=OSError),
                 "win32com":SimpleNamespace(client=client),"win32com.client":client}
        argv=["-I","-m","server.ua_host_entry","--manifest",r"C:\Private\host manifest.json",
              "--manifest-sha256","a"*64,"--administrator-sid","S-1-5-21-500"]
        with patch.dict(sys.modules,modules), patch.object(local,"_windows_argv",return_value=argv), \
             patch.object(host,"discover_installed_host",return_value={"status":"FOUND_UNVERIFIED"}) as read:
            result=local.discover_local_strict_task("case","op")
            self.assertEqual(result["status"],"FOUND_UNVERIFIED")
            self.assertEqual(result["task_origin"],"UNKNOWN")
            self.assertFalse(result["native_execution_authorized"])
            read.assert_called_once_with(r"C:\Private\host manifest.json","a"*64,"S-1-5-21-500",
                                        case_id="case",operation_id="op")
            folder.GetTasks.assert_called_once_with(1)
            task.Run.assert_not_called()
            folder.RegisterTaskDefinition.assert_not_called()
            out=io.StringIO()
            with patch.object(sys,"argv",["ua","--discover-case","case","--discover-operation","op"]), \
                 contextlib.redirect_stdout(out):
                host.main()
            self.assertEqual(json.loads(out.getvalue())["status"],"FOUND_UNVERIFIED")
            task.Run.assert_not_called()

    def test_missing_folder_never_infers_first(self):
        from server import local_execution_entry as local
        client=Mock()
        class Missing(OSError):
            hresult=0x80020009
            excepinfo=(0,None,None,None,0,0x80070002)
        client.Dispatch.return_value.GetFolder.side_effect=Missing()
        modules={"pywintypes":SimpleNamespace(com_error=Missing),
                 "win32com":SimpleNamespace(client=client),"win32com.client":client}
        with patch.dict(sys.modules,modules):
            result=local.discover_local_strict_task("case","op")
        self.assertEqual(result["status"],"NOT_FOUND_IN_QUERIED_SCOPE")
        self.assertEqual(result["task_origin"],"UNKNOWN")
        self.assertFalse(result["native_execution_authorized"])

    def test_rejects_shell_action_and_other_case_and_duplicate_arguments(self):
        from server.local_execution_entry import _strict_action_locator
        exe=r"C:\Agent\python.exe"
        argv=["-I","-m","server.ua_host_entry","--manifest",r"C:\Private\original.json",
              "--manifest-sha256","a"*64,"--administrator-sid","S-1-5-21-500"]
        self.assertIsNotNone(_strict_action_locator(exe,argv,"case"))
        self.assertIsNotNone(_strict_action_locator(exe,argv+["--operation","op"],"case","op"))
        self.assertIsNone(_strict_action_locator(exe,argv+["--operation","other"],"case","op"))
        self.assertIsNone(_strict_action_locator(exe,argv+["--operation","op"],"case"))
        self.assertIsNone(_strict_action_locator(exe,argv+["--operation","op","--operation","op"],"case","op"))
        for path,args in [(r"C:\Windows\cmd.exe",argv),(exe,argv+["--case","other"]),
                          (exe,argv+["--manifest",r"C:\Other.json"]),
                          (exe,["-m","server.ua_host_entry"]+argv[3:]),
                          (exe,argv+["--discover-case","case"])]:
            self.assertIsNone(_strict_action_locator(path,args,"case"))

    def test_conflicting_visible_manifests_never_choose_one(self):
        from server import local_execution_entry as local
        from server import ua_host_entry as host
        client=Mock()
        folder=client.Dispatch.return_value.GetFolder.return_value
        tasks=[]
        for i in range(2):
            task=Mock()
            action=SimpleNamespace(Type=0,Path=r"C:\Agent\python.exe",Arguments=str(i))
            task.Definition.Actions=SimpleNamespace(Count=1,Item=lambda j,a=action:a)
            tasks.append(task)
        folder.GetTasks.return_value=tasks
        def argv(i):
            return ["-I","-m","server.ua_host_entry","--manifest",r"C:\Private\host"+i+".json",
                    "--manifest-sha256","a"*64,"--administrator-sid","S-1-5-21-500"]
        modules={"pywintypes":SimpleNamespace(com_error=OSError),
                 "win32com":SimpleNamespace(client=client),"win32com.client":client}
        with patch.dict(sys.modules,modules),patch.object(local,"_windows_argv",side_effect=argv), \
             patch.object(host,"discover_installed_host",return_value={"status":"FOUND_UNVERIFIED"}):
            result=local.discover_local_strict_task("case","op")
        self.assertEqual(result["status"],"UNKNOWN")
        self.assertEqual(result["candidate_count"],2)
        self.assertNotIn("match",result)
        for task in tasks:
            task.Run.assert_not_called()

    @unittest.skipUnless(sys.platform=="win32","actual Windows argument parser")
    def test_actual_windows_argument_parser_preserves_quoted_path(self):
        from server.local_execution_entry import _windows_argv
        self.assertEqual(_windows_argv(r'-I -m server.ua_host_entry --manifest "C:\Private\host manifest.json"'),
                         ["-I","-m","server.ua_host_entry","--manifest",r"C:\Private\host manifest.json"])


class EnrolledServices(unittest.TestCase):
    def test_actual_scheduler_start_rechecks_ready_and_isolates_ambiguous_request(self):
        from tempfile import TemporaryDirectory
        from pathlib import Path
        import hashlib,json,socket
        from server import local_execution_entry as local
        from server.pc10_host_primitives import sha_file,source_digest
        with TemporaryDirectory() as td:
            root=Path(td);admin="S-1-5-21-1000";sid="S-1-5-21-1001"
            exe=root/"paper2simu-ua-node-delegate.exe";exe.write_bytes(b"controlled exe")
            args=["--service",r"C:\\site\\service.json","--service-sha256","a"*64,
                  "--administrator-sid",admin,"--watch-inbox"]
            tasks={}
            def make(name,state,xml="original"):
                task=Mock();task.Xml=xml;task.State=state
                task.GetInstances.return_value.Count=1 if state==4 else 0
                task.Definition.Actions.Count=1;task.Definition.Actions.Item.return_value=SimpleNamespace(
                    Type=0,Path=r"C:\\site\\paper2simu-ua-node-delegate.exe",Arguments="controlled")
                task.Definition.Settings.MultipleInstances=2;task.Definition.Settings.Enabled=True
                task.Definition.Principal.UserId=sid
                task.Run.return_value.InstanceGuid="instance-"+name
                tasks[name]=task
                return dict(kind="delegate",task_name=name,definition_sha256=hashlib.sha256(b"original").hexdigest(),
                            executable_sha256=sha_file(exe),service_sid=sid)
            entries=[make("active",4),make("changed",3,"changed"),make("lost",3),make("ready",3)]
            class Lost(OSError):
                hresult=-2147024894
            tasks["lost"].Run.side_effect=Lost()
            data=dict(schema="ua-enrolled-service-layout/1",administrator_sid=admin,
                host_id=socket.gethostname().casefold(),source_sha256=source_digest(),services=entries)
            p=root/"layout.json";p.write_text(json.dumps(data),encoding="utf-8")
            ref=dict(path=str(p),sha256=sha_file(p))
            com=Mock();com.Dispatch.return_value.GetFolder.return_value.GetTask.side_effect=lambda n:tasks[n]
            sec=SimpleNamespace(ConvertStringSidToSid=lambda s:s,ConvertSidToStringSid=lambda s:s)
            modules={"win32com":SimpleNamespace(client=com),"win32com.client":com,
                     "pywintypes":SimpleNamespace(com_error=Lost),"win32security":sec}
            with patch.dict(sys.modules,modules),patch.object(local,"_windows_argv",return_value=args), \
                 patch("server.pc10_host_primitives.canonical",return_value=exe):
                report=local.ensure_enrolled_services(ref,admin,protect=lambda p,s:Path(p))
                self.assertEqual([x["status"] for x in report["services"]],[
                    "ORIGINAL_SERVICE_ACTIVE_OR_QUEUED","SERVICE_BLOCKED","REQUEST_UNCONFIRMED",
                    "ORIGINAL_SERVICE_START_REQUESTED"])
                self.assertFalse(report["native_execution_authorized"])
                tasks["active"].Run.assert_not_called();tasks["changed"].Run.assert_not_called()
                tasks["lost"].Run.assert_called_once_with(None);tasks["ready"].Run.assert_called_once_with(None)
                tasks["ready"].State=4;tasks["ready"].GetInstances.return_value.Count=1
                tasks["lost"].State=4;tasks["lost"].GetInstances.return_value.Count=1
                local.ensure_enrolled_services(ref,admin,protect=lambda p,s:Path(p))
                tasks["ready"].Run.assert_called_once_with(None);tasks["lost"].Run.assert_called_once_with(None)
                tasks["ready"].State=3;tasks["ready"].GetInstances.return_value.Count=0
                tasks["ready"].Definition.Actions.Item.return_value.Path=r"C:\\site\\cmd.exe"
                report=local.ensure_enrolled_services(ref,admin,protect=lambda p,s:Path(p))
                self.assertEqual(report["services"][-1]["status"],"SERVICE_BLOCKED")
                tasks["ready"].Run.assert_called_once_with(None)

    def test_original_project_and_manifest_watchers_start_only_their_pinned_modes(self):
        from tempfile import TemporaryDirectory
        from pathlib import Path
        import hashlib,json,socket
        from server import local_execution_entry as local
        from server.pc10_host_primitives import sha_file,source_digest
        with TemporaryDirectory() as td:
            root=Path(td);admin="S-1-5-21-1000"
            exe=root/"paper2simu-ua-host.exe";exe.write_bytes(b"controlled original host")
            tasks={};arguments={};entries=[]
            for i,(kind,flag) in enumerate((("project_intake","--watch-projects"),
                                            ("manifest_writer","--watch-manifests"))):
                name="watch-"+str(i);sid="S-1-5-21-"+str(1001+i)
                task=Mock();task.Xml="original "+name;task.State=3
                task.GetInstances.return_value.Count=0
                task.Definition.Actions.Count=1
                task.Definition.Actions.Item.return_value=SimpleNamespace(
                    Type=0,Path=r"C:\site\paper2simu-ua-host.exe",Arguments=name)
                task.Definition.Settings.MultipleInstances=2
                task.Definition.Settings.Enabled=True
                task.Definition.Principal.UserId=sid
                task.Run.return_value.InstanceGuid="instance-"+name
                tasks[name]=task
                arguments[name]=[flag,r"C:\site\private", "--administrator-sid",admin,"--poll-seconds","10"]
                entries.append(dict(kind=kind,task_name=name,service_sid=sid,
                    definition_sha256=hashlib.sha256(task.Xml.encode()).hexdigest(),
                    executable_sha256=sha_file(exe)))
            layout=dict(schema="ua-enrolled-service-layout/1",administrator_sid=admin,
                host_id=socket.gethostname().casefold(),source_sha256=source_digest(),services=entries)
            p=root/"layout.json";p.write_text(json.dumps(layout),encoding="utf-8")
            ref=dict(path=str(p),sha256=sha_file(p))
            com=Mock();com.Dispatch.return_value.GetFolder.return_value.GetTask.side_effect=lambda n:tasks[n]
            sec=SimpleNamespace(ConvertStringSidToSid=lambda s:s,ConvertSidToStringSid=lambda s:s)
            class SchedulerError(OSError):
                pass
            modules={"win32com":SimpleNamespace(client=com),"win32com.client":com,
                     "pywintypes":SimpleNamespace(com_error=SchedulerError),"win32security":sec}
            with patch.dict(sys.modules,modules),patch.object(local,"_windows_argv",side_effect=lambda name:arguments[name]), \
                 patch("server.pc10_host_primitives.canonical",return_value=exe):
                def reconcile():
                    return local.ensure_enrolled_services(ref,admin,protect=lambda p,s:Path(p))["services"]
                self.assertEqual([x["status"] for x in reconcile()],["ORIGINAL_SERVICE_START_REQUESTED"]*2)
                for task in tasks.values():
                    task.Run.assert_called_once_with(None)
                    task.State=4;task.GetInstances.return_value.Count=1
                self.assertEqual([x["status"] for x in reconcile()],["ORIGINAL_SERVICE_ACTIVE_OR_QUEUED"]*2)
                for task in tasks.values():
                    task.Run.assert_called_once_with(None)
                # Restart a stopped original writer while rejecting a swapped intake action.
                tasks["watch-0"].State=3;tasks["watch-0"].GetInstances.return_value.Count=0
                tasks["watch-1"].State=3;tasks["watch-1"].GetInstances.return_value.Count=0
                arguments["watch-0"][0]="--watch-manifests"
                self.assertEqual([x["status"] for x in reconcile()],
                    ["SERVICE_BLOCKED","ORIGINAL_SERVICE_START_REQUESTED"])
                tasks["watch-0"].Run.assert_called_once_with(None)
                self.assertEqual(tasks["watch-1"].Run.call_count,2)

    def test_generated_role_uses_only_original_parameterized_task(self):
        from tempfile import TemporaryDirectory
        from pathlib import Path
        import hashlib,json,socket
        from server import local_execution_entry as local
        from server.pc10_host_primitives import sha_file,source_digest
        from server.ua_role_service import FIELDS,SCHEMA,SCIENTIFIC_CALLER
        with TemporaryDirectory() as td:
            root=Path(td);admin="S-1-5-21-1000";sid="S-1-5-21-1001"
            exe=root/"paper2simu-ua-role.exe";exe.write_bytes(b"controlled role executable")
            task=Mock();task.Xml="original dynamic role";task.State=3
            task.GetInstances.return_value.Count=0
            args=["--config","$(Arg0)","--config-sha256","$(Arg1)","--administrator-sid",admin]
            action=SimpleNamespace(Type=0,Path=r"C:\site\paper2simu-ua-role.exe",
                Arguments='--config "$(Arg0)" --config-sha256 "$(Arg1)" --administrator-sid '+admin)
            task.Definition.Actions.Count=1;task.Definition.Actions.Item.return_value=action
            task.Definition.Settings.MultipleInstances=2;task.Definition.Settings.Enabled=True
            task.Definition.Principal.UserId=sid
            task.Run.return_value.InstanceGuid="original-instance"
            entry=dict(kind="role",task_name="original-role",service_sid=sid,
                definition_sha256=hashlib.sha256(task.Xml.encode()).hexdigest(),
                executable_sha256=sha_file(exe))
            layout=dict(schema="ua-enrolled-service-layout/1",administrator_sid=admin,
                host_id=socket.gethostname().casefold(),source_sha256=source_digest(),services=[entry])
            lp=root/"layout.json";lp.write_text(json.dumps(layout),encoding="utf-8")
            lr=dict(path=str(lp),sha256=sha_file(lp))
            role=dict.fromkeys(FIELDS)
            role.update(schema=SCHEMA,caller_role=SCIENTIFIC_CALLER,administrator_sid=admin,
                role="A05",role_sid=sid,writer_sid="S-1-5-21-1002",source_sha256=source_digest())
            raw=json.dumps(role).encode();sha=hashlib.sha256(raw).hexdigest()
            rp=root/(sha+".json");rp.write_bytes(raw)
            rr=dict(path=str(rp),sha256=sha)
            com=Mock();com.Dispatch.return_value.GetFolder.return_value.GetTask.return_value=task
            sec=SimpleNamespace(ConvertStringSidToSid=lambda s:s,ConvertSidToStringSid=lambda s:s)
            class SchedulerError(OSError):
                pass
            modules={"win32com":SimpleNamespace(client=com),"win32com.client":com,
                     "pywintypes":SimpleNamespace(com_error=SchedulerError),"win32security":sec}
            with patch.dict(sys.modules,modules),patch.object(local,"_windows_argv",return_value=args), \
                 patch("server.pc10_host_primitives.canonical",return_value=exe):
                protect=lambda p,s:Path(p)
                def start():
                    report=local.ensure_enrolled_services(lr,admin,protect=protect,role_ref=rr)
                    self.assertFalse(report["native_execution_authorized"])
                    self.assertEqual(report["services"][0]["service_identity"],"UNVERIFIED")
                    return report["services"][0]["status"]
                ordinary=local.ensure_enrolled_services(lr,admin,protect=protect)
                self.assertEqual(ordinary["services"][0]["status"],"SERVICE_BLOCKED")
                task.Run.assert_not_called()
                self.assertEqual(start(),"ORIGINAL_SERVICE_START_REQUESTED")
                task.Run.assert_called_once_with((str(rp),sha))
                task.State=4;task.GetInstances.return_value.Count=1
                self.assertEqual(start(),"ORIGINAL_SERVICE_ACTIVE_OR_QUEUED")
                task.Run.assert_called_once_with((str(rp),sha))
                task.State=3;task.GetInstances.return_value.Count=0
                self.assertEqual(start(),"ORIGINAL_SERVICE_START_REQUESTED")
                self.assertEqual(task.Run.call_count,2)
                action.Arguments=action.Arguments.replace('"$(Arg0)"','$(Arg0)')
                self.assertEqual(start(),"SERVICE_BLOCKED")
                self.assertEqual(task.Run.call_count,2)
                action.Arguments='--config "$(Arg0)" --config-sha256 "$(Arg1)" --administrator-sid '+admin
                rp.write_bytes(b"tampered")
                with self.assertRaises(PermissionError):
                    start()
                self.assertEqual(task.Run.call_count,2)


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

    def test_wrong_host_never_contacts_local_scheduler(self):
        client = Mock()
        modules = {"pywintypes": SimpleNamespace(com_error=OSError), "win32com": SimpleNamespace(client=client), "win32com.client": client}
        with patch.dict(sys.modules, modules), patch.object(entry.socket,"gethostname",return_value="controller-host"):
            with self.assertRaisesRegex(PermissionError,"EXECUTION_HOST_MISMATCH"):
                entry.request_registered_run(self.digest,expected_execution_host="resource-host")
            client.Dispatch.assert_not_called()
            result=entry.request_registered_run(self.digest,expected_execution_host="CONTROLLER-HOST")
            self.assertEqual(result["execution_host"],"controller-host")
            self.assertEqual(result["native_execution"],"UNVERIFIED")

    def test_cli_wrong_host_blocks_before_reading_original_policy(self):
        argv=["pc10","progress","--policy","original","--expected-execution-host","resource-host"]
        with patch.object(sys,"argv",argv), patch.object(entry.socket,"gethostname",return_value="controller-host"), patch.object(entry,"LocalPolicy") as policy, contextlib.redirect_stderr(io.StringIO()) as error:
            with self.assertRaises(SystemExit):
                entry.main()
            self.assertIn("EXECUTION_HOST_MISMATCH",error.getvalue())
            policy.assert_not_called()

    def test_pinned_fixed_task_readback_and_no_duplicate_active_action(self):
        import hashlib
        client=Mock()
        modules={"pywintypes":SimpleNamespace(com_error=OSError),"win32com":SimpleNamespace(client=client),"win32com.client":client}
        task=client.Dispatch.return_value.GetFolder.return_value.GetTask.return_value
        task.Xml="<Task>approved fixed action</Task>"
        pin=hashlib.sha256(task.Xml.encode()).hexdigest()
        task.Enabled=True
        task.State=4
        task.Definition.Settings.MultipleInstances=2
        task.GetInstances.return_value=[SimpleNamespace(InstanceGuid="original",State=4)]
        with patch.dict(sys.modules,modules), patch.object(entry.socket,"gethostname",return_value="resource-host"):
            report=entry.inspect_registered_run(self.digest,expected_execution_host="resource-host",expected_task_sha256=pin)
            self.assertEqual(report["instances"],[{"instance":"original","state":4}])
            self.assertFalse(report["native_execution_authorized"])
            active=entry.request_registered_run(self.digest,expected_execution_host="resource-host",expected_task_sha256=pin)
            self.assertEqual(active["status"],"ORIGINAL_REGISTERED_ACTION_ACTIVE")
            task.Run.assert_not_called()
            task.State=3
            task.GetInstances.return_value=[]
            task.Definition.Settings.MultipleInstances=0
            with self.assertRaisesRegex(PermissionError,"SINGLE_INSTANCE"):
                entry.request_registered_run(self.digest,expected_execution_host="resource-host",expected_task_sha256=pin)
            task.Run.assert_not_called()
            task.Definition.Settings.MultipleInstances=2
            task.Xml="<Task>changed</Task>"
            with self.assertRaisesRegex(PermissionError,"DEFINITION_MISMATCH"):
                entry.request_registered_run(self.digest,expected_execution_host="resource-host",expected_task_sha256=pin)
            task.Run.assert_not_called()
            task.Xml="<Task>approved fixed action</Task>"
            result=entry.request_registered_run(self.digest,expected_execution_host="resource-host",expected_task_sha256=pin)
            task.Run.assert_called_once_with(None)
            self.assertEqual(result["status"],"REGISTERED_ACTION_REQUESTED")
            self.assertFalse(result["resubmission_authorized"])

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

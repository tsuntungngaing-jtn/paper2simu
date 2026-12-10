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

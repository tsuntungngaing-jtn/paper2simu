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

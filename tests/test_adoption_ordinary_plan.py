import json
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from server import pc10_adoption as adoption
from server import pc10_native_policy as policy


class OrdinaryPlan(unittest.TestCase):
    def test_readable_draft_does_not_require_elevation(self):
        with TemporaryDirectory() as folder:
            request = Path(folder) / "draft.json"
            raw = json.dumps({"schema": "pc10-native-policy/1"}).encode()
            request.write_bytes(raw)
            with patch.object(adoption.enrollment, "windows_admin",
                              side_effect=policy.ElevationRequired("ordinary token")):
                result = adoption.plan(request)
                self.assertFalse(result["native_execution_authorized"])
                self.assertEqual(result["status"], "DIAGNOSTIC_ONLY")
                self.assertEqual(len(result["bindings"]), 13)
                self.assertIsNone(result["management_window_request"])
                with self.assertRaises(policy.ElevationRequired):
                    adoption.plan(request, receipt=request)
            self.assertEqual(request.read_bytes(), raw)

    def test_protected_validation_error_propagates(self):
        with patch.object(adoption.enrollment, "prepare_registration",
                          side_effect=PermissionError("protected evidence rejected")):
            with self.assertRaisesRegex(PermissionError, "protected evidence rejected"):
                adoption.plan(Path("draft.json"))

"""Offline tests: native observation and adoption, not actual commercial authority."""
import hashlib
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import Mock
from server import comsol_native_observe as native
from server.pc10_adoption import assemble_receipt


class NativeObservation(unittest.TestCase):
    def test_runner_hints_never_claim_a_license(self):
        from unittest.mock import patch
        with TemporaryDirectory() as tmp, patch.dict("os.environ",{"LMCOMSOL_LICENSE_FILE":"private-target"}):
            root=Path(tmp).resolve()
            (root/"license").mkdir()
            (root/"license"/"other.dat").touch()
            hints=native.license_sources(root)
            self.assertIn("LMCOMSOL_LICENSE_FILE",hints["environment_names"])
            self.assertNotIn("private-target",str(hints))
            self.assertFalse(hints["default_file_present"] or hints["query_performed"])
            self.assertEqual(hints["license_type"],"UNVERIFIED")

    def test_native_status_is_only_evidence(self):
        with TemporaryDirectory() as tmp:
            p = Path(tmp).resolve() / "job.status"
            p.write_bytes(b"completed")
            r = native.native_artifact(p)
            self.assertEqual(r["sha256"], hashlib.sha256(b"completed").hexdigest())
            self.assertEqual(r["terminal"], "UNVERIFIED")
            self.assertEqual(r["native_interval"], "UNVERIFIED")

    def test_fixed_license_query_does_not_grant_resource(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            exe = root / "license" / "win64" / "lmutil.exe"
            exe.parent.mkdir(parents=True)
            exe.write_bytes(b"controlled test binary, not executed")
            sha = native.file_evidence(exe)["sha256"]
            runner = Mock(return_value=SimpleNamespace(returncode=0, stdout=b"zero in use", stderr=b""))
            r = native.license_status(root, sha, "1718@licensehost", runner=runner)
            runner.assert_called_once_with([str(exe), "lmstat", "-a", "-c", "1718@licensehost"],
                                           shell=False, capture_output=True, timeout=20, check=False)
            self.assertEqual(r["resource_admission"], "UNVERIFIED")
            self.assertEqual(r["remote_ownership"], "UNVERIFIED")
            with self.assertRaises(ValueError):
                native.license_status(root, "a"*64, "1718@licensehost", runner=runner)
            self.assertEqual(runner.call_count, 1)
            runner.return_value=SimpleNamespace(returncode=0,stdout=b"",stderr=b"FlexNet Licensing error: -13,66")
            result=native.license_status(root,sha,"1718@licensehost",runner=runner)
            self.assertEqual(result["diagnostic"],"NO_SERVER_IN_QUERIED_TARGET")
            self.assertEqual(result["status"],"QUERY_FAILED")
            self.assertEqual(result["resource_admission"],"UNVERIFIED")


class AdoptionShape(unittest.TestCase):
    def test_missing_history_cannot_be_invented(self):
        from server.pc10_enrollment import BINDINGS
        from server.review_authority import content_digest
        p = dict(schema="pc10-native-policy/1", resource_receipt=None, roots=["root"],
                 execution_profile="BASELINE_SINGLE_WRITER", execution_mode="UNATTENDED",
                 strict_required=False, review_requirement="ADVISORY", human_hold=False,
                 independent_veto=False, production={"case_id": None},
                 clock_contract={"case_id": None, "budget_seconds": 14400, "history": None})
        ref = {"path": "retained", "sha256": "a"*64}
        d = dict(schema="pc10-adoption-decision/1", request_sha256="b"*64, host="pc10",
                 administrator_sid="sid", resource_id="original", roots=["root"],
                 disposition="EXCLUSIVE_ADMITTED", observations=[ref],
                 allocation={k: "FIRST" if k in {"enrollment","clock_enrollment"} else k for k in BINDINGS},
                 original_inventory=[ref], clock_contract_ref=ref)
        clock = dict(case_id="P044", budget_seconds=14400, contract_sha256="c"*64, history=[])
        r = assemble_receipt(p,d,clock,request_sha="b"*64,decision_ref=ref,sid="sid",host="pc10")
        self.assertEqual(r["enrollment_binding"]["clock_contract_sha256"], content_digest(clock))
        self.assertIsNone(p["clock_contract"]["history"])
        with self.assertRaises(PermissionError):
            assemble_receipt(p,d,dict(clock,budget_seconds=5),request_sha="b"*64,decision_ref=ref,sid="sid",host="pc10")
        with self.assertRaises(PermissionError):
            assemble_receipt(dict(p,strict_required=True),d,clock,request_sha="b"*64,decision_ref=ref,sid="sid",host="pc10")

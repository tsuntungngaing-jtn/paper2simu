"""RM11 regression: synthetic tests do not launch commercial solvers."""
import hashlib
import importlib.util
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from server.fluent_native_provider import journal_binding, read_saved_scalar
from server.native_first import plan_route

def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()

class JournalTests(unittest.TestCase):
    def setUp(self):
        scratch = tempfile.TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        self.root = Path(scratch.name).resolve()
        exe, journal = self.root/"fluent.exe", self.root/"fixture.jou"
        exe.write_bytes(b"fixture -- never runnable")
        journal.write_bytes(b"/exit yes")
        self.request = dict(executable=exe, executable_sha256=sha(exe), solver_build="fixture",
                            journal=journal, journal_sha256=sha(journal), run_dir=self.root,
                            mode="3ddp", cores=4)

    def test_real_argv_shape_never_launches(self):
        with patch("subprocess.Popen", side_effect=AssertionError("launch attempted")):
            result = journal_binding(**self.request)
        self.assertEqual(result["argv"][1:5], ["3ddp", "-g", "-t4", "-i"])
        self.assertFalse(result["execution_performed"])
        self.assertFalse(result["native_execution_authorized"])
        self.assertEqual(result["hard_deadline"], "NOT_RUN")

    def test_fail_closed_for_edited_recipe(self):
        self.request["journal"].write_bytes(b"changed after review")
        with self.assertRaisesRegex(ValueError, "SHA-256 mismatch"):
            journal_binding(**self.request)

    def test_rejects_wrong_stage_and_untyped_arguments(self):
        for changed in ({"run_dir": self.root.parent}, {"cores": True}, {"mode": "3d -hidden"}):
            with self.subTest(changed=changed), self.assertRaises(ValueError):
                journal_binding(**dict(self.request, **changed))

    def test_never_upgrades_binding_to_verified_hard_deadline(self):
        binding = journal_binding(**self.request)
        route = plan_route(dict(
            solver="fluent", operation="replay", original_job_state="VERIFIED_NOT_SUBMITTED",
            independent_veto=False, writer="A04", clock_phase="OPEN", remaining_seconds=60,
            require_hard_deadline=True, routes={binding["provider"]: {
                "state":"VERIFIED", "operations":["replay"], "evidence_sha256":"0"*64,
                "hard_deadline":binding["hard_deadline"]}}))
        self.assertEqual(route["status"], "BLOCKED")

@unittest.skipUnless(importlib.util.find_spec("h5py"), "optional h5py unavailable")
class ReadbackTests(unittest.TestCase):
    def setUp(self):
        import h5py
        self.h5py = h5py
        scratch = tempfile.TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        root = Path(scratch.name).resolve()
        c, d = root/"s.cas.h5", root/"s.dat.h5"
        self.field = "/results/1/phase-1/faces/SV_T/1"
        with h5py.File(c, "w") as case:
            case.create_group("meshes")
        with h5py.File(d, "w") as data:
            data.create_dataset(self.field, data=[1.,2.,3.,4.])
        self.request = dict(case=c, data=d, field=self.field, start=1, count=2, units="K",
                            manifest=dict(solver_build="fixture",case_sha256=sha(c),data_sha256=sha(d)))

    def test_hash_bound_readback_with_zero_solver_calls(self):
        with patch("subprocess.Popen",side_effect=AssertionError("launch attempted")):
            out = read_saved_scalar(**self.request)
        self.assertEqual((out["min"],out["max"],out["arithmetic_mean"]),(2.,3.,2.5))
        self.assertEqual(out["solver_iterations"],0)
        self.assertFalse(out["solver_execution_performed"])
        self.assertFalse(out["mcp_used"])
        self.assertEqual(sha(self.request["data"]),self.request["manifest"]["data_sha256"])

    def test_rejects_mismatch_invalid_path_and_bounds(self):
        bad = dict(self.request["manifest"],data_sha256="0"*64)
        for changed in ({"manifest":bad},{"field":"arbitrary"},{"count":4}):
            with self.subTest(changed=changed),self.assertRaises(ValueError):
                read_saved_scalar(**dict(self.request,**changed))

    def test_does_not_follow_external_dataset(self):
        d = self.request["data"]
        with self.h5py.File(d,"a") as f:
            del f[self.field]
            f[self.field] = self.h5py.ExternalLink("missing.h5","/unreviewed")
        self.request["manifest"]["data_sha256"]=sha(d)
        with self.assertRaisesRegex(ValueError,"non-local"):
            read_saved_scalar(**self.request)

    def test_values_opt_in_not_geometry_or_science(self):
        self.assertNotIn("stored_values", read_saved_scalar(**self.request))
        out=read_saved_scalar(**self.request,include_values=True)
        self.assertEqual(out["stored_values"],[2.,3.])
        self.assertEqual(out["scientific_status"],"NOT_RUN")

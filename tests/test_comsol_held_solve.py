import hashlib
import tempfile
import unittest
from pathlib import Path
from unittest.mock import MagicMock

from server.comsol_held_solve import HeldComsolSolve


class HeldSolveTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name).resolve()
        self.source = self.root / "source.mph"
        self.source.write_bytes(b"fixture")
        self.output = self.root / "result.mph"
        self.client = MagicMock(standalone=True)
        self.client.models.return_value = []
        self.model = self.client.load.return_value
        self.study = self.model.java.study.return_value
        self.study.getSolverSequences.side_effect = [[], ["sol1"]]
        self.solver = self.model.java.sol.return_value
        self.solver.isEmpty.return_value = False
        self.model.save.side_effect = lambda path: Path(path).write_bytes(b"solved")
        self.adapter = HeldComsolSolve(self.client, model_path=self.source,
                                     mph_sha256=hashlib.sha256(b"fixture").hexdigest(),
                                     study_tag="std1", output_root=self.root, result_path=self.output)


    def test_checkpoint_survives_cleanup_failure(self):
        self.adapter.prepare_held()
        self.adapter.solve_once()
        self.client.remove.side_effect = RuntimeError("worker cleanup failed")
        with self.assertRaisesRegex(RuntimeError, "cleanup failed"):
            self.adapter.save_and_close()
        self.assertEqual(self.output.read_bytes(), b"solved")
        self.assertEqual(self.adapter.state, "checkpointed")


    def test_bad_expression_preserves_other_observations(self):
        import sys
        from contextlib import nullcontext
        from types import SimpleNamespace
        from unittest.mock import patch
        from server.pc10_comsol_worker import save_reopen

        self.adapter.prepare_held()
        self.adapter.solve_once()
        q = dict(dataset_tag="dset1",solution_tag="sol1",unit="K",inner=1,outer=1)
        self.adapter.qoi_readbacks = {"bad":dict(q,expression="undefined"),
                                      "good":dict(q,expression="T")}
        self.study.getSolverSequences.side_effect = None
        self.study.getSolverSequences.return_value = ["sol1"]
        dataset, solution = MagicMock(), MagicMock()
        dataset.tag.return_value = "dset1"
        dataset.properties.return_value = ["solution"]
        dataset.property.return_value = "sol1"
        solution.tag.return_value = "sol1"
        solution.java.isEmpty.return_value = False
        self.model.__truediv__.side_effect = lambda group: [dataset if group=="datasets" else solution]
        self.model.evaluate.side_effect = [ValueError("undefined"),300.]
        stub = SimpleNamespace(lock_input=lambda path:nullcontext())
        with patch.dict(sys.modules,{"server.windows_job":stub}):
            receipt = save_reopen(self.adapter)
        self.assertIn("bad",receipt["qoi_readback_error"])
        self.assertEqual(receipt["qoi_observations"],{"good":{"value":300.,"unit":"K"}})
        self.assertEqual(self.output.read_bytes(),b"solved")
        self.solver.runAll.assert_called_once()

    def test_normal(self):
        self.adapter.prepare_held()
        self.study.createAutoSequences.assert_called_once_with("sol")
        self.solver.runAll.assert_not_called()
        self.adapter.solve_once()
        self.model.save.assert_not_called()
        self.adapter.save_and_close()
        self.assertEqual(self.output.read_bytes(), b"solved")
        self.assertEqual(self.source.read_bytes(), b"fixture")
        self.solver.runAll.assert_called_once()
        with self.assertRaises(RuntimeError):
            self.adapter.solve_once()

    def test_failure_no_replay(self):
        self.adapter.prepare_held()
        self.solver.runAll.side_effect = ValueError("failed native sequence")
        with self.assertRaises(ValueError):
            self.adapter.solve_once()
        with self.assertRaises(RuntimeError):
            self.adapter.save_and_close()
        with self.assertRaises(RuntimeError):
            self.adapter.solve_once()
        self.assertFalse(self.output.exists())

    def test_hash_before_load(self):
        self.source.write_bytes(b"changed")
        with self.assertRaises(ValueError):
            self.adapter.prepare_held()
        self.client.load.assert_not_called()

    def test_preserves_concurrent_output(self):
        self.adapter.prepare_held()
        self.adapter.solve_once()
        self.output.write_bytes(b"existing")
        with self.assertRaises(FileExistsError):
            self.adapter.save_and_close()
        self.assertEqual(self.output.read_bytes(), b"existing")

    def test_refuses_shared_client(self):
        self.client.standalone = False
        with self.assertRaises(RuntimeError):
            self.adapter.prepare_held()
        self.client.load.assert_not_called()

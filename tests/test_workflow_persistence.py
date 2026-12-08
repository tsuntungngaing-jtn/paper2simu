"""Controller persistence regressions, no actual native operation or authority."""
import multiprocessing
from tempfile import TemporaryDirectory
from unittest import TestCase
from server.workflow_state import WorkflowStore, INVALID


def stale_child(root, ready, go, result):
    store = WorkflowStore(root)
    case = store.get("case")
    case["budgets"]["solve_count"] = 99
    ready.set()
    if not go.wait(15):
        result.put("TIMEOUT")
        return
    try:
        store.save(case)
    except INVALID:
        result.put("STALE_REJECTED")
    else:
        result.put("OVERWROTE")


class Persistence(TestCase):
    def test_stale_controller_and_nested_alias_cannot_overwrite(self):
        with TemporaryDirectory() as root:
            first = WorkflowStore(root)
            first.create("case")
            other = WorkflowStore(root)
            detached = first.get("case")
            detached["budgets"]["solve_count"] = 900
            self.assertEqual(first.get("case")["budgets"]["solve_count"], 0)
            first.transition("case", "EVIDENCE_INTAKE")
            case = other.get("case")
            case["budgets"]["solve_count"] = 3
            with self.assertRaisesRegex(INVALID, "snapshot changed"):
                other.save(case)
            self.assertEqual(other.get("case")["budgets"]["solve_count"], 0)
            self.assertEqual(WorkflowStore(root).get("case")["workflow_state"], "EVIDENCE_INTAKE")
            self.assertEqual(WorkflowStore(root).get("case")["budgets"]["solve_count"], 0)

    def test_two_reads_from_same_store_cannot_overwrite_newer_snapshot(self):
        with TemporaryDirectory() as root:
            store = WorkflowStore(root)
            store.create("case")
            a, b = store.get("case"), store.get("case")
            a["budgets"]["solve_count"] = 1
            store.save(a)
            b["budgets"]["solve_count"] = 99
            with self.assertRaisesRegex(INVALID, "snapshot changed"):
                store.save(b)
            with self.assertRaisesRegex(INVALID, "versioned case snapshot"):
                store.save(dict(a))
            a["budgets"]["solve_count"] = 2
            store.save(a)
            self.assertEqual(WorkflowStore(root).get("case")["budgets"]["solve_count"], 2)

    def test_spawned_stale_writer_after_original_update(self):
        with TemporaryDirectory() as root:
            first = WorkflowStore(root)
            first.create("case")
            ctx = multiprocessing.get_context("spawn")
            ready, go, result = ctx.Event(), ctx.Event(), ctx.Queue()
            child = ctx.Process(target=stale_child, args=(root, ready, go, result))
            child.start()
            try:
                self.assertTrue(ready.wait(15))
                case = first.get("case")
                case["budgets"]["solve_count"] = 1
                first.save(case)
                go.set()
                self.assertEqual(result.get(timeout=15), "STALE_REJECTED")
                child.join(15)
                self.assertEqual(child.exitcode, 0)
                resumed = WorkflowStore(root).get("case")
                self.assertEqual(resumed["budgets"]["solve_count"], 1)
            finally:
                go.set()
                if child.is_alive():
                    child.terminate()
                child.join(5)
                result.close()

"""Cross-process Worker protocol tests. The adapter is synthetic; no vendor launch."""
import hashlib
import json
import multiprocessing
import os
from pathlib import Path
import sys
import tempfile
import time
import unittest
from types import SimpleNamespace

from server.pc10_comsol_host import OwnedComsolWorker, ReturnedSolverError
from server.pc10_comsol_worker import serve


def child(pipe, scenario, result_path, hello=None):
    solution = {}

    def solve():
        if scenario == "crash":
            os._exit(7)
        if scenario == "solve_error":
            raise ValueError("controlled numerical error")

        # Keep the numerical interval observable on coarse Windows wall clocks.
        # Midpoint quadrature of x*x on [0, 1] exercises the controlled adapter.
        start = time.monotonic()
        panels = 64
        while True:
            solution["integral"] = sum(((i + 0.5) / panels)**2 for i in range(panels)) / panels
            if time.monotonic() - start >= 0.05:
                break
            panels *= 2

    adapter = SimpleNamespace(
        client=SimpleNamespace(version="6.4", java=SimpleNamespace(getComsolVersion=lambda: "test-build")),
        sequence=SimpleNamespace(tag=lambda: "sol1", runAll=solve), state="held")
    from server.comsol_held_solve import HeldComsolSolve
    adapter.solve_once = HeldComsolSolve.solve_once.__get__(adapter)

    def save(_):
        if scenario == "save_error":
            raise OSError("controlled output failure")
        path = Path(result_path)
        path.write_text(json.dumps(solution), encoding="utf-8")
        data = path.read_bytes()
        return {"result_path": str(path), "result_sha256": hashlib.sha256(data).hexdigest(),
                "reopened_nonempty": bool(data), "controlled_integral": json.loads(data)["integral"]}

    with pipe:
        try:
            if hello is not None:
                from server.pc10_comsol_worker import reply
                reply(pipe, "hello", **hello)
            serve(pipe, prepare_model=lambda req: adapter, save_model=save)
        except (ValueError, OSError):
            return


class ProcessHandle:
    """Own a single synthetic child with no descendants; field uses a Windows Job."""
    def __init__(self, process):
        import time
        self.process = process
        self.pid = process.pid
        self.created_at = time.time()

    def active(self):
        return int(self.process.is_alive())

    def terminate(self):
        self.process.terminate()

    def exit_code(self):
        return self.process.exitcode

    def close(self):
        if self.active():
            self.terminate()
        self.process.join()
        self.process.close()


class LedgerTestWorker(OwnedComsolWorker):
    """Use the actual host protocol with a spawned test adapter and private pipe."""
    def launch(self):
        from server.native_owned_controller import NativeOwnedController
        self.recheck()
        ctx = multiprocessing.get_context("spawn")
        self.connection, writer = ctx.Pipe()
        hello = {"source_sha256": "b"*64, "python": str(self.python)}
        process = ctx.Process(target=child, args=(writer, "normal", self.preparation["result_path"], hello))
        process.start()
        writer.close()
        self.job = ProcessHandle(process)
        self.controller = NativeOwnedController(self.job, job_id=self.row["job_id"],
            operation_id=self.row["operation_id"], native_run_id=self.run_id)
        return {"pid": self.job.pid, "controlled": True}

    def prepare_held(self, record):
        self._send(dict(self.preparation, action="prepare"))
        return self._ok(self._receive("prepare", record))


class WorkerProcess(unittest.TestCase):
    def test_actual_pipe_distinguishes_return_failure_and_missing_ack(self):
        ctx = multiprocessing.get_context("spawn")
        for scenario in ("normal", "solve_error", "save_error", "crash", "denied"):
            with self.subTest(scenario=scenario), tempfile.TemporaryDirectory() as directory:
                output = Path(directory) / "controlled-result"
                host_pipe, child_pipe = ctx.Pipe()
                worker = ctx.Process(target=child, args=(child_pipe, scenario, str(output)))
                worker.start()
                child_pipe.close()
                try:
                    host = OwnedComsolWorker(python=sys.executable,
                        scope={"operation_id": "fixture-op", "model_sha256": "a"*64,
                               "output_root": directory},
                        row={"operation_id": "fixture-op"}, run_id="fixture-run",
                        preparation={"mph_sha256": "a"*64, "output_root": directory},
                        recheck=lambda: None)
                    host.connection = host_pipe
                    host.job = ProcessHandle(worker)
                    host._send({"action": "prepare"})
                    record = lambda kind, payload: None
                    self.assertTrue(host._ok(host._receive("prepare", record))["held"])
                    phases = []
                    def dispatch():
                        host.solve_once(arm=lambda _: phases.append("arm"),
                                        started=lambda _: phases.append("start"),
                                        returned=lambda _: phases.append("return"), record=record)
                    if scenario == "denied":
                        checks = []
                        def recheck():
                            checks.append(True)
                            if len(checks) == 2:
                                raise PermissionError("final observation denied")
                        host.recheck = recheck
                        with self.assertRaisesRegex(PermissionError, "final observation denied"):
                            host.solve_once(arm=lambda _: phases.append("arm"),
                                            before_release=lambda: phases.append("commit"),
                                            started=lambda _: phases.append("start"),
                                            returned=lambda _: phases.append("return"),record=record)
                        self.assertEqual(checks, [True, True])
                        self.assertEqual(phases, ["arm"])
                        host_pipe.close()  # the real held peer sees EOF before release
                    elif scenario == "crash":
                        with self.assertRaises((EOFError, OSError)):
                            dispatch()
                        self.assertEqual(phases, ["arm", "start"])
                        self.assertIsNone(host.call_return)
                    elif scenario == "solve_error":
                        with self.assertRaisesRegex(ReturnedSolverError, "controlled numerical error"):
                            dispatch()
                        self.assertEqual(phases, ["arm", "start", "return"])
                        self.assertEqual(host.call_return["phase"], "call_return")
                        self.assertIs(host.call_return["ok"], False)
                    else:
                        dispatch()
                        self.assertEqual(phases, ["arm", "start", "return"])
                        if scenario == "save_error":
                            with self.assertRaisesRegex(RuntimeError, "controlled output failure"):
                                host.save_and_close(record)
                        else:
                            saved = host.save_and_close(record)
                            self.assertEqual(saved["result_sha256"], hashlib.sha256(output.read_bytes()).hexdigest())
                    self.assertEqual(output.exists(), scenario == "normal")
                    worker.join(10)
                    self.assertEqual(worker.exitcode, 7 if scenario == "crash" else 0)
                finally:
                    host_pipe.close()
                    if worker.is_alive():
                        worker.terminate()
                    worker.join()
                    worker.close()

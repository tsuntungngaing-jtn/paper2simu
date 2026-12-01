import os
import sys
from pathlib import Path
import time
import unittest

from server.native_owned_controller import NativeOwnedController


@unittest.skipUnless(os.name == "nt", "requires actual Windows Job Object")
class ControllerTest(unittest.TestCase):
    def test_stop_only_original_handle_and_observe_exit(self):
        from server.windows_job import OwnedJob
        root = Path(sys.executable).parent
        jobs = []
        try:
            for _ in range(2):
                job = OwnedJob([sys.executable, "-c", "import time; time.sleep(30)"],
                               root, before_create=lambda: None)
                jobs.append(job)
                job.resume()
            control = NativeOwnedController(jobs[0], job_id="test-job", operation_id="test-op",
                                            native_run_id="test-run")
            scope = {"operation_id": "test-op"}
            row = dict(scope, job_id="test-job")
            with self.assertRaises(ValueError):
                control.owned_stop("wrong-job", "test-run")
            with self.assertRaises(ValueError):
                control.verify_terminal(scope, row, "test-run")
            control.owned_stop("test-job", "test-run")
            until = time.monotonic() + 5
            while jobs[0].active() and time.monotonic() < until:
                time.sleep(.01)
            proof = control.verify_terminal(scope, row, "test-run")
            self.assertEqual(proof["exit_code"], 124)
            self.assertGreaterEqual(proof["exit_observed_ns"], proof["stop_requested_ns"])
            self.assertEqual(control.verify_terminal(scope, row, "test-run"), proof)
            self.assertEqual(jobs[1].active(), 1)
        finally:
            for job in jobs:
                try:
                    job.terminate()
                    until = time.monotonic() + 5
                    while job.active() and time.monotonic() < until:
                        time.sleep(.01)
                finally:
                    job.close()

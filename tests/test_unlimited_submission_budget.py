"""Preserve operational concurrency, window and historical counts with unlimited total."""
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from server.runtime import Runtime

class UnlimitedSubmissionTests(unittest.TestCase):
    def check(self,cap,active=0,expired=False):
        with tempfile.TemporaryDirectory() as tmp, patch.dict(os.environ,{
                "COMSOL_MAX_SUBMISSIONS":cap,"COMSOL_MAX_ACTIVE_JOBS":"1",
                "COMSOL_SUBMISSION_WINDOW_SECONDS":"3600"},clear=False):
            runtime=Runtime(output_root=Path(tmp).resolve())
            try:
                runtime.jobs["fixture"]={}
                if expired:
                    runtime.started_at-=7200
                return runtime._submission_budget(active)
            finally:
                runtime.executor.shutdown()
    def test_unlimited_preserves_used(self):
        budget=self.check("unlimited")
        self.assertTrue(budget["can_submit"])
        self.assertEqual(budget["submissions"],{"used":1,"limit":None,"remaining":None})
    def test_concurrency_and_window_still_block(self):
        self.assertIn("ACTIVE_JOB_LIMIT_REACHED",self.check("unlimited",active=1)["block_reasons"])
        self.assertIn("SUBMISSION_WINDOW_EXPIRED",self.check("unlimited",expired=True)["block_reasons"])
    def test_finite_and_invalid_config(self):
        self.assertIn("TOTAL_SUBMISSION_LIMIT_REACHED",self.check("1")["block_reasons"])
        for cap in ("0","-1","inf","none",""):
            self.assertIn("INVALID_SUBMISSION_BUDGET",self.check(cap)["block_reasons"])

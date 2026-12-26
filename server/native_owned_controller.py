"""Resource-host callbacks over an already admitted Windows Job Object.

Only the host that performed the admitted launch may construct this binding.
Retain the handle until terminal proof is consumed; persist and authenticate
the evidence separately. This is not a worker launcher.
"""
import threading
import time

from .review_authority import content_digest


class NativeOwnedController:
    def __init__(self, job, *, job_id, operation_id, native_run_id, now_ns=time.time_ns):
        if not all(isinstance(x, str) and x.strip() for x in (job_id, operation_id, native_run_id)):
            raise ValueError("original operation, claim and run required")
        self.now_ns = now_ns
        self.job = job
        self.job_id = job_id
        self.operation_id = operation_id
        self.native_run_id = native_run_id
        self.lock = threading.Lock()
        self.stop_requested_ns = None
        self.proof = None

    def owned_stop(self, job_id, native_run_id):
        if (job_id, native_run_id) != (self.job_id, self.native_run_id):
            raise ValueError("original owned run required")
        with self.lock:
            if self.job.active():
                if self.stop_requested_ns is None:
                    self.stop_requested_ns = self.now_ns()
                self.job.terminate()

    def verify_terminal(self, scope, row, native_run_id):
        if (scope["operation_id"], row["operation_id"], row["job_id"], native_run_id) != (
                self.operation_id, self.operation_id, self.job_id, self.native_run_id):
            raise ValueError("terminal identity mismatch")
        with self.lock:
            if self.job.active():
                raise ValueError("owned process tree still active")
            if self.proof is None:
                evidence = dict(job_id=self.job_id, operation_id=self.operation_id,
                                native_run_id=self.native_run_id, pid=self.job.pid,
                                created_at=self.job.created_at, active_processes=0,
                                stop_requested_ns=self.stop_requested_ns,
                                exit_observed_ns=self.now_ns(), exit_code=self.job.exit_code())
                self.proof = dict(evidence, evidence_sha256=content_digest(evidence))
            return dict(self.proof)

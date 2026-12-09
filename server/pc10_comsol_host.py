"""Job-owned host for the fixed standalone worker; no generic execution RPC."""
import json
import os
from pathlib import Path
import time
from uuid import uuid4


class ReturnedSolverError(RuntimeError):
    """Explicit failure of the original solver call after its return was observed."""


class OwnedComsolWorker:
    route = "comsol_java_mph"

    def __init__(self, *, python, scope, row, run_id, preparation, recheck):
        self.python = Path(python).resolve(strict=True)
        self.scope, self.row = dict(scope), dict(row)
        self.run_id, self.preparation = run_id, dict(preparation)
        if (row["operation_id"] != scope["operation_id"]
                or preparation["mph_sha256"] != scope["model_sha256"]
                or Path(preparation["output_root"]) != Path(scope["output_root"])):
            raise PermissionError("original operation/model/root binding required")
        self.recheck = recheck
        self.job = self.connection = self.controller = None
        self.events = []
        self.call_return = None
        # Optional enrolled host resource observation. No new process or
        # replacement for independent deadline protection.
        self.observe_live = None

    def launch(self):
        import pywintypes
        import win32api, win32con, win32event, win32file, win32pipe, win32security
        from multiprocessing.connection import PipeConnection
        from .a04_windows_peer import _pid, local_process_identity
        from .native_owned_controller import NativeOwnedController
        from .windows_job import OwnedJob
        if self.job is not None:
            raise ValueError("original worker already launched")
        name = r"\\.\pipe\P2S-Native-" + uuid4().hex
        token = win32security.OpenProcessToken(win32api.GetCurrentProcess(), win32con.TOKEN_QUERY)
        try:
            sid = win32security.GetTokenInformation(token, win32security.TokenUser)[0]
        finally:
            token.Close()
        acl = win32security.ACL()
        acl.AddAccessAllowedAce(win32security.ACL_REVISION, win32con.GENERIC_ALL, sid)
        sa = pywintypes.SECURITY_ATTRIBUTES()
        sa.SECURITY_DESCRIPTOR.SetSecurityDescriptorDacl(True, acl, False)
        pipe = win32pipe.CreateNamedPipe(
            name, win32pipe.PIPE_ACCESS_DUPLEX | 0x80000 | win32file.FILE_FLAG_OVERLAPPED,
            win32pipe.PIPE_TYPE_MESSAGE | win32pipe.PIPE_READMODE_MESSAGE | 0x8,
            1, 65536, 65536, 0, sa)
        event = win32event.CreateEvent(None, True, False, None)
        ov = pywintypes.OVERLAPPED()
        ov.hEvent = event
        try:
            win32pipe.ConnectNamedPipe(pipe, ov)
            self.job = OwnedJob([str(self.python), "-I", "-m", "server.pc10_comsol_worker",
                                 "--pipe", name, "--host-pid", str(os.getpid())],
                                self.python.parent, before_create=self.recheck)
            self.controller = NativeOwnedController(self.job, job_id=self.row["job_id"],
                native_run_id=self.run_id, operation_id=self.row["operation_id"])
            self.identity = local_process_identity(self.job.pid)
            self.recheck()
            self.job.resume()
            ready = win32event.WaitForMultipleObjects([event, self.job.process], False, 30000)
            if ready != win32event.WAIT_OBJECT_0:
                raise RuntimeError("dedicated worker did not connect")
            win32file.GetOverlappedResult(pipe, ov, True)
            if _pid(pipe) != self.job.pid or local_process_identity(self.job.pid) != self.identity:
                raise PermissionError("unexpected pipe peer")
            self.connection = PipeConnection(pipe.Detach())
            return dict(self.identity)
        finally:
            if self.connection is None:
                pipe.Close()
            event.Close()

    def _send(self, data):
        self.connection.send_bytes(json.dumps(data, allow_nan=False).encode())

    def _receive(self, action, record):
        next_observation = time.monotonic() + 2.0
        while not self.connection.poll(.2):
            if self.job.active() == 0:
                raise EOFError("owned worker exited before response")
            if action != "exit" and self.observe_live is not None and time.monotonic() >= next_observation:
                self.observe_live()
                next_observation = time.monotonic() + 2.0
        response = json.loads(self.connection.recv_bytes(65536))
        if (not isinstance(response, dict) or response.get("worker_pid") != self.job.pid
                or response.get("action") != action or type(response.get("at_ns")) is not int
                or type(response.get("monotonic_ns")) is not int):
            raise RuntimeError("unexpected worker observation")
        self.events.append(response)
        record("worker_" + action, response)
        return response

    @staticmethod
    def _ok(response):
        if response.get("ok") is not True:
            raise RuntimeError("native worker error: " + str(response.get("error", response)))
        return response

    def hello(self, record):
        return self._ok(self._receive("hello", record))

    def prepare_held(self, record):
        from .windows_job import lock_input
        with lock_input(self.preparation["model_path"]):
            self._send(dict(self.preparation, action="prepare"))
            return self._ok(self._receive("prepare", record))

    def solve_once(self, *, arm, started, returned, record, before_release=None):
        nonce = uuid4().hex
        self._send({"action": "solve", "nonce": nonce})
        ready = self._ok(self._receive("solve", record))
        if ready.get("phase") != "ready" or ready.get("nonce") != nonce:
            raise RuntimeError("original held solve not ready")
        self.recheck()
        arm(ready)  # durable host intent + watchdog, BEFORE sending release
        self.recheck()
        if before_release is not None:
            before_release()
        self._send({"action": "release", "nonce": nonce})
        observed = self._ok(self._receive("solve", record))
        if observed.get("phase") != "call_started" or observed.get("nonce") != nonce:
            raise RuntimeError("original solver call start not observed")
        started(observed)
        response = self._receive("solve", record)
        if (response.get("nonce") != nonce or response.get("phase") != "call_return"
                or type(response.get("ok")) is not bool
                or type(response.get("call_start_ns")) is not int
                or type(response.get("call_end_ns")) is not int
                or not observed["at_ns"] <= response["call_start_ns"] <= response["call_end_ns"] <= response["at_ns"]):
            raise RuntimeError("original solver call return not observed")
        self.call_return = response
        returned(response)  # retain a real call end even on a solver exception
        if response.get("phase") == "call_return" and response.get("ok") is False:
            raise ReturnedSolverError("native worker error: " + str(response.get("error", response)))
        return self._ok(response)

    def save_and_close(self, record):
        self._send({"action": "save"})
        saved = self._ok(self._receive("save", record))
        self._send({"action": "exit"})
        self._ok(self._receive("exit", record))
        return saved

    def close(self):
        if self.connection is not None:
            self.connection.close()
            self.connection = None
        if self.job is not None:
            self.job.close()

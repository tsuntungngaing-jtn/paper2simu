"""Official COMSOL Java lifecycle for a trusted host. No vendor or MCP Python imports."""
import csv
import hashlib
import json
import math
import os
from pathlib import Path
import re
import secrets
import subprocess
import tempfile
from threading import Timer
import time

from scripts.check_comsol_java import compile_worker, fingerprint, java_environment, sources, tools
from .native_execution_bridge import execute_enrolled
from .native_first import digest
from .review_authority import require_verified

ROUTE = "comsol_java_api"


def file_hash(path):
    h = hashlib.sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            h.update(block)
    return h.hexdigest()


def consistent(a,b):
    """Existing CSV round-trip check, unrelated to solution accuracy."""
    return math.isfinite(a) and math.isfinite(b) and abs(a-b) <= 1e-10 * max(1,abs(a))


def read_results(folder):
    mph = folder / "model.mph"
    csv_path = folder / "results.csv"
    for p in (mph, csv_path):
        if p.resolve(strict=True) != p or not p.is_file() or p.stat().st_size == 0:
            raise ValueError("missing or indirect output")
    values = {}
    with csv_path.open(encoding="utf-8", newline="") as stream:
        rows = csv.reader(stream, strict=True)
        if next(rows, []) != ["quantity","computed","reopened"]:
            raise ValueError("invalid result columns")
        for name, computed, reopened in rows:
            a, b = float(computed), float(reopened)
            if (not re.fullmatch(r"[A-Za-z][A-Za-z0-9_]{0,79}", name) or name in values
                    or not consistent(a,b)):
                raise ValueError("invalid or inconsistent result")
            values[name] = {"computed":a,"reopened":b}
    if not values:
        raise ValueError("empty result")
    edit_ref = folder / "edit-copy.txt"
    if edit_ref.resolve(strict=True) != edit_ref:
        raise ValueError("indirect edit record")
    relative = Path(edit_ref.read_text(encoding="utf-8"))
    edited = folder / relative
    if (relative.is_absolute() or edited.resolve(strict=True) != edited
            or not edited.is_relative_to(folder) or edited.suffix != ".mph"
            or not edited.is_file() or edited.samefile(mph) or not edited.stat().st_size):
        raise ValueError("distinct private edit copy required")
    original_hash, copy_hash = file_hash(mph), file_hash(edited)
    if original_hash == copy_hash:
        raise ValueError("unchanged edit copy")
    return {"folder":str(folder), "mph_sha256":original_hash,
            "edit_check_path":str(relative), "edit_check_sha256":copy_hash,
            "csv_sha256":file_hash(csv_path), "quantities":values,
            "desktop_edit":"NOT_RUN", "scientific_status":"NOT_RUN"}


class JavaWorker:
    """One child, one held study. The resource host owns termination and fencing."""
    route = ROUTE

    def __init__(self, bridge, scope, run_id, root, cores, files, bind_owned):
        self.bridge, self.scope, self.run_id = bridge, dict(scope), run_id
        self.root, self.cores, self.files = root, cores, files
        self.bind_owned = bind_owned
        self.key = secrets.token_hex(16)
        self.phase, self.process, self.result = "new", None, None
        self.folder = None
        self.deadline = None

    def record(self, phase):
        with (self.folder / "events.jsonl").open("a",encoding="utf-8") as log:
            log.write(json.dumps(dict(phase=phase, time_ns=time.time_ns(),
                operation=self.scope["operation_id"], run=self.run_id,
                pid=self.process.pid if self.process else None))+"\n")
            log.flush()
            os.fsync(log.fileno())

    def send(self, command):
        self.process.stdin.write((command+" "+self.key+"\n").encode("ascii"))
        self.process.stdin.flush()

    def receive(self, phase):
        expected = ("P2S "+phase+" "+self.key).encode("ascii")
        with (self.folder/"stdout.log").open("ab") as log:
            while True:
                line = self.process.stdout.readline(65536)
                if not line:
                    raise RuntimeError("worker exited before "+phase+"; inspect native.log")
                if line.startswith(b"P2S "):
                    if line.rstrip(b"\r\n") != expected:
                        raise RuntimeError("unexpected worker phase or identity")
                    self.record(phase)
                    return
                log.write(line)

    def claim(self, phase):
        self.bridge._claim(phase)

    def bind_child(self):
        return self.bind_owned(self.process,dict(self.bridge._row),self.run_id)

    def now_ns(self):
        return self.bridge.now_ns()

    def stop(self):
        self.bridge._stop()

    def prepare_held(self):
        if self.phase != "new":
            raise RuntimeError("worker cannot be replayed")
        self.phase = "preparing"
        parent = Path(self.scope["output_root"])
        self.folder = Path(tempfile.mkdtemp(prefix="comsol-",dir=parent)).resolve(strict=True)
        if self.folder.parent != parent:
            raise PermissionError("output directory changed")
        self.record("PREPARING")
        classes = self.folder / "source"
        classes.mkdir()
        cmd = compile_worker(self.root, classes, self.files)
        if "phase" in getattr(self,"transient",{}):
            from scripts.check_comsol_java import phase_classpath
            self.phase_cp = cmd[-1] = phase_classpath(self.root,classes)
        self.claim("launching")
        self.recheck()
        with (self.folder / "native.log").open("xb") as log:
            self.process = subprocess.Popen(cmd+["NativeComsol","worker"], cwd=self.folder,
                env=java_environment(self.root,self.cores),stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,stderr=log,creationflags=getattr(subprocess,"CREATE_NO_WINDOW",0))
        # The child cannot initialize COMSOL until the owner has bound its process handle.
        if self.bind_child() is not True:
            raise PermissionError("owned process registration failed")
        self.recheck()
        # Bound preparation and saving as well as the bridge's solve timer.
        self.deadline = Timer(max(0, self.scope["expires_ns"] - self.now_ns()) / 1e9,
                              self.stop)
        self.deadline.daemon = True
        self.deadline.start()
        self.process.stdin.write((self.key+"\n").encode("ascii"))
        self.record("INITIALIZATION_AND_MODEL_BUILD_REQUESTED")
        self.send("PREPARE")
        self.receive("HELD")
        self.record("BUILD_HELD")
        self.phase = "held"

    def recheck(self):
        if self.bridge.now_ns() >= self.scope["expires_ns"] or self.bridge._stop_attempted:
            raise PermissionError("grant expired or stopped")
        require_verified(self.bridge.authority,"comsol_java_lifecycle",
                         {"scope":dict(self.scope),"root":str(self.root),
                          "cores":self.cores,"source_sha256":fingerprint(self.files)})

    def solve_once(self):
        if self.phase != "held":
            raise RuntimeError("held study required")
        self.claim("running")
        self.recheck()
        self.phase = "solving"
        self.send("SOLVE")
        self.receive("RETURNED")
        self.phase = "returned"

    def save_and_close(self):
        if self.phase != "returned":
            raise RuntimeError("solver return required")
        self.claim("running")
        self.recheck()
        self.phase = "saving"
        self.send("SAVE")
        self.receive("REOPENED")
        if self.process.wait(timeout=60) != 0:
            raise RuntimeError("worker failed on shutdown")
        self.result = read_results(self.folder)
        self.phase = "closed"
        self.record("CLOSED")

    def close_pipes(self):
        if self.deadline:
            self.deadline.cancel()
            self.deadline.join()
        if self.process:
            for stream in (self.process.stdin,self.process.stdout):
                try:
                    stream.close()
                except OSError:
                    pass


def execute_java(*, bridge, scope, native_run_id, capability_receipt, root, cores, bind_owned):
    """Host API. Authorization must cover the concrete source, entitlement and edit copy."""
    root = Path(root).resolve(strict=True)
    files = sources()
    identity = fingerprint(files)
    if (scope.get("solver") != "comsol" or scope.get("operation") != "solve"
            or scope.get("route") != ROUTE or scope.get("model_sha256") != identity
            or capability_receipt.get("lifecycle_sha256") != identity
            or not digest(capability_receipt.get("host_binding_sha256"))
            or not callable(bind_owned)):
        raise PermissionError("expected enrolled official API lifecycle and frozen model source")
    tools(root)
    java_environment(root,cores)
    adapter = JavaWorker(bridge,scope,native_run_id,root,cores,files,bind_owned)
    adapter.recheck()
    try:
        outcome = execute_enrolled(bridge,dict(scope),native_run_id=native_run_id,
                                   capability_receipt=capability_receipt,adapter=adapter)
        if outcome.get("stop_requested") or outcome.get("resource_retained") is not False:
            raise RuntimeError("native completion unresolved")
        result = dict(outcome, native_outputs=adapter.result)
        with (adapter.folder/"receipt.json").open("x",encoding="utf-8") as stream:
            json.dump(result, stream, allow_nan=False, indent=2)
        return result
    finally:
        adapter.close_pipes()

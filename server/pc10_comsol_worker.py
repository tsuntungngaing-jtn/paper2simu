"""Fixed-command standalone COMSOL worker for the local native supervisor.

Only the original Job-owned process and its actual launching pipe server are
accepted. A ready message does not start the solver. The host must arm its
deadline and send the matching one-time release. Call-boundary evidence is
not a claim about internal numerical-solver phases.
"""
import argparse
from contextlib import contextmanager
import ctypes
from ctypes import wintypes
import hashlib
import json
import os
from pathlib import Path
import re
import sys
import time
from multiprocessing.connection import Client

from .comsol_held_solve import HeldComsolSolve

PREPARE = {"action", "model_path", "mph_sha256", "study_tag", "output_root",
           "result_path", "version", "cores", "progress_path"}


def verify_host(pipe, expected_pid):
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    peer = kernel.GetNamedPipeServerProcessId
    peer.argtypes = [wintypes.HANDLE, ctypes.POINTER(wintypes.ULONG)]
    peer.restype = wintypes.BOOL
    pid = wintypes.ULONG()
    if not peer(pipe.fileno(), ctypes.byref(pid)):
        raise ctypes.WinError(ctypes.get_last_error())
    if pid.value != expected_pid or os.getppid() != expected_pid:
        raise PermissionError("unexpected launching pipe server")
    in_job = wintypes.BOOL()
    probe = kernel.IsProcessInJob
    probe.argtypes = [wintypes.HANDLE, wintypes.HANDLE, ctypes.POINTER(wintypes.BOOL)]
    probe.restype = wintypes.BOOL
    if not probe(wintypes.HANDLE(-1), None, ctypes.byref(in_job)) or not in_job.value:
        raise PermissionError("worker is not in its owned Job Object")


def receive(pipe):
    data = json.loads(pipe.recv_bytes(65536))
    if not isinstance(data, dict):
        raise ValueError("object request required")
    return data


def reply(pipe, action, ok=True, **fields):
    data = dict(fields, action=action, ok=ok, worker_pid=os.getpid(),
                at_ns=time.time_ns(), monotonic_ns=time.perf_counter_ns())
    pipe.send_bytes(json.dumps(data, allow_nan=False).encode())


def prepare(req):
    import mph
    from .windows_job import lock_input
    if set(req) not in (PREPARE, PREPARE | {"parameter_updates", "qoi_readbacks"}):
        raise ValueError("exact prepare request required")
    if (not isinstance(req["version"], str)
            or not re.fullmatch(r"[0-9]+\.[0-9]+", req["version"])
            or type(req["cores"]) is not int
            or not 1 <= req["cores"] <= (os.cpu_count() or 1)):
        raise ValueError("actual installed version and bounded core count required")
    root = Path(req["output_root"]).resolve(strict=True)
    progress = Path(req["progress_path"])
    if (not progress.is_absolute() or progress.parent.resolve(strict=True) != progress.parent
            or not progress.is_relative_to(root) or os.path.lexists(progress)):
        raise ValueError("fresh progress log in approved output root required")
    client = mph.Client(host="localhost", port=None, cores=req["cores"], version=req["version"])
    if not client.standalone or client.version != req["version"]:
        raise RuntimeError("dedicated standalone client/version mismatch")
    adapter = HeldComsolSolve(client, model_path=req["model_path"], mph_sha256=req["mph_sha256"],
                             study_tag=req["study_tag"], output_root=req["output_root"],
                             result_path=req["result_path"])
    # Actual vendor progress bytes are retained, not interpreted as numerical
    # start/stop timestamps merely because a log exists.
    client.java.showProgress(str(progress))
    with lock_input(adapter.source):
        adapter.prepare_held()
    adapter.parameter_readback = {}
    adapter.qoi_readbacks = req.get("qoi_readbacks",{})
    updates = req.get("parameter_updates",{})
    if updates:
        group = adapter.model.java.param()
        names = {str(x) for x in group.varnames()}
        for name,expression in updates.items():
            if name not in names or not re.fullmatch(r"[A-Za-z][A-Za-z0-9_]{0,127}",name):
                raise ValueError("candidate must bind existing native parameter")
            if not isinstance(expression,str) or not re.fullmatch(r"[-+0-9.eE]+(?:\[[A-Za-z0-9_*/^(). -]+\])?",expression):
                raise ValueError("bounded numeric parameter expression required")
            group.set(name,expression)
            adapter.parameter_readback[name] = str(group.get(name))
        if adapter.parameter_readback != updates:
            raise RuntimeError("native candidate parameter readback differs")
    return adapter


def save_reopen(adapter):
    from .windows_job import lock_input
    adapter.save_and_close()
    observations = {}
    readback_error = None
    with lock_input(adapter.target):
        model = adapter.client.load(str(adapter.target))
        try:
            tags = list(model.java.study(adapter.study_tag).getSolverSequences("SolverSequence"))
            if len(tags) != 1 or model.java.sol(str(tags[0])).isEmpty():
                raise RuntimeError("reopened study lacks a nonempty solution")
            expected = getattr(adapter,"parameter_readback",{})
            if expected and any(str(model.java.param().get(k)) != v for k,v in expected.items()):
                raise RuntimeError("reopened candidate parameter readback differs")
            if getattr(adapter,"qoi_readbacks",{}):
                import math
                import numpy as np
                from .comsol_native_provider import _one
                errors = []
                for qid,q in adapter.qoi_readbacks.items():
                    try:
                        dataset = _one(model/"datasets",q["dataset_tag"])
                        solution = _one(model/"solutions",q["solution_tag"])
                        props = dataset.properties()
                        key = "solution" if "solution" in props else "data" if "data" in props else None
                        if key is None or dataset.property(key) != q["solution_tag"] or solution.java.isEmpty():
                            raise ValueError("QoI dataset does not bind requested nonempty solution")
                        if str(tags[0]) != q["solution_tag"]:
                            raise ValueError("QoI does not bind solved study")
                        value = np.asarray(model.evaluate(q["expression"],unit=q["unit"],dataset=dataset,
                            inner=[q["inner"]],outer=q["outer"]))
                        if value.size != 1 or value.dtype.kind not in "fiu" or not math.isfinite(float(value.item())):
                            raise ValueError("expected finite real scalar")
                        observations[qid] = {"value":float(value.item()),"unit":q["unit"]}
                    except Exception as exc:
                        errors.append(f"{qid}: {exc}"[:512])
                readback_error = " | ".join(errors)[:4096] or None
        finally:
            adapter.client.remove(model)
        with adapter.target.open("rb") as f:
            h = hashlib.sha256()
            for block in iter(lambda: f.read(1024 * 1024), b""):
                h.update(block)
            sha = h.hexdigest()
    return {"result_path": str(adapter.target), "result_sha256": sha,
            "solver_tag": str(tags[0]), "reopened_nonempty": True,
            "parameter_readback": getattr(adapter,"parameter_readback",{}),
            "qoi_observations": observations, "qoi_readback_error": readback_error}


@contextmanager
def measured_call(evidence):
    """Use the same high-resolution counter as the host call-window timer."""
    evidence["call_start_ns"] = time.time_ns()
    evidence["call_start_mono_ns"] = time.perf_counter_ns()
    try:
        yield
    finally:
        evidence["call_end_ns"] = time.time_ns()
        evidence["call_end_mono_ns"] = time.perf_counter_ns()
        evidence["phase"] = "call_return"


def serve(pipe, prepare_model=prepare, save_model=save_reopen):
    expected = "prepare"
    adapter = None
    action = "invalid"
    evidence = {}
    try:
        while True:
            req = receive(pipe)
            action = req.get("action")
            evidence = {}
            if action == "exit" and set(req) == {"action"}:
                reply(pipe, action)
                return
            if action != expected:
                raise RuntimeError("unexpected/replayed action")
            if action == "prepare":
                adapter = prepare_model(req)
                reply(pipe, action, held=True, comsol_version=adapter.client.version,
                      vendor_build=str(adapter.client.java.getComsolVersion()),
                      solver_tag=str(adapter.sequence.tag()),
                      parameter_readback=getattr(adapter,"parameter_readback",{}) if isinstance(getattr(adapter,"parameter_readback",None),dict) else {})
                expected = "solve"
            elif action == "solve":
                if set(req) != {"action", "nonce"} or not isinstance(req["nonce"], str) or not re.fullmatch(r"[0-9a-f]{32}", req["nonce"]):
                    raise ValueError("one-time solve nonce required")
                nonce = req["nonce"]
                reply(pipe, action, phase="ready", nonce=nonce)
                release = receive(pipe)
                if release != {"action": "release", "nonce": nonce}:
                    raise PermissionError("no matching host release; solve not called")
                reply(pipe, action, phase="call_started", nonce=nonce)
                evidence["nonce"] = nonce
                adapter.solve_once(measured_call(evidence))
                reply(pipe, action, **evidence)
                expected = "save"
            elif action == "save":
                if set(req) != {"action"}:
                    raise ValueError("unexpected save arguments")
                reply(pipe, action, **save_model(adapter))
                expected = "exit"
    except Exception as exc:
        if isinstance(exc, EOFError) and evidence.get("phase") != "call_return":
            return
        reply(pipe, action, False, error_type=type(exc).__name__,
              error=str(exc)[:8192], **evidence)
        raise


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--pipe", required=True)
    parser.add_argument("--host-pid", required=True, type=int)
    args = parser.parse_args()
    if not re.fullmatch(r"\\\\\.\\pipe\\P2S-Native-[0-9a-f]{32}", args.pipe) or args.host_pid <= 0:
        parser.error("exact local pipe and launching host PID required")
    with Client(args.pipe, family="AF_PIPE", authkey=None) as pipe:
        verify_host(pipe, args.host_pid)
        from .pc10_native_policy import source_digest
        reply(pipe, "hello", source_sha256=source_digest(),
              python=str(Path(sys.executable).resolve(strict=True)))
        serve(pipe)


if __name__ == "__main__":
    main()

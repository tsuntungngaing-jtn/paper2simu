"""Held COMSOL study runner for an admitted dedicated standalone worker.

The resource host owns admission, actual phase observations, watchdog and
terminal proof. This component never launches a worker or certifies the
internal numerical-solver boundary. Removing a model is not process exit.
"""
import os
import tempfile
from contextlib import nullcontext
from pathlib import Path

from .comsol_native_provider import TAG
from .native_artifact import checked_file, verify_stream


class HeldComsolSolve:
    route = "comsol_java_mph"

    def __init__(self, client, *, model_path, mph_sha256, study_tag, output_root, result_path):
        self.client = client
        self.source = checked_file(model_path, ".mph", mph_sha256)
        self.sha256 = mph_sha256
        if not isinstance(study_tag, str) or not TAG.fullmatch(study_tag):
            raise ValueError("expected explicit study tag")
        self.study_tag = study_tag
        self.target = Path(result_path)
        root = Path(output_root).resolve(strict=True)
        if (not self.target.is_absolute() or self.target.suffix.lower() != ".mph"
                or self.target.parent.resolve(strict=True) != self.target.parent
                or not self.target.is_relative_to(root) or self.target.exists()):
            raise ValueError("new MPH path in admitted output directory required")
        self.state = "new"

    def prepare_held(self):
        if self.state != "new" or self.client.standalone is not True or self.client.models():
            raise RuntimeError("fresh dedicated standalone worker required")
        self.state = "preparing"
        with self.source.open("rb") as stream:
            verify_stream(stream, self.sha256)
            self.model = self.client.load(str(self.source))
            verify_stream(stream, self.sha256)
        api = self.model.java
        study = api.study(self.study_tag)
        tags = list(study.getSolverSequences("SolverSequence"))
        if not tags:
            study.createAutoSequences("sol")
            tags = list(study.getSolverSequences("SolverSequence"))
        if len(tags) != 1:
            raise ValueError("exactly one attached solver sequence required")
        self.sequence = api.sol(str(tags[0]))
        self.state = "held"

    def solve_once(self, boundary=None):
        if self.state != "held":
            raise RuntimeError("one held model required")
        self.state = "running"
        try:
            with boundary if boundary is not None else nullcontext():
                self.sequence.runAll()
        except BaseException:
            self.state = "failed"
            raise
        self.state = "returned"

    def save_and_close(self):
        if self.state != "returned" or self.sequence.isEmpty():
            raise RuntimeError("completed nonempty solver sequence required")
        self.state = "saving"
        with tempfile.TemporaryDirectory(dir=self.target.parent) as staging:
            temporary = Path(staging) / self.target.name
            self.model.save(str(temporary))
            if not temporary.is_file() or not temporary.stat().st_size:
                raise RuntimeError("empty native checkpoint")
            os.link(temporary, self.target)
            self.state = "checkpointed"
            self.client.remove(self.model)
        self.state = "closed"

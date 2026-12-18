"""A04 PyFluent CHT adapter. Host owns launch, deadline and verified mesh mapping.

Only the enrolled host constructs this class. No RPC accepts a session factory,
raw journal, Python source, or arbitrary attribute paths.
"""
import hashlib
from .review_authority import content_digest, require_verified
import math
import os
from uuid import uuid4
from copy import deepcopy
from pathlib import Path

from .native_artifact import checked_file, verify_stream
from .native_execution_bridge import execute_enrolled


def _match(expected, actual):
    if isinstance(expected, dict):
        return isinstance(actual, dict) and all(
            k in actual and _match(v,actual[k]) for k,v in expected.items())
    if isinstance(expected,list):
        return isinstance(actual,list) and len(expected)==len(actual) and all(
            _match(x,y) for x,y in zip(expected,actual))
    if type(expected) in (int,float):
        return type(actual) in (int,float) and math.isclose(expected,actual,rel_tol=1e-9)
    return expected == actual and type(expected) is type(actual)


def _hash(path):
    if path.is_symlink() or not path.is_file() or not path.stat().st_size:
        raise ValueError("missing or empty native output")
    h = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1048576),b""):
            h.update(chunk)
    return h.hexdigest()


def _groups(settings):
    setup = settings.setup
    return {"materials":setup.materials, "zones":setup.cell_zone_conditions,
            "boundaries":setup.boundary_conditions,
            "reports":settings.solution.report_definitions}


class HeldFluentCHT:
    route = "fluent_pyfluent"

    def __init__(self, *, scope, recipe, open_owned, observe_mesh):
        self.scope = deepcopy(scope)
        self.recipe = deepcopy(recipe)
        self.recipe_sha256 = content_digest(recipe)
        self.root = Path(scope["output_root"])
        self.mesh_hash = scope["model_sha256"]
        self.open_owned = open_owned
        self.observe_mesh = observe_mesh
        self.state = "new"
        self.receipt = {"route":self.route,"extraction":"NOT_RUN","acceptance":"NOT_EVALUATED"}
        self.receipt["stages"] = dict(connection="NOT_RUN",build="NOT_RUN",submission="NOT_RUN",
                                      stop="NOT_RUN",save="NOT_RUN",reopen="NOT_RUN")
        if scope["solver"]!="fluent" or scope["route"]!=self.route or scope["operation"]!="solve":
            raise ValueError("wrong Fluent scope")
        if not self.root.is_absolute() or self.root.resolve(strict=True)!=self.root:
            raise ValueError("canonical owned output root required")
        if type(recipe["iterations"]) is not int or recipe["iterations"]<=0:
            raise ValueError("explicit positive iteration count required")

    def _topology(self):
        observed = self.observe_mesh(self.session)
        expected = self.recipe["mesh_facts"]
        for key in ("build","cells","units","bounds","fluid","solid","wall_shadow"):
            if not expected.get(key) or expected[key]!=observed.get(key):
                raise ValueError("mesh/build mismatch: "+key)
        self.receipt["mesh"] = deepcopy(observed)

    def _settings(self, write):
        s = self.session.settings
        r = self.recipe
        if write:
            s.setup.models.energy.enabled.set_state(True)
        if s.setup.models.energy.enabled.get_state() is not True:
            raise ValueError("energy disabled")
        groups = _groups(s)
        for group,parent in groups.items():
            if not r[group]:
                raise ValueError("missing "+group)
            allowed = {"materials":{"fluid","solid"},"zones":{"fluid","solid"},
                       "boundaries":{"wall","velocity_inlet","mass_flow_inlet","pressure_outlet"},
                       "reports":{"flux","surface","volume"}}
            for kind,items in r[group].items():
                if kind not in allowed[group] or not items:
                    raise ValueError("invalid collection")
                collection = getattr(parent,kind)
                for name,spec in items.items():
                    if not spec:
                        raise ValueError("empty setting: "+name)
                    if write:
                        if group in ("reports","materials") and name not in collection.get_object_names():
                            collection[name] = {}
                        collection[name].set_state(spec)
        result = {}
        for group,parent in groups.items():
            for kind,items in r[group].items():
                for name,spec in items.items():
                    state = getattr(parent,kind)[name].get_state()
                    if not _match(spec,state):
                        raise ValueError(f"native mismatch: {group}/{kind}/{name}")
                    result[f"{group}/{kind}/{name}"] = deepcopy(state)
        self.receipt["settings"] = result
        # Version-specific observer must inspect BOTH live sides, not zone names alone.
        self._topology()
        if self.receipt["mesh"].get("coupled_pairs") != r["mesh_facts"]["wall_shadow"]:
            raise ValueError("unconfirmed coupled wall/shadow")

    def prepare_held(self):
        if self.state!="new":
            raise RuntimeError("already prepared")
        if content_digest(self.recipe)!=self.recipe_sha256:
            raise ValueError("recipe changed")
        self.state = "preparing"
        r = self.recipe
        for name in ("prepared.cas.h5","result.cas.h5","result.dat.h5"):
            if os.path.lexists(self.root/name):
                raise FileExistsError(name)
        mesh = checked_file(r["mesh"],(".msh.h5",".msh"),self.mesh_hash)
        with mesh.open("rb") as source:
            verify_stream(source,self.mesh_hash)
            self.session = self.open_owned()
            self.receipt["stages"]["connection"] = "SESSION_RETURNED"
            s = self.session.settings
            s.file.read_mesh(file_name=str(mesh))
            verify_stream(source,self.mesh_hash)
        s.mesh.check()
        self._topology()
        for kind in ("fluid","solid"):
            if set(r["mesh_facts"][kind]) != set(r["zones"].get(kind,{})):
                raise ValueError("zone coverage mismatch")
        for pair in r["mesh_facts"]["wall_shadow"]:
            if len(pair)!=2 or pair[0]==pair[1] or pair[0] not in r["boundaries"].get("wall",{}):
                raise ValueError("missing coupled primary wall")
        if not any(k in r["boundaries"] for k in ("velocity_inlet","mass_flow_inlet")) or "pressure_outlet" not in r["boundaries"]:
            raise ValueError("explicit inlet and outlet required for this CHT route")
        self._settings(True)
        path = self.root/"prepared.cas.h5"
        s.file.write_case(file_name=str(path))
        self.receipt["prepared_sha256"] = _hash(path)
        self.receipt["stages"]["build"] = "PREPARED"
        self.state = "held"

    def solve_once(self):
        if self.state!="held":
            raise RuntimeError("one held case required")
        if content_digest(self.recipe)!=self.recipe_sha256:
            raise ValueError("recipe changed")
        self.state = "running"
        solution = self.session.settings.solution
        solution.initialization.hybrid_initialize()
        self.receipt["stages"]["submission"] = "CALL_STARTED"
        solution.run_calculation.iterate(iter_count=self.recipe["iterations"])
        self.receipt["stages"]["submission"] = "ITERATE_RETURNED"
        self.state = "returned"

    def save_and_close(self):
        if self.state!="returned":
            raise RuntimeError("solve has not returned")
        self.state = "saving"
        case = self.root/"result.cas.h5"
        data = self.root/"result.dat.h5"
        if any(os.path.lexists(p) for p in (case,data)):
            raise FileExistsError("unexpected output")
        self.receipt["stages"]["save"] = "CALL_STARTED"
        self.session.settings.file.write_case_data(file_name=str(case))
        self.receipt["pair"] = {p.name:_hash(p) for p in (case,data)}
        self.receipt["stages"]["save"] = "PAIR_HASHED"
        self.session.exit()
        self.state = "closed"

    def reopen(self, open_fresh_owned):
        """Separate admitted readback, never iterate or overwrite saved results."""
        if self.state!="closed":
            raise RuntimeError("checkpoint required")
        self.receipt = {k: self.receipt[k] for k in
                        ("route","prepared_sha256","pair","acceptance","stages","launch_sha256") if k in self.receipt}
        self.receipt["stages"]["reopen"] = "NOT_CONFIRMED"
        self.receipt.update(attempt_id=uuid4().hex, extraction="NOT_RUN", reopened=False)
        self.state = "reading"
        try:
            for name,sha in self.receipt["pair"].items():
                if _hash(self.root/name)!=sha:
                    raise ValueError("checkpoint changed")
            fresh = open_fresh_owned()
            if fresh is self.session:
                raise ValueError("new session required")
            self.session = fresh
            try:
                fresh.settings.file.read_case_data(file_name=str(self.root/"result.cas.h5"))
                self._settings(False)
                self.receipt["reopened"] = True
                self.receipt["stages"]["reopen"] = "FRESH_READ_RETURNED"
                reports = fresh.settings.solution.report_definitions
                names = [name for group in self.recipe["reports"].values() for name in group]
                raw = deepcopy(reports.compute(report_defs=names))
                if raw is None:
                    raise ValueError("no report data")
            finally:
                fresh.exit()
            self.receipt.update(raw_reports=raw,extraction="RETURNED_UNREVIEWED")
            return deepcopy(self.receipt)
        except BaseException as exc:
            self.receipt.pop("raw_reports", None)
            self.receipt.update(extraction="FAILED",readback_error=type(exc).__name__)
            raise
        finally:
            self.state = "closed"


def execute_host_cht(*, bridge, scope, native_run_id, capability_receipt,
                     recipe, open_owned, observe_mesh):
    """Resolve only host-owned callbacks. Launch occurs inside the bridge."""
    adapter = HeldFluentCHT(scope=scope,recipe=recipe,open_owned=open_owned,
                            observe_mesh=observe_mesh)
    adapter.receipt["launch_sha256"] = capability_receipt.get("launch_sha256")
    terminal = execute_cht(bridge,scope,native_run_id=native_run_id,
                           capability_receipt=capability_receipt,adapter=adapter)
    return {"terminal":terminal,"checkpoint":adapter.receipt}


def execute_cht(bridge, scope, *, native_run_id, capability_receipt, adapter):
    """Use only an enrolled host, with its reviewed recipe and owned factory."""
    if type(adapter) is not HeldFluentCHT or adapter.scope != scope:
        raise ValueError("different adapter or grant")
    require_verified(bridge.authority, "fluent_cht_recipe",
                     {"scope":scope,"recipe_sha256":content_digest(adapter.recipe)})
    return execute_enrolled(bridge,scope,native_run_id=native_run_id,
                            capability_receipt=capability_receipt,adapter=adapter)

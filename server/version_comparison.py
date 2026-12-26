"""Explicit paired version experiments, anchored to an existing ordinary local ledger."""
import hashlib
import json
import re
import sqlite3
import zipfile
from contextlib import closing, contextmanager, nullcontext
from contextvars import ContextVar
from pathlib import Path

from . import local_cases as local
from . import science_workflow as science

HOME = ".paper2simu-comparisons"
_active = ContextVar("comparison", default=None)


def _ledger(root):
    return root / ".paper2simu-local" / "cases.sqlite3"


def _original(root, plan, *, sibling=None, proofs=None):
    file = _ledger(root)
    if not file.is_file() or file.resolve() != file:
        raise ValueError("original ledger unavailable")
    with closing(sqlite3.connect(file.as_uri() + "?mode=ro", uri=True)) as db:
        db.execute("BEGIN")
        base = local.snapshot(db, plan)
        if not base or not base.get("first_submit_ns") or not base.get("job_created"):
            raise ValueError("missing original submitted Job")
        if (not base.get("job_root_pid") or base.get("submissions") != 1 or
                base.get("deadline_ns") != base["first_submit_ns"] + local.FOUR_HOURS_NS):
            raise ValueError("inconsistent original Job or deadline")
        rows = [base]
        if db.execute("SELECT 1 FROM sqlite_master WHERE name='case_revisions'").fetchone():
            rows += [json.loads(r[0]) for r in db.execute(
                "SELECT data FROM case_revisions WHERE paper=? AND case_id=?",
                local.identity(plan)[:2])]
        if (proofs is not None and sibling and len(rows)==1 and base.get("state")=="SUBMITTED"
                and base.get("solver")=="fluent" and "guard" not in base):
            from .legacy_pair import inspect
            try:
                proofs.append(inspect(root,base,sibling))
            except (KeyError,TypeError,OSError) as exc:
                raise ValueError(f"HOLD_RECONCILE: legacy sibling evidence unavailable: {exc}") from exc
            return base,{base["input_sha256"]}
        for row in rows:
            if (row.get("state") not in ("CLOSED", "FAILED", "TIMEOUT")
                    or row.get("active_at_close") != 0 or not row.get("finished_ns")):
                kind="baseline" if row is base else "revision"
                missing=[]
                if row.get("state") not in ("CLOSED","FAILED","TIMEOUT"):
                    missing.append("terminal_state")
                if row.get("active_at_close")!=0:
                    missing.append("job_empty")
                if not row.get("finished_ns"):
                    missing.append("finished_ns")
                raise ValueError(f"paired Job active or ownership uncertain ({kind}, "
                    f"state={row.get('state')}, job={row.get('job_root_pid')}, "
                    f"deadline_ns={base['deadline_ns']}, missing={','.join(missing)}). "
                    "Read copied receipts with server.clinic_reconcile. No resubmission.")
    used = {r["input_sha256"] for r in rows}
    for r in rows:
        used.update((r.get("saved") or {}).values())
        used.update(v for k,v in (r.get("readback") or {}).items() if k.endswith("_sha256"))
    return base, used


def _pair(plan):
    return science.digest(list(local.identity(plan)[:2]))


def _inside(root, name):
    path = root / name
    if (not path.is_file() or path.resolve() != path
            or not path.resolve().is_relative_to(root)):
        raise ValueError("expected local comparison input")
    return path


def _version(archive, expected):
    if not archive.is_file() or local.fr._hash(archive) != expected:
        raise ValueError("version archive digest mismatch")
    root = Path(__file__).resolve().parents[1]
    with zipfile.ZipFile(archive) as z:
        names = {n[len("paper2simu/"):] for n in z.namelist()
                 if n.startswith(("paper2simu/server/", "paper2simu/scripts/")) and n.endswith(".py")}
        actual = {p.relative_to(root).as_posix() for d in ("server", "scripts")
                  for p in (root/d).rglob("*.py")}
        if len(set(z.namelist())) != len(z.namelist()) or not names or names != actual:
            raise ValueError("different project code inventory")
        code = {}
        for name in names | {"paper2simu/SKILL.md", "RELEASE_MANIFEST.json"}:
            if (root/name).read_bytes() != z.read("paper2simu/" + name):
                raise ValueError("version package differs from active code: " + name)
            if name != "RELEASE_MANIFEST.json":
                code[name] = hashlib.sha256(z.read("paper2simu/" + name)).hexdigest()
        return science.digest(code)


def _records(home, plan):
    return [science.read(p) for p in (home / "registry" / _pair(plan)).glob("*.json")]


@contextmanager
def _mutex(home, plan):
    # Short operations on other physical points use different lock files.
    locks = home.parent / ".paper2simu-local" / "pair-locks"
    locks.mkdir(exist_ok=True)
    with closing(sqlite3.connect(locks / (_pair(plan) + ".sqlite"), timeout=0 if home.exists() else 10)) as lock:
        lock.execute("BEGIN IMMEDIATE")
        yield


def _others(home, plan, current, proofs=None):
    used = set()
    for record in _records(home, plan):
        if record["experiment_id"] == current:
            continue
        other = home / record["experiment_id"]
        if other.parent!=home or other.resolve()!=other:
            raise ValueError("invalid sibling path")
        base, assets = _original(other, plan, sibling=record, proofs=proofs)
        used.update(assets)
        if base["input_sha256"] != record["built_sha256"]:
            raise ValueError("registered experiment ledger changed")
    return used


def _consumer(home, plan, proofs, parent):
    from . import comparison_audit
    records = _records(home, plan)
    owners = [r for r in records if r.get("legacy_nonoverlap")]
    if len(proofs)!=1 or len(owners)>1:
        raise ValueError("ambiguous legacy sibling")
    if not owners:
        if any("legacy_consumer" in r for r in records):
            raise ValueError("missing legacy consumer")
        return None
    owner, = owners
    path = home/"registry"/_pair(plan)/(owner["experiment_id"]+".json")
    pin = local.fr._hash(path)
    if owner["parent"]!=parent or any(r.get("legacy_consumer",pin)!=pin for r in records):
        raise ValueError("legacy consumer changed")
    comparison_audit.audit(path,pin,expected=(home/proofs[0]["experiment_id"],list(local.identity(plan))))
    return pin


def check_launch(root, plan):
    """No direct ordinary launch in a reserved experiment directory."""
    if HOME not in [part.casefold() for part in root.parts] and "experiment_id" not in plan:
        return
    current = _active.get()
    if not current or current[:2] != (root, science.digest(plan)):
        raise ValueError("use case_flow.py compare for a version experiment")
    task, digest, selection, selection_hash = current[2:]
    if science.digest(science.read(task)) != digest or science.digest(science.read(selection)) != selection_hash:
        raise ValueError("comparison authority or task changed before submission")


@contextmanager
def revision_owner(root, plan, execute):
    child = root.parent.name.casefold() == HOME
    if not execute:
        yield
        return
    if not child and ("experiment_id" in plan or HOME in [p.casefold() for p in root.parts]):
        raise ValueError("experiment outside original comparison directory")
    home = root.parent if child else root / HOME
    with _mutex(home, plan):
        if child:
            experiment = plan.get("experiment_id")
            rec = science.read(home/"registry"/_pair(plan)/(root.name + ".json"))
            if (root.name != experiment or rec["experiment_id"] != experiment
                    or rec["identity"] != list(local.identity(plan))):
                raise ValueError("unregistered experiment revision")
            base, used = _original(home.parent, plan)
            if _parent_key(base) != rec["parent"]:
                raise ValueError("different original Job")
            if science.digest(science.read(home/"authorizations"/(experiment+".json"))) != rec["snapshot"]["selection_sha256"]:
                raise ValueError("original version selection changed")
            _version(Path(rec["archive"]), rec["version_sha256"])
            with closing(sqlite3.connect(_ledger(root).as_uri()+"?mode=ro", uri=True)) as db:
                own = local.snapshot(db, plan)
            if not own or own["input_sha256"] != rec["built_sha256"]:
                raise ValueError("different comparison baseline")
        saved_proofs = rec.get("legacy_nonoverlap",[]) if child else []
        successor = rec.get("legacy_consumer") if child else None
        checked = [] if saved_proofs or successor else None
        previous = _others(home, plan, root.name if child else None, checked)
        if successor and _consumer(home,plan,checked,rec["parent"])!=successor:
            raise ValueError("legacy consumer changed")
        if saved_proofs:
            def stable(items):
                return sorted(science.digest({k:v for k,v in item.items() if k!="boot"}) for item in items)
            if stable(checked)!=stable(saved_proofs):
                raise ValueError("legacy sibling evidence changed")
        if child:
            asset = _inside(root, plan["recipe" if plan["solver"] == "comsol" else "case"])
            stamp = local.fr._hash(asset)
            if (asset.stat().st_nlink != 1 or plan.get("origin") != "NEW_FROM_PAPER"
                    or stamp != plan.get("case_sha256") or stamp in used or stamp in previous
                    or stamp in plan.get("historical_case_hashes", [])):
                raise ValueError("historical or unbound comparison revision")
        yield


def _parent_key(row):
    return {k:row[k] for k in ("job_root_pid","job_created","input_sha256",
                               "first_submit_ns","deadline_ns")}


def compare(path, doc, plan, execute):
    from .case_flow import source

    root = path.parent
    home = root.parent
    exp = plan.get("experiment_id")
    if (not isinstance(exp,str) or not re.fullmatch(r"[a-z0-9][a-z0-9_-]{0,95}",exp)
            or home.name != HOME or root.name != exp or HOME in home.parent.parts):
        raise ValueError("expected original task/.paper2simu-comparisons/<experiment_id>")
    rnd = doc["round_evidence"]
    _inside(root, doc["plan"])
    _inside(root, doc["paper_file"])
    asset = _inside(root, plan["recipe" if plan["solver"]=="comsol" else "case"])
    if asset.stat().st_nlink != 1:
        raise ValueError("expected independent native input")
    auth_file = _inside(home, "authorizations/" + exp + ".json")
    if (root/rnd["selection"]).resolve() != auth_file:
        raise ValueError("use the original project's experiment selection")
    grant = science.read(auth_file)
    snapshot = source(root, doc, plan)
    key = list(local.identity(plan))
    if (grant.get("independent_version_experiment") is not True
            or not isinstance(rnd.get("round_id"),str) or not rnd["round_id"].strip()
            or not isinstance(rnd.get("authorization_ref"),str) or not rnd["authorization_ref"].strip()
            or grant.get("cases") is None
            or science.digest(grant) != snapshot["selection_sha256"]
            or grant.get("experiment_id") != exp
            or grant.get("authorization_ref") != rnd["authorization_ref"]
            or grant.get("pair_key") != key[:2]
            or grant.get("version_sha256") != rnd.get("version_sha256")
            or not grant.get("version_sha256")
            or grant.get("metrics_sha256") != science.digest(doc["metrics"])
            or grant.get("built_sha256") != snapshot["asset_sha256"]
            or not doc.get("inputs") or not doc.get("physics")
            or not all(doc["physics"].values()) or doc.get("environment_block")
            or science.topology(doc.get("model",{}))
            or any(not x.get("selected") for x in science.reconstruct(root, doc)[0].values())):
        raise ValueError("independent version authority, pairing or paper build incomplete")
    archive = (root/rnd["package"]).resolve(strict=True)
    code_hash = _version(archive, grant["version_sha256"])
    lock = home.parent / ".paper2simu-local" / "pair-locks" / (_pair(plan) + ".sqlite")
    with (_mutex(home, plan) if execute or lock.exists() else nullcontext()):
        parent, used = _original(home.parent, plan)
        if (grant.get("parent") != _parent_key(parent) or snapshot["asset_sha256"] in used
                or plan.get("case_sha256") != snapshot["asset_sha256"]):
            raise ValueError("original Job mismatch or reused native asset")
        binding = dict(code_sha256=code_hash, experiment_id=exp, identity=key, pair_key=key[:2],
                       round_id=rnd["round_id"], version_sha256=grant["version_sha256"],
                       parent=_parent_key(parent), built_sha256=snapshot["asset_sha256"],
                       archive=str(archive), snapshot=snapshot,
                       inputs_sha256=science.digest([doc["inputs"],doc["physics"],doc.get("model")]))
        records = _records(home,plan)
        existing = next((r for r in records if r["experiment_id"] == exp),None)
        for field in ("legacy_nonoverlap","legacy_consumer"):
            if existing and field in existing:
                binding[field]=existing[field]
        if existing and existing != binding:
            raise ValueError("experiment already registered with different evidence")
        if any(r["experiment_id"] != exp and (
                r["code_sha256"] == code_hash or r["round_id"] == binding["round_id"] or r["version_sha256"] == binding["version_sha256"]
                or r["built_sha256"] == binding["built_sha256"]) for r in records):
            raise ValueError("duplicate paired round, version or native input")
        result = dict(mode="compare",experiment_id=exp, pair_key=key[:2],operation_id=key[2],
                      version_sha256=binding["version_sha256"],new_submissions=0,
                      execution_performed=False,first_submit_ns=None,deadline_ns=None)
        if existing:
            if not _ledger(root).is_file():
                raise ValueError("registered experiment missing ledger; do not resubmit")
            (prior,) = local.run(root/doc["plan"],status=True)
            if not prior.get("first_submit_ns") or prior.get("input_sha256") != binding["built_sha256"]:
                raise ValueError("registration needs reconciliation; no automatic resubmit")
            return dict(result,state="REPLAY",native_state=prior["state"],
                        first_submit_ns=prior["first_submit_ns"],deadline_ns=prior["deadline_ns"])
        if _ledger(root).exists() or any((root/".paper2simu-science").glob("*/submitted.json")):
            raise ValueError("use a fresh experiment directory")
        proofs=[]
        if binding["built_sha256"] in _others(home,plan,exp,proofs):
            raise ValueError("historical input from another version")
        if not proofs and any("legacy_nonoverlap" in r or "legacy_consumer" in r for r in records):
            raise ValueError("missing legacy sibling evidence")
        if proofs:
            if any(r.get("parent")!=binding["parent"] for r in records
                   if r["experiment_id"]==proofs[0]["experiment_id"]):
                raise ValueError("legacy sibling parent mismatch")
            pin=_consumer(home,plan,proofs,binding["parent"])
            field="legacy_consumer" if pin else "legacy_nonoverlap"
            result[field]=binding[field]=pin or proofs
        if not execute:
            return dict(result,state="COMPARISON_READY")
        # The existing workflow validates the build before the durable reservation.
        from .managed_job import binding as workflow_owner
        # Enrolled inputs include a locked build.json. Revalidate without replacing it.
        prepared, folder = science.run(path,False,workflow_owner.get() is None)
        if prepared["binding"]["asset_sha256"] != binding["built_sha256"]:
            raise ValueError("comparison asset changed")
        if proofs:
            verified=[]
            _others(home,plan,exp,verified)
            if verified!=proofs or _consumer(home,plan,verified,binding["parent"])!=pin:
                raise ValueError("legacy evidence changed during preparation")
        registry = home / "registry" / _pair(plan)
        registry.mkdir(parents=True,exist_ok=True)
        with (registry/(exp+".json")).open("x",encoding="utf8") as f:
            f.write(science.encode(binding))
        token = _active.set((root, science.digest(plan), path, science.digest(doc),
                             auth_file, snapshot["selection_sha256"]))
        try:
            report, folder = science.run(path,True,False)
        finally:
            _active.reset(token)
        (row,) = local.run(root/doc["plan"],status=True)
        submitted = int(bool(row.get("first_submit_ns")))
        return dict(result,state=row["state"],native_state=row["state"],verdict=report["verdict"],
                    report=str(folder/"report.md"),new_submissions=submitted,
                    execution_performed=bool(submitted),first_submit_ns=row.get("first_submit_ns"),
                    deadline_ns=row.get("deadline_ns"),events=report["native_events"])

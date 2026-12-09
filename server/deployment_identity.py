"""Compare declared component bytes with independently approved inventory."""
import hashlib
from pathlib import Path
import re

REQUIRED = {"skill", "runtime", "roles", "prompt", "provider", "adapter", "schema"}
ARCHIVED_VERSIONS = {"0.6.3", "0.6.4-dev"}
COMPONENT_BINDINGS = (
    ("runtime", "runtime_module_path", "runtime_source_sha256"),
    ("skill", "skill_path", "skill_sha256"),
    ("worker", "worker_module_path", "worker_sha256"),
    ("adapter", "adapter_module_path", "adapter_sha256"),
)
HEX = re.compile(r"[0-9a-f]{64}\Z")


def verify(manifest, root, observed_commit):
    """Never grants execution. Expected inventory must be independently approved."""
    root = Path(root).resolve(strict=True)
    from . import __version__
    release = manifest.get("display_version")
    if release != __version__ and release not in ARCHIVED_VERSIONS:
        raise ValueError("wrong version")
    expected = manifest.get("commit")
    if not isinstance(expected,str) or not re.fullmatch(r"[0-9a-f]{40}", expected):
        raise ValueError("invalid commit")
    if observed_commit != expected:
        return {"status":"COMMIT_MISMATCH", "native_execution_authorized":False}
    groups = manifest.get("groups")
    required = REQUIRED if release in ARCHIVED_VERSIONS else REQUIRED | {"worker"}
    if not isinstance(groups, dict) or set(groups) != required:
        raise ValueError("incomplete inventory")
    mismatches = []
    for group, entries in groups.items():
        if not isinstance(entries, dict) or not entries:
            raise ValueError("empty inventory")
        for name, expected_hash in entries.items():
            p = Path(name)
            if p.is_absolute() or ".." in p.parts or not isinstance(expected_hash,str) or not HEX.fullmatch(expected_hash):
                raise ValueError("invalid path or hash")
            try:
                full = (root / p).resolve(strict=True)
                if not full.is_relative_to(root) or not full.is_file():
                    raise ValueError("outside deployment root")
                actual = hashlib.sha256(full.read_bytes()).hexdigest()
            except OSError:
                actual = None
            if actual != expected_hash:
                mismatches.append({"group":group,"path":name})
    return {"status":"MISMATCH" if mismatches else "DECLARED_FILES_MATCH",
            "mismatches":mismatches,"native_execution_authorized":False}


def verify_live(manifest, root, observed_commit, observation, *, authority):
    """Match the current release, exact installed inventory and authenticated
    running-process observation. This remains a read-only evidence gate.
    """
    from . import __version__
    from .review_authority import require_verified
    expected = manifest.get("live_runtime")
    keys = ("runtime_id", "runtime_source_sha256", "paper2simu_version",
            "provider", "transport", "solver_build", "execution_contract",
            "role_bundle_sha256", "skill_sha256")
    current_format = __version__ not in ARCHIVED_VERSIONS
    if current_format:
        keys += ("skill_version", "worker_version", "adapter_version", "python_executable", "endpoint_id")
        keys += tuple(key for _, path_key, digest_key in COMPONENT_BINDINGS for key in (path_key, digest_key))
    if (manifest.get("display_version") != __version__
            or not isinstance(expected, dict)
            or any(not isinstance(expected.get(k), str) or not expected[k].strip() for k in keys)
            or expected["paper2simu_version"] != __version__):
        raise ValueError("current deployment and complete independently approved live binding required")
    for k in ("runtime_source_sha256", "role_bundle_sha256", "skill_sha256"):
        if not HEX.fullmatch(expected[k]):
            raise ValueError("invalid live digest")
    require_verified(authority, "round10_deployment_manifest", manifest)
    disk = verify(manifest, root, observed_commit)
    if disk["status"] != "DECLARED_FILES_MATCH":
        return disk
    if not isinstance(observation, dict) or any(observation.get(k) != expected[k] for k in keys):
        return {"status": "LIVE_RUNTIME_MISMATCH", "native_execution_authorized": False}
    if current_format:
        for group, path_key, digest_key in COMPONENT_BINDINGS:
            observed_path = Path(observation[path_key])
            entries = manifest["groups"][group]
            if not observed_path.is_absolute() or not any(
                    digest == observation[digest_key] and (Path(root) / name).resolve() == observed_path.resolve()
                    for name, digest in entries.items()):
                return {"status": "LIVE_RUNTIME_MISMATCH", "component": group, "native_execution_authorized": False}
    require_verified(authority, "round10_live_runtime_observation", observation)
    return {"status": "APPROVED_LIVE_BINDING_MATCH", "native_execution_authorized": False,
            "native_validation": "NOT_RUN"}


def verify_isolated_candidate(manifest,root,observed_commit,observation,*,authority,now=None):
    """A candidate instance may not stand in for the production process.
    The operator supplies an independent actual process and endpoint observation.
    No candidate is launched by this read-only function.
    """
    import time
    import math
    from .review_authority import require_verified
    r=verify_live(manifest,root,observed_commit,observation,authority=authority)
    if r["status"]!="APPROVED_LIVE_BINDING_MATCH":
        return r
    expected=manifest.get("isolated_candidate")
    actual=observation.get("isolated_candidate")
    keys=("host_id","process_birth_id","endpoint_id","profile_id","workspace_id","production_runtime_id")
    if not isinstance(expected,dict) or not isinstance(actual,dict) or any(not isinstance(expected.get(k),str) or not expected[k].strip() for k in keys) or actual!=expected:
        raise ValueError("complete isolated candidate process binding required")
    if observation["runtime_id"]==actual["production_runtime_id"] or actual.get("production_access") is not False:
        raise ValueError("candidate overlaps production")
    stamp=observation.get("observed_at_unix")
    now=time.time() if now is None else now
    if type(stamp) not in (float,int) or not math.isfinite(stamp) or not 0<=now-stamp<=60:
        raise ValueError("stale candidate observation")
    require_verified(authority,"round11_isolated_candidate",{"manifest":manifest,"observation":observation})
    return {"status":"ISOLATED_CANDIDATE_IDENTITY_MATCH","native_execution_authorized":False,"native_validation":"NOT_RUN"}


def verify_candidate_approval(manifest,root,observed_commit,observation,*,authority,evidence_root,index,approval_id,now=None):
    """An actual candidate match and an independent retained approval are distinct."""
    from .review_authority import content_digest,require_verified
    from .receipt_evidence import load_receipt
    r=verify_isolated_candidate(manifest,root,observed_commit,observation,authority=authority,now=now)
    if r["status"]!="ISOLATED_CANDIDATE_IDENTITY_MATCH":
        return r
    if authority.index_sha256!=content_digest(index):
        raise ValueError("candidate approval index not pinned")
    approval=load_receipt(evidence_root,index,approval_id)
    expected={"manifest_sha256":content_digest(manifest),"observation_sha256":content_digest(observation),
              "commit":observed_commit,"runtime_id":observation["runtime_id"]}
    producer,reviewer=approval.get("producer_worker"),approval.get("reviewer_worker")
    if (approval.get("binding")!=expected or approval.get("decision")!="APPROVE_ISOLATED_CANDIDATE"
            or not all(isinstance(v,str) and v.strip() for v in (producer,reviewer))
            or producer==reviewer or approval.get("reviewer_role") not in {"A05","A07"}):
        raise ValueError("independent candidate approval required")
    require_verified(authority,"round12_candidate_approval",approval)
    return {"status":"INDEPENDENT_CANDIDATE_APPROVAL_VERIFIED","native_execution_authorized":False,"native_validation":"NOT_RUN"}

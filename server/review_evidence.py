"""Bound diagnostic observations. Never a release permit or a metric source."""
import re
from . import science_workflow as wf


def read(owner, rows):
    if not rows or rows[-1]["state"] != "CLOSED":
        return None
    path = owner.root / "review-evidence.json"
    if not path.exists():
        return None
    if path.resolve(strict=True) != path or not path.is_file() or path.stat().st_size > 8192:
        raise ValueError("unsafe review evidence")
    data = wf.read(path)
    if not isinstance(data, dict) or set(data) != {"enrollment", "asset", "source_sha256", "finding"}:
        raise ValueError("unexpected review fields")
    if data["enrollment"] != owner.key or data["asset"] != rows[-1]["input_sha256"]:
        return None
    if (not isinstance(data["finding"], str) or not data["finding"].strip()
            or len(data["finding"]) > 1600 or not isinstance(data["source_sha256"], str)
            or not re.fullmatch("[a-f0-9]{64}", data["source_sha256"])):
        raise ValueError("missing review provenance")
    return data


def refresh(owner, rows, prior):
    from .physics_agent import active
    owner.supplement = None
    if not rows or rows[-1]["state"] != "CLOSED":
        return False
    cfg = wf.read(owner.task).get("improvement") or {}
    if cfg.get("pivot_strategy") != "physics-discovery-v1" or not active(owner.root, cfg):
        return False
    owner.supplement = read(owner, rows)
    return prior is not None and prior.get("review_key") != wf.digest([1, owner.supplement])

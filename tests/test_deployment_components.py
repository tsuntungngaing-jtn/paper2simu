"""Development fixtures substitute instruction/worker bytes; no solver or live grant."""
import hashlib
from pathlib import Path

import pytest

from server import __version__
from server.deployment_identity import REQUIRED, verify_live
from server.review_authority import ReviewAuthority


def digest(data):
    return hashlib.sha256(data).hexdigest()


@pytest.fixture
def deployment(tmp_path):
    groups = {}
    for group in REQUIRED | {"worker"}:
        path = tmp_path / (group + ".txt")
        path.write_bytes(group.encode())
        groups[group] = {path.name: digest(path.read_bytes())}
    live = dict(runtime_id="test-process", paper2simu_version=__version__, transport="stdio",
                provider="fixture", solver_build="controlled", execution_contract="read-only/v1",
                role_bundle_sha256=digest(b"roles"), python_executable="/fixture/venv/python",
                endpoint_id="isolated/stdio", skill_version="instructions-1",
                worker_version="worker-3", adapter_version="adapter-2")
    for group, path_key, digest_key in [
        ("runtime","runtime_module_path","runtime_source_sha256"),
        ("skill","skill_path","skill_sha256"),
        ("worker","worker_module_path","worker_sha256"),
        ("adapter","adapter_module_path","adapter_sha256")]:
        path, sha = next(iter(groups[group].items()))
        live[path_key], live[digest_key] = str(tmp_path / path), sha
    manifest = dict(display_version=__version__, commit="a"*40, groups=groups, live_runtime=live)
    authority = ReviewAuthority("a"*64, "b"*64, lambda kind, payload: True)
    def check(observation):
        return verify_live(manifest, tmp_path, manifest["commit"], observation, authority=authority)
    return manifest, check


def test_independent_instruction_upgrade(deployment):
    manifest, check = deployment
    approved = manifest["live_runtime"]
    before = dict(approved)
    assert check(before)["status"] == "APPROVED_LIVE_BINDING_MATCH"
    path = Path(approved["skill_path"])
    path.write_bytes(b"compatible revised instructions")
    assert check(before)["status"] == "MISMATCH"
    manifest["groups"]["skill"][path.name] = digest(path.read_bytes())
    approved.update(skill_version="instructions-2", skill_sha256=digest(path.read_bytes()))
    assert check(before)["status"] == "LIVE_RUNTIME_MISMATCH"
    result = check(dict(approved))
    assert result["status"] == "APPROVED_LIVE_BINDING_MATCH"
    assert result["native_execution_authorized"] is False


@pytest.mark.parametrize("field", ["worker_version", "adapter_sha256", "python_executable", "endpoint_id"])
def test_stale_execution_component(deployment, field):
    manifest, check = deployment
    assert check(dict(manifest["live_runtime"], **{field:"stale"}))["status"] == "LIVE_RUNTIME_MISMATCH"


def test_live_attestation_must_bind_installed_component(deployment):
    manifest, check = deployment
    live = manifest["live_runtime"]
    live["skill_sha256"] = digest(b"uninstalled skill")
    assert check(dict(live))["status"] == "LIVE_RUNTIME_MISMATCH"


def test_release_label_cannot_mask_loaded_version(deployment):
    manifest, check = deployment
    manifest["display_version"] = "0.6.4-dev"
    with pytest.raises(ValueError, match="current deployment"):
        check(manifest["live_runtime"])

def test_packaged_instruction_selection():
    import re
    from pathlib import Path

    root = Path(__file__).resolve().parents[1]
    canonical = root / "paper2simu" / "SKILL.md"
    skill = canonical.read_text(encoding="utf-8")
    selection = skill.split("## Select the instruction source\n", 1)[1].split("\n## ", 1)[0]
    routes = dict(re.findall(r"^\| ([^|]+?) \| \[[^\]]+\]\(([^)]+)\) \|$", selection, re.M))
    assert len(routes) == 4
    for deliverable, source in routes.items():
        if source.startswith("#"):
            assert source[1:] in {heading.lower().replace(" ", "-") for heading in re.findall(r"^## (.+)$", skill, re.M)}
        else:
            assert (canonical.parent / source).is_file()
        assert ("paper-reproduction-task.md" in source) == deliverable.startswith("Reproduce a paper")
    assert routes["Develop, test or upgrade Paper2Simu"].endswith("development-workflow.md")
    assert "](paper2simu/SKILL.md)" in (root / "SKILL.md").read_text(encoding="utf-8")


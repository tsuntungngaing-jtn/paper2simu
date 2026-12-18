"""Workspace-only CLI preflight. Run from a trusted local scratch directory."""
import json
import os
import platform
import subprocess
import tempfile
import time
import uuid
from pathlib import Path


def standalone_env(workspace):
    """Child-only changes. Keep user approval, network and sandbox configuration."""
    env = os.environ.copy()
    if os.name == "nt":
        temp = tempfile.mkdtemp(prefix="cli_tmp_", dir=Path(workspace).resolve())
        env.update(TEMP=temp, TMP=temp, TMPDIR=temp)
    return env


def probe(root, exe=None):
    if exe is None:
        from .codex_location import locate
        exe = locate()
    if not Path(exe).is_absolute() or not Path(exe).is_file():
        raise FileNotFoundError("Expected a verified CLI executable")
    # Inherit workspace ACLs so both the sandbox user and controller can read the receipt.
    folder = Path(root).resolve() / ("codex_probe_" + uuid.uuid4().hex[:12])
    folder.mkdir()
    env = standalone_env(folder)
    nonce = str(uuid.uuid4())
    (folder/"challenge.txt").write_text(nonce, encoding="ascii")
    start = time.time_ns()
    proc = subprocess.run(
        [str(exe), "exec", "--skip-git-repo-check", "--ephemeral", "-o", "answer.txt", "-"],
        input=b"Use PowerShell exactly once to read challenge.txt in current directory, copy its value with Set-Content to receipt.txt, return only the GUID or FIRST error. No other tools.",
        capture_output=True, env=env, timeout=150, cwd=folder)
    log = proc.stderr.decode("utf8", errors="replace").splitlines()
    shell = next((s for s in log if any(k in s.lower() for k in ("pwsh.exe","powershell.exe")) and "receipt.txt" in s), "")
    status = next((s for s in log if s.strip().startswith("succeeded in")), "")
    sandbox = next((s for s in log if s.startswith("sandbox:")), "")
    def matches(name):
        path = folder/name
        if not path.is_file() or path.is_symlink():
            return False
        return path.read_text("utf-8-sig").strip() == nonce
    result = dict(host=platform.node(), executable=str(exe), start_ns=start,
                  end_ns=time.time_ns(), exit_code=proc.returncode, sandbox=sandbox,
                  shell=shell, status=status, challenge=nonce,
                  receipt_match=matches("receipt.txt"), reply_match=matches("answer.txt"))
    result["passed"] = bool(proc.returncode == 0 and shell and status and
                            sandbox.startswith("sandbox: workspace-write") and
                            result["receipt_match"] and result["reply_match"])
    (folder/"result.json").write_text(json.dumps(result,indent=2), "utf8")
    print(folder)
    print(json.dumps(result))
    return result


if __name__ == "__main__":
    raise SystemExit(0 if probe(Path.cwd())["passed"] else 1)

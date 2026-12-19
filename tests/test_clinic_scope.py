import hashlib
import json
import subprocess
import sys
from pathlib import Path

import pytest

from server.science_report import markdown

SCRIPT = Path(__file__).resolve().parents[1] / "scripts/clinic_review.py"


@pytest.mark.parametrize("blank", [None, "", {}, "  ", []])
def test_pairing_and_decisions(blank):
    report = dict(paper="p", case="c", verdict="UNKNOWN", native_state="UNKNOWN",
                  submitted=0, conditional=[], model=[], next=[], stages=[],
                  inputs={}, searches={}, metrics={}, queue=[], attempts={})
    doc = dict(comparison=blank, research_rounds=[
        dict(round=1, analysis="sensitivity", hypothesis="mixing",
             basis="method A", trial="trial | A", objective="fixed input",
             decision="hold <A>", unknown="cause"),
        dict(round=2, decision="recheck"),
    ])
    out = markdown(report, doc)
    assert "未指定，禁止推断两轮改善" in out
    assert "sensitivity | mixing | method A | trial &#124; A | fixed input | hold &lt;A&gt; | cause" in out
    assert out.index("hold") < out.index("recheck")
    assert "same point" in markdown(report, dict(comparison="same point"))


@pytest.mark.parametrize("extra", [
    None, "server/runtime.py", "scripts/second_workflow.py", "other.ini",
    "server/science_report.py",
])
def test_actual_diff(tmp_path, extra):
    def git(*args):
        return subprocess.check_output(["git", "-c", "core.autocrlf=false",
                                        "-c", "user.name=Test", "-c", "user.email=test@example.invalid",
                                        *args], cwd=tmp_path).decode().strip()

    git("init", "-q")
    for folder in ("server", "scripts"):
        (tmp_path / folder).mkdir()
    target = tmp_path / "server/science_report.py"
    target.write_bytes(b"# old\n")
    (tmp_path / "server/runtime.py").write_bytes(b"# frozen\n")
    git("add", ".")
    git("commit", "-qm", "base")
    base = git("rev-parse", "HEAD")
    target.write_bytes(b"# reviewed trial notes\n")
    plan = dict(base=base, request="record trial", frozen="all other behavior",
                impact="trial notes", reviewed_sha256={"server/science_report.py": hashlib.sha256(target.read_bytes()).hexdigest()})
    if extra:
        (tmp_path / extra).write_bytes(b"# unexpected\n")
    git("add", ".")
    git("commit", "-qm", "candidate")
    head = git("rev-parse", "HEAD")
    (tmp_path / "plan.json").write_text(json.dumps(plan))
    def snapshot():
        return {p: p.read_bytes() for p in tmp_path.rglob("*")
                if p.is_file() and ".git" not in p.relative_to(tmp_path).parts}
    before = snapshot()
    run = subprocess.run([sys.executable, "-B", SCRIPT, "--scope", base, head, "plan.json"],
                         cwd=tmp_path, capture_output=True)
    assert snapshot() == before
    assert run.returncode == int(bool(extra)), run.stderr
    result = json.loads(run.stdout)
    assert result["result"] == ("FAIL" if extra else "PASS")
    assert any(row["file"] == (extra or "server/science_report.py")
               and row["new_lines"] == "1" and row["result"] == result["result"]
               for row in result["checks"])

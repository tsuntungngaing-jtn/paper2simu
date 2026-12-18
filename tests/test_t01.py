import contextlib
import hashlib
import io
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from server import __version__, cli, t01


class TaskEntry(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        self.path = self.root / t01.ENTRY
        self.path.parent.mkdir()
        self.raw = f'---\n  version: "{__version__}"\n---\n'.encode()
        self.path.write_bytes(self.raw)
        self.sha = hashlib.sha256(self.raw).hexdigest()

    def call(self, *args):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            status = cli.main(["t01", "--task-root", str(self.root), *map(str, args)])
        return status, json.loads(out.getvalue())

    def test_crlf_and_edits(self):
        def git(*args):
            return subprocess.check_output(["git", "-C", str(self.root), *args])

        git("init", "-q")
        git("-c", "core.autocrlf=false", "add", t01.ENTRY)
        git(
            "-c",
            "user.name=Fixture",
            "-c",
            "user.email=test@example.invalid",
            "-c",
            "commit.gpgsign=false",
            "commit",
            "-qm",
            "fixture",
        )
        self.path.write_bytes(self.raw.replace(b"\n", b"\r\n"))
        with patch.object(t01, "LOADED", self.root):
            args = ("--commit", git("rev-parse", "HEAD").decode().strip(), "--sha256", self.sha)
            status, data = self.call(*args)
            self.assertEqual(status, 0)
            info = data["task_package"]
            self.assertEqual(info["identity"], "CHECKOUT_CRLF_ONLY")
            self.assertNotEqual(info["checkout_sha256"], info["git_blob_sha256"])
            self.path.write_bytes(self.raw + b"edit")
            status, data = self.call()
            self.assertEqual(status, 0)
            self.assertIn("LOCAL_CANONICAL_EDIT", data["warnings"])
            self.assertIn("CANONICAL_SHA256_MISMATCH", self.call("--sha256", self.sha)[1]["blockers"])
            self.assertIn("CANONICAL_CONTENT_CHANGED", self.call(*args)[1]["blockers"])

    def test_older_default_and_denied_directory(self):
        old = self.root / "old"
        (old / t01.ENTRY).parent.mkdir(parents=True)
        (old / t01.ENTRY).write_text('  version: "0.4.0"\n')
        self.assertIn("USE_TASK_ROOT_WITH_PYTHON_MODULE", self.call()[1]["blockers"])
        with patch.object(t01, "LOADED", self.root):
            status, data = self.call("--global-root", old, "--workdir", self.root)
            self.assertEqual(status, 0)
            self.assertEqual(data["global_package"]["version"], "0.4.0")
            self.assertFalse(list(self.root.glob(".t01-*")))
            with patch.object(
                t01.tempfile, "NamedTemporaryFile", side_effect=PermissionError("denied")
            ):
                status, data = self.call("--workdir", self.root)
            self.assertEqual(status, 1)
            self.assertIn("denied", data["workspace_error"])
            self.assertFalse(data["native_execution_authorized"])
        self.path.unlink()
        self.assertIn("TASK_PACKAGE_UNREADABLE", self.call("--global-root", old)[1]["blockers"])

    def test_release_and_wrong_pin(self):
        manifest = {
            "source_commit": "1" * 40,
            "source_binding": "EXACT_PUBLISHED_BYTES",
            "files": [{"path": t01.ENTRY, "sha256": self.sha}],
        }
        (self.root / "RELEASE_MANIFEST.json").write_text(json.dumps(manifest))
        with patch.object(t01, "LOADED", self.root):
            self.assertEqual(self.call("--commit", "1" * 40, "--sha256", self.sha)[0], 0)
            self.assertEqual(self.call("--commit", "2" * 40)[0], 1)
            self.assertEqual(self.call("--sha256", "2" * 64)[0], 1)
            self.path.write_bytes(self.raw.replace(b"\n", b"\r\n"))
            self.assertEqual(self.call()[0], 1)

    def test_release_entry_from_unpacked_copy(self):
        import zipfile

        from scripts.release import build

        archive = self.root / "test.zip"
        build(archive)
        with zipfile.ZipFile(archive) as z:
            z.extractall(self.root / "unpacked")
        cwd = self.root / "unpacked" / "paper2simu"
        data = json.loads(
            subprocess.check_output(
                [sys.executable, "-B", "-m", "server.cli", "t01", "--task-root", "."], cwd=cwd
            )
        )
        self.assertEqual(data["task_package"]["identity"], "MANIFEST_MATCH")
        self.assertEqual(Path(data["loaded_root"]), cwd)
        self.assertFalse(data["native_execution_authorized"])

    def test_actual_module(self):
        data = json.loads(
            subprocess.check_output(
                [sys.executable, "-B", "-m", "server.cli", "t01", "--task-root", str(t01.LOADED)],
                cwd=t01.LOADED,
            )
        )
        self.assertFalse(data["execution_performed"])
        self.assertEqual(data["workspace"], "NOT_CHECKED")

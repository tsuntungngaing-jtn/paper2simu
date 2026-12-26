import os,unittest,subprocess,tempfile
from pathlib import Path
from unittest.mock import patch
from server import codex_location as c

@patch.dict("os.environ", SystemRoot=os.environ.get("SystemRoot", "/nonexistent/windows"))
class Priority(unittest.TestCase):
    def test_pin_does_not_switch(self):
        with tempfile.TemporaryDirectory() as d:
            alt=Path(d)/"other.exe"
            alt.touch()
            with patch.dict(os.environ,P2S_CODEX_EXE=str(Path(d)/"pinned.exe")),patch.object(c.subprocess,"run",return_value=subprocess.CompletedProcess([],0,str(alt).encode())) as run:
                with self.assertRaises(OSError):c.locate()
                self.assertEqual(run.call_count,1)
    def test_invalid_version(self):
        with tempfile.TemporaryDirectory() as d:
            a=Path(d)/"wrong.exe"
            a.touch()
            with patch.dict(os.environ,P2S_CODEX_EXE=""),patch.object(c.subprocess,"run",side_effect=[subprocess.CompletedProcess([],0,str(a).encode()),subprocess.CompletedProcess([],0,b"unrelated")]):
                with self.assertRaises(OSError):c.locate()
    def test_unsigned_excluded(self):
        with tempfile.TemporaryDirectory() as d:
            target=Path(d)/"codex.exe"
            target.write_bytes(b"unsigned test data")
            with patch.dict(os.environ,P2S_CODEX_EXE=str(target)):
                with self.assertRaises(OSError):c.locate()

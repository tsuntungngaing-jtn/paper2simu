import os,unittest,subprocess,tempfile
from pathlib import Path
from unittest.mock import patch
from server import codex_location as c
@patch.dict("os.environ", SystemRoot=os.environ.get("SystemRoot", "/nonexistent/windows"))
class Discovery(unittest.TestCase):
    def test_denied_then_runnable(self):
        with tempfile.TemporaryDirectory() as t:
            a,b=[Path(t)/n for n in ("blocked.exe","available.exe")]
            a.touch(); b.touch()
            results=[subprocess.CompletedProcess([],0,f"{a}\n{b}\n".encode()),PermissionError("denied"),subprocess.CompletedProcess([],0,b"codex-cli 1")]
            with patch.object(c.subprocess,"run",side_effect=results):
                self.assertEqual(c.locate(),str(b))
    def test_all_denied(self):
        with tempfile.TemporaryDirectory() as t:
            a=Path(t)/"blocked.exe"
            a.touch()
            with patch.object(c.subprocess,"run",side_effect=[subprocess.CompletedProcess([],0,str(a).encode()),PermissionError("denied")]):
                with self.assertRaisesRegex(OSError,"denied"): c.locate()

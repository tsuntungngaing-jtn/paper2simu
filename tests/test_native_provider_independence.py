"""Solver extension imports and resource observation can be replaced independently."""
import subprocess
import sys
from pathlib import Path

import pytest


@pytest.mark.parametrize(("unavailable", "required"), [
    ("fluent_native_provider", ["comsol_native_provider", "comsol_held_solve", "native_replay_intake"]),
    ("comsol_native_provider", ["fluent_native_provider", "native_replay_intake"]),
])
def test_provider_loads_without_peer_backend(unavailable, required):
    # A clean interpreter ensures the loader cannot reuse a cached dependency.
    script = """
import importlib, sys
sys.modules['server.' + sys.argv[1]] = None
for name in sys.argv[2:]:
    importlib.import_module('server.' + name)
"""
    subprocess.run([sys.executable, "-c", script, unavailable, *required],
                   cwd=Path(__file__).resolve().parents[1], check=True, timeout=30)

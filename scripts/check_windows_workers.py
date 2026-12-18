r"""Verify synthetic Windows workers under the same Python -I boundary as the solver.

Run with a new, user-selected venv path to provision and run the tests:
    python scripts/check_windows_workers.py --create ..\worker-env --test
Reuse that environment with its Scripts\python.exe and omit --create.
No native solver, credentials or elevated rights are used.
"""
import argparse
import os
from pathlib import Path
import subprocess
import sys


def main():
    parser = argparse.ArgumentParser(description="Check the isolated Windows worker environment.")
    parser.add_argument("--create", type=Path, help="Create a fresh venv outside the source tree")
    parser.add_argument("--test", action="store_true", help="Run synthetic array integration tests")
    args = parser.parse_args()
    if os.name != "nt":
        parser.error("Windows Job Objects require Windows.")
    root = Path(__file__).resolve().parents[1]
    python = Path(sys.executable)
    if args.create:
        env = args.create.resolve()
        if env.is_relative_to(root):
            parser.error("Choose a directory outside the source tree.")
        env.mkdir(parents=True, exist_ok=False)
        subprocess.run([python, "-I", "-m", "venv", env], check=True)
        python = env / "Scripts" / "python.exe"
        subprocess.run([python, "-I", "-m", "pip", "install", "pywin32>=306", "numpy>=1.24",
                        "jsonschema>=4.21,<5", "cryptography>=42", "pytest"], check=True)
        subprocess.run([python, "-I", "-m", "pip", "check"], check=True)
    print("Worker interpreter:", python, flush=True)
    probe = subprocess.run([python, "-I", "-B", "-c",
                            "import win32job,win32api,win32process,win32file,win32event,win32con,"
                            "numpy,jsonschema,cryptography;print('Isolated worker imports OK')"])
    if probe.returncode:
        parser.error("Isolated worker dependencies missing. User-site packages are hidden by -I. "
                     "Use --create with a new venv and run jobs with its Scripts/python.exe.")
    if args.test:
        return subprocess.run([python, "-I", "-B", "-c",
                               "import sys,pytest;sys.path.insert(0,sys.argv[1]);"
                               "sys.exit(pytest.main(['-q','-p','no:cacheprovider',"
                               "'tests/test_array_agent.py','--tb=short']))",
                               str(root)], cwd=root).returncode
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

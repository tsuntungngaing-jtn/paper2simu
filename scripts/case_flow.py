"""Keep the native supervisor independent of the observing console."""
import os
import subprocess
import sys
import tempfile
from pathlib import Path

if __name__ == "__main__":
    root = Path(__file__).resolve().parents[1]
    sys.path.insert(0, str(root))
    if os.name == "nt" and "--execute" in sys.argv[1:]:
        # Never inherit console pipes. Losing the observer cannot close the Job handle.
        with tempfile.NamedTemporaryFile(delete=False, suffix=".log") as log:
            print("Supervisor output", log.name, file=sys.stderr, flush=True)
            proc = subprocess.Popen(
                [sys.executable, "-c",
                 "import sys;sys.path.insert(0,sys.argv.pop(1));from server.case_flow import main;sys.exit(main())",
                 str(root), *sys.argv[1:]], stdin=subprocess.DEVNULL,
                stdout=log, stderr=subprocess.STDOUT, creationflags=subprocess.CREATE_NO_WINDOW)
        code = proc.wait()
        sys.stdout.buffer.write(Path(log.name).read_bytes())
        raise SystemExit(code)
    from server.case_flow import main
    raise SystemExit(main())

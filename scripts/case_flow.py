"""Explicit new, resume, audit and revision entry. No automatic polling."""

import sys
from pathlib import Path

if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
    from server.case_flow import main

    raise SystemExit(main())

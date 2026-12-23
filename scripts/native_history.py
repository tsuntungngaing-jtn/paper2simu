"""Inspect user-supplied COMSOL operation histories locally."""
import argparse
import json
from pathlib import Path
import sys

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from server.mph_history import inspect_history


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mph", type=Path, nargs="+")
    args = parser.parse_args()
    try:
        report = inspect_history(args.mph)
    except (ValueError, OSError) as exc:
        parser.error(str(exc))
    print(json.dumps(report, sort_keys=True))


if __name__ == "__main__":
    main()

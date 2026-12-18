"""Isolated project bootstrap, equivalent to R3 run3.py for this package."""
from pathlib import Path
import sys


def main():
    root = Path(__file__).resolve().parents[1]
    sys.path.insert(0, str(root))
    from server import cli, local_research
    from scripts import check_comsol_java
    for module in (cli, local_research, check_comsol_java):
        if not Path(module.__file__).resolve().is_relative_to(root):
            raise ImportError("unexpected module outside the selected project")
    return cli.main()


if __name__ == "__main__":
    raise SystemExit(main())

"""Native command dispatcher. Load the optional HTTP/MCP provider lazily."""
import argparse
from importlib import metadata
import json
import sys

from . import __version__


def native(argv=None):
    parser = argparse.ArgumentParser(prog="paper2simu native")
    commands = parser.add_subparsers(dest="action", required=True)
    research = commands.add_parser("research", help="one local paper case using a trusted NativeRecipe.java")
    research.add_argument("recipe")
    research.add_argument("--paper", required=True, help="stable project and paper budget ID")
    research.add_argument("--case", required=True, help="unique operation ID within that paper")
    research.add_argument("--limit", type=int, required=True, help="original total submission limit")
    research.add_argument("--prior", type=int, required=True, help="submissions before local enrollment")
    research.add_argument("--seconds", type=int, required=True, help="remaining wall time for this invocation")
    research.add_argument("--root")
    research.add_argument("--check-only", action="store_true", help="compile only, no vendor session")
    single = commands.add_parser("standalone", help="fresh independent Windows heat test only")
    single.add_argument("--root", help="trusted Multiphysics installation")
    single.add_argument("--check-only", action="store_true")
    commands.add_parser("check", help="compile/link, no vendor session").add_argument("root")
    commands.add_parser("identity", help="show compiler and recipe identities only").add_argument("root")
    commands.add_parser("local", help="independently allocated Windows test").add_argument("policy")
    commands.add_parser("hosts", help="list installed resource host entry points")
    run = commands.add_parser("run", help="run one existing authorized host operation")
    run.add_argument("host")
    run.add_argument("operation_id")
    args = parser.parse_args(argv)
    if args.action == "research":
        from .local_research import run
        result = run(args)
        print(json.dumps(result, allow_nan=False, indent=2))
        return 0 if result["state"] in {"CHECK_ONLY","API_COMPLETE"} else 1
    if args.action == "standalone":
        from .standalone import run_heat
        report = run_heat(args.root, args.check_only)
        print(json.dumps(report, indent=2))
        return 0 if report["state"] in ("API_PASS", "CHECK_ONLY") else 1
    if args.action == "check":
        from scripts.check_comsol_java import check
        check(args.root)
        return 0
    if args.action in {"identity","local"}:
        from .java_local import identity, run as local
        result = identity(args.root) if args.action=="identity" else local(args.policy)
        print(json.dumps(result, allow_nan=False, indent=2))
        return 0
    hosts = metadata.entry_points(group="paper2simu.native_hosts")
    if args.action == "hosts":
        print(json.dumps(sorted(h.name for h in hosts)))
        return 0
    selected = [h for h in hosts if h.name == args.host]
    if len(selected) != 1:
        parser.error("exactly one enrolled host is required; no solver was launched")
    from .comsol_java import execute_java
    context = selected[0].load()(args.operation_id)
    if context["scope"]["operation_id"] != args.operation_id:
        parser.error("host returned a different operation")
    print(json.dumps(execute_java(**context), allow_nan=False, indent=2))
    return 0


def main(argv=None):
    args = sys.argv[1:] if argv is None else argv
    if args and args[0] == "native":
        return native(args[1:])
    if args == ["--version"]:
        print("Paper2Simu",__version__)
        return 0
    if not args or args in (["--help"], ["-h"]):
        print("paper2simu native {research,standalone,check,identity,local,hosts,run} | serve, doctor, renew-window (optional MCP)")
        return 0
    try:
        from .main import main as fallback
    except ModuleNotFoundError as exc:
        if exc.name.split(".")[0] not in {"mcp","mph","uvicorn"}:
            raise
        raise SystemExit("For the optional MCP provider install paper2simu[mcp].") from exc
    return fallback(args)


if __name__ == "__main__":
    sys.exit(main())

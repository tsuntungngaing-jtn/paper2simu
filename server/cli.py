"""Native command dispatcher. Load the optional HTTP/MCP provider lazily."""
import argparse
from importlib import metadata
import json
import sys

from . import __version__


def native(argv=None):
    parser = argparse.ArgumentParser(prog="paper2simu native")
    commands = parser.add_subparsers(dest="action", required=True)
    commands.add_parser("check", help="compile/link, no vendor session").add_argument("root")
    commands.add_parser("identity", help="show compiler and recipe identities only").add_argument("root")
    commands.add_parser("local", help="independently allocated Windows test").add_argument("policy")
    commands.add_parser("hosts", help="list installed resource host entry points")
    run = commands.add_parser("run", help="run one existing authorized host operation")
    run.add_argument("host")
    run.add_argument("operation_id")
    args = parser.parse_args(argv)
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
    context = selected[0].load()(args.operation_id)
    if context["scope"]["operation_id"] != args.operation_id:
        parser.error("host returned a different operation")
    scope = context["scope"]
    route = (scope.get("solver"), scope.get("route"), scope.get("operation"))
    if route == ("comsol", "comsol_java_api", "solve"):
        from .comsol_java import execute_java
        result = execute_java(**context)
    elif route == ("fluent", "fluent_pyfluent", "solve"):
        from .fluent_held_cht import execute_host_cht
        result = execute_host_cht(**context)
    else:
        parser.error("unsupported native solver, route or operation")
    print(json.dumps(result, allow_nan=False, indent=2))
    return 0


def main(argv=None):
    args = sys.argv[1:] if argv is None else argv
    if args and args[0] == "calibrate":
        from .channel_fit import main as fit
        return fit(args[1:])
    if args and args[0] == "channel":
        from .channel import main as channel
        return channel(args[1:])
    if args and args[0] == "model-review":
        from .model_review import main as review
        return review(args[1:])
    if args and args[0] == "native":
        return native(args[1:])
    if args == ["--version"]:
        print("Paper2Simu",__version__)
        return 0
    if not args or args in (["--help"], ["-h"]):
        print("paper2simu native {check,identity,local,hosts,run} | channel {comsol,fluent} MODEL OUTPUT [--solve] | calibrate PLAN OUTPUT [--execute] | model-review SNAPSHOT [--previous FILE] | serve, doctor, renew-window (optional MCP)")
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

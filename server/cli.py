"""Native command dispatcher. Load the optional HTTP/MCP provider lazily."""
import argparse
from importlib import metadata
import json
import sys

from . import __version__


def native(argv=None, *, resource=None):
    parser = argparse.ArgumentParser(prog="paper2simu native")
    commands = parser.add_subparsers(dest="action", required=True)
    connect = commands.add_parser("connect", help="show local vendor route; --open DIR opens and closes without solving")
    connect.add_argument("--open", metavar="NEW_DIR")
    connect.add_argument("--root", help="selected COMSOL Multiphysics installation")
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
    ordinary = commands.add_parser("reproduce", help="execute the selected ordinary cases locally")
    ordinary.add_argument("plan", nargs="?", default="reproduction-cases.json")
    ordinary.add_argument("--status", action="store_true", help="show local case receipts without launching")
    hosts_parser = commands.add_parser("hosts", help="list project and installed native hosts")
    hosts_parser.add_argument("--details", action="store_true")
    prepare = commands.add_parser("prepare", help="read-only project case inspection")
    prepare.add_argument("host")
    prepare.add_argument("operation_id")
    prepare.add_argument("--handoff", required=True)
    run = commands.add_parser("run", help="run one existing authorized host operation")
    run.add_argument("host")
    run.add_argument("operation_id")
    run.add_argument("--resource-host", help="existing trusted resource provider for project-fluent")
    args = parser.parse_args(argv)
    if args.action == "connect":
        from .vendor_connect import main as connect_local
        return connect_local(args)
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
    if args.action == "reproduce":
        from .local_cases import run as reproduce
        try:
            rows = reproduce(args.plan, args.status)
            print(json.dumps(rows, allow_nan=False, indent=2))
            if args.status:
                return 0
            if any(row["state"] == "TIMEOUT" for row in rows):
                return 124
            return 0 if all(row["state"] == "CLOSED" for row in rows) else 1
        except (ValueError, KeyError, TypeError, RuntimeError, OSError) as error:
            print(json.dumps(dict(error=str(error),auto_retry=False)),file=sys.stderr)
            return 2
    hosts = metadata.entry_points(group="paper2simu.native_hosts")
    from . import project_fluent as project
    if args.action == "hosts":
        if args.details:
            print(json.dumps(project.inventory(hosts), indent=2))
        else:
            print(json.dumps(sorted({project.NAME, *(h.name for h in hosts)})))
            if not hosts:
                print("No installed resource hosts in this interpreter. Project host available"
                      " for preparation. No grant inferred. See native hosts --details.", file=sys.stderr)
        return 0
    if args.action == "prepare" or args.host == project.NAME:
        if args.host != project.NAME or any(h.name == project.NAME for h in hosts):
            parser.error("unknown or ambiguous project host")
        try:
            if args.action == "prepare":
                result = project.prepare(args.operation_id, args.handoff)
            else:
                if args.resource_host:
                    matches = [h for h in hosts if h.name == args.resource_host]
                    if resource is not None or len(matches) != 1:
                        parser.error("exactly one original resource host required")
                    resource = matches[0].load()
                result = project.dispatch(args.operation_id, resource)
        except (OSError, ValueError, KeyError, TypeError, RuntimeError) as exc:
            # Never imply zero submissions after an uncertain native response.
            print(json.dumps(dict(error=str(exc), operation_id=args.operation_id,
                                  action=args.action, auto_retry=False)), file=sys.stderr)
            return 2
        print(json.dumps(result, allow_nan=False, indent=2))
        return 0
    if args.resource_host:
        parser.error("--resource-host is only valid for project-fluent")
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
        if "current_round" in context:
            from .fluent_round import execute_round
            result = execute_round(**context)
        else:
            from .fluent_held_cht import execute_host_cht
            result = execute_host_cht(**context)
    else:
        parser.error("unsupported native solver, route or operation")
    print(json.dumps(result, allow_nan=False, indent=2))
    return 0


def main(argv=None):
    args = sys.argv[1:] if argv is None else argv
    if args and args[0] == "workflow":
        from .science_workflow import main as workflow
        return workflow(args[1:])
    if args and args[0] == "t01":
        from .t01 import main as inspect_task
        return inspect_task(args[1:])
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
        print("paper2simu native {connect,reproduce,research,standalone,check,identity,local,hosts,prepare,run} | workflow TASK [--execute] | t01 --task-root PATH | channel {comsol,fluent} MODEL OUTPUT [--solve] | calibrate PLAN OUTPUT [--execute] | model-review SNAPSHOT [--previous FILE] | serve, doctor, renew-window (optional MCP)")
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

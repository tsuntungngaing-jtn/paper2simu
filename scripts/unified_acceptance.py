"""CLI for unified routing and evidence integrity; never runs solver/agent."""
import argparse
import json
from pathlib import Path
from server.unified_acceptance import local_hints,route,verify_bundle

def main():
    parser=argparse.ArgumentParser()
    sub=parser.add_subparsers(dest="action",required=True)
    sub.add_parser("discover")
    r=sub.add_parser("route")
    r.add_argument("profile")
    v=sub.add_parser("verify")
    for arg in ("root","index","manifest","csv"):
        v.add_argument(arg)
    args=parser.parse_args()
    if args.action=="discover":
        out=local_hints()
    elif args.action=="route":
        out=route(json.loads(Path(args.profile).read_bytes()))
    else:
        out=verify_bundle(args.root,args.index,args.manifest,args.csv)
    print(json.dumps(out,ensure_ascii=False,indent=2))
    return 0
if __name__=="__main__":
    raise SystemExit(main())

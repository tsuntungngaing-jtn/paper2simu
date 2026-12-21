"""Offline exchange of numerical hints. Does not enroll, authorize or launch."""
import argparse
import json
from pathlib import Path
import sys

if __name__=="__main__":
    sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
    from server import numerical,transient,local_cases
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("plan",type=Path)
    parser.add_argument("output",type=Path)
    opts=parser.add_mutually_exclusive_group(required=True)
    opts.add_argument("--export-receipt")
    opts.add_argument("--import-profile",type=Path)
    parser.add_argument("--expected")
    args=parser.parse_args()
    path=args.plan.resolve(strict=True)
    plan,=local_cases.selected(path)
    if args.export_receipt:
        selected,=[m for m in transient.history(path.parent,plan) if m["receipt"]==args.export_receipt]
        result=numerical.export(plan,selected)
    else:
        if not args.expected:
            parser.error("supply the original packet digest")
        result=numerical.reuse(plan,json.loads(args.import_profile.read_bytes()),args.expected)
    with args.output.open("x",encoding="utf8") as out:
        json.dump(result,out,indent=2,allow_nan=False)
    print(result.get("sha256",args.expected))

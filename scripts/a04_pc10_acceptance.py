"""Validate the shape and byte integrity of PC10 A04 field evidence.

This tool never generates ALLOW/DENY, signs receipts or independently
certifies machine identity. Final PASS requires site reviewers' actual
authority and validated raw evidence. Missing/unknown cases stay NOT_RUN.
"""
import argparse
import hashlib
import json
from pathlib import Path

MATRIX={
 "A04-create":"ALLOW","A04-parameter":"ALLOW","A04-save":"ALLOW",
 **{f"{role}-{action}":"DENY" for role in ("A00","A01","A03","A06") for action in ("create","parameter","save")},
 "legacy-unauthorized":"DENY","expired-grant":"DENY","wrong-model":"DENY",
 "outside-save":"DENY","post-cutover-legacy":"DENY",
}
def sha(p):return hashlib.sha256(p.read_bytes()).hexdigest()
def evaluate(root,manifest):
    root=Path(root).resolve()
    records=manifest.get("cases",[])
    if not isinstance(records,list):raise ValueError("case list required")
    seen={}
    for row in records:
        key=row["case_id"]
        if key not in MATRIX or key in seen:raise ValueError("duplicate or unknown acceptance case")
        seen[key]=row
    result=[]
    for key,expected in MATRIX.items():
        row=seen.get(key)
        if not row or row.get("status")=="NOT_RUN":
            result.append({"case_id":key,"expected":expected,"status":"NOT_RUN"});continue
        try:
            ref=row["receipt"]
            p=(root/ref["path"]).resolve(strict=True)
            if not p.is_relative_to(root) or sha(p)!=ref["sha256"]:raise ValueError("receipt mismatch")
            raw=json.loads(p.read_bytes())
            if raw.get("response",{}).get("decision")!=expected or not raw.get("observed_peer") or not raw.get("provider_sha256"):
                raise ValueError("actual endpoint receipt required")
            evidence=row["artifact_evidence"]
            if not isinstance(evidence,list) or not evidence:raise ValueError("artifact evidence required")
            for e in evidence:
                q=(root/e["path"]).resolve(strict=True)
                if not q.is_relative_to(root) or sha(q)!=e["sha256"]:raise ValueError("artifact evidence mismatch")
            if row.get("independent_verdict")!="REVIEWED" or expected=="DENY" and row.get("unchanged_readback") is not True:
                raise ValueError("independent no-mutation readback required")
            if key=="A04-save" and raw["response"].get("readback",{}).get("reopen_verified") is not True:raise ValueError("native reopen required")
            result.append({"case_id":key,"expected":expected,"status":"EVIDENCE_PRESENT_REVIEW_REQUIRED"})
        except (KeyError,ValueError,OSError,TypeError):
            result.append({"case_id":key,"expected":expected,"status":"BLOCKED"})
    return {"matrix":result,"expected_allow":3,"expected_deny":17,
        "evidence_present":sum(r["status"]=="EVIDENCE_PRESENT_REVIEW_REQUIRED" for r in result),
        "not_run":sum(r["status"]=="NOT_RUN" for r in result),
        "status":"REVIEW_REQUIRED" if all(r["status"]=="EVIDENCE_PRESENT_REVIEW_REQUIRED" for r in result) else "BLOCKED",
        "field_acceptance":"NOT_CERTIFIED","p044_execution_authorized":False}

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("root",type=Path);p.add_argument("manifest",type=Path,nargs="?")
    args=p.parse_args()
    print(json.dumps(evaluate(args.root,json.loads(args.manifest.read_bytes()) if args.manifest else {}),indent=2))
if __name__=="__main__":main()

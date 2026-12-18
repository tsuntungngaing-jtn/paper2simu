"""Create a blank sidecar for independent review. Never write approval or launch."""
from pathlib import Path
import hashlib,json,sys
def draft(src):
    raw=src.read_bytes()
    plan=json.loads(raw)
    if plan["state"]!="RECORDED" or src.name!="r4-"+plan["key"]+".json":
        raise ValueError("expected completed plan")
    data=dict(plan_sha256=hashlib.sha256(raw).hexdigest(),reviewer="",executor="",checks=[])
    for row in plan["rows"]:
        i=row["request"]["issue"]
        c=dict.fromkeys("locator basis alternative falsifier next_check quantity window source_type target_type evidence sha256 card_id".split(),"")
        c.update(field=i["field"],question=i["question"],domain=i["domain"],unit=i.get("unit",""),status="REVIEW")
        data["checks"].append(c)
    data["resolutions"]=[]
    for prior in sorted(src.parent.glob("r4-*.json")):
        if prior==src:continue
        b=prior.read_bytes()
        old=json.loads(b)
        if old.get("state")!="RECORDED":continue
        for j,r in enumerate(old["rows"]):
            if r["decision"]=="REVIEW":
                data["resolutions"].append(dict(prior_sha256=hashlib.sha256(b).hexdigest(),row=j,
                    current_field="",locator="",finding="",rejected_alternative="",recheck="",evidence="",sha256=""))
    dst=src.with_name("draft-"+src.name)
    with dst.open("x",encoding="utf8") as f:json.dump(data,f,ensure_ascii=False,indent=2)
    return dst
if __name__=="__main__":
    try:print(draft(Path(sys.argv[1])))
    except Exception as e:
        print(json.dumps(dict(state="HOLD_WRITE" if isinstance(e,OSError) else "HOLD_CONFIG",
            error=str(e),winerror=getattr(e,"winerror",None),submitted=False)),file=sys.stderr)
        sys.exit(1)

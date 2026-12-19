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
def scope_review(base, head, plan):
    """Read committed snapshots only. The reviewer supplies an independent plan."""
    import re
    import subprocess

    def git(*args):
        return subprocess.check_output(["git", "--no-replace-objects", *args])

    if not all(re.fullmatch("[0-9a-f]{40}", x) for x in (base, head)):
        raise ValueError("full commit IDs required")
    if plan["base"] != base or not all(
        isinstance(plan[k], str) and plan[k].strip()
        for k in ("request", "frozen", "impact")
    ):
        raise ValueError("missing review context or wrong baseline")
    for rev in (base, head):
        if git("cat-file", "-t", rev).strip() != b"commit":
            raise ValueError("expected commits")
    reviewed = plan["reviewed_sha256"]
    if not isinstance(reviewed, dict) or not reviewed or any(
        not re.fullmatch("[0-9a-f]{64}", digest) for digest in reviewed.values()
    ):
        raise ValueError("expected reviewed blob digests keyed by scientific path")
    raw = git("diff", "--no-ext-diff", "--no-textconv", "--ignore-submodules=none", "--raw", "--no-renames", "--no-abbrev", "-z", base, head, "--")
    entries = raw.split(b"\0")[:-1]
    rows = []
    for meta, name in zip(entries[::2], entries[1::2], strict=True):
        old_mode, mode, old, new, status = meta.decode().split()
        path = name.decode()
        allowed = (
            path in reviewed and path in {
                "server/science_report.py", "server/science_inputs.py",
                "research_design/examples/microchannel_design.json",
            }
            and status == "M" and old_mode == ":100644" and mode == "100644"
        )
        patch = git("--literal-pathspecs", "diff", "--no-color", "--no-ext-diff",
                    "--no-textconv", "--no-renames", "-U0", base, head, "--", path)
        hunks = re.findall(rb"^@@ -([0-9,]+) \+([0-9,]+) @@", patch, re.M)
        digest = hashlib.sha256(git("cat-file", "blob", new)).hexdigest() if allowed else None
        for before, after in hunks or [(b"metadata", b"metadata")]:
            ok = bool(allowed and hunks and digest == reviewed[path])
            rows.append(dict(
                request=plan["request"], file=path, old_lines=before.decode(),
                new_lines=after.decode(), frozen=plan["frozen"],
                impact=plan["impact"] if ok else (
                    "Unreviewed scientific change" if allowed else
                    "New surface outside reviewed scope" if status == "A" else
                    "Frozen file or metadata changed"
                ),
                action="Keep reviewed edit" if ok else "Separate and investigate",
                result="PASS" if ok else "FAIL",
            ))
    passed = bool(rows) and all(r["result"] == "PASS" for r in rows)
    return dict(base=base, head=head, result="PASS" if passed else "FAIL", checks=rows)



if __name__=="__main__":
    try:
        if sys.argv[1] == "--scope":
            _, _, base, head, src = sys.argv
            result = scope_review(base, head, json.loads(Path(src).read_bytes()))
            print(json.dumps(result))
            sys.exit(0 if result["result"] == "PASS" else 1)
        print(draft(Path(sys.argv[1])))
    except Exception as e:
        print(json.dumps(dict(state="HOLD_WRITE" if isinstance(e,OSError) else "HOLD_CONFIG",
            error=str(e),winerror=getattr(e,"winerror",None),submitted=False)),file=sys.stderr)
        sys.exit(1)

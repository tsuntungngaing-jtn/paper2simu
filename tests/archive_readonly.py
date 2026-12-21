"""Read-only archived adapters. No archive modules are imported or executed."""
import hashlib
import json
import sys
import zipfile
from pathlib import Path

from server import adaptive_repair, response_evidence as evidence, assumption_search


def sha(data):
    return hashlib.sha256(data).hexdigest()


def blind_sequence(history, adjustable):
    # Commit the falsifier using the incumbent only, then reveal the next row.
    incumbent = None
    results, past = [], []
    bounds={k:v["bounds"] for k,v in adjustable.items()
            if v.get("basis") and v.get("unit") not in (None,"category") and v.get("bounds")}
    for t in history:
        test = evidence.prediction(incumbent["residuals"]) if incumbent else None
        point,method=None,"NO_BOUND_CONTINUOUS_AXIS"
        if incumbent and bounds and bounds.keys()<=incumbent["point"].keys():
            point,method=assumption_search.propose(bounds,past,incumbent)
        # Only now reveal the actual selection and its values. No new native release.
        current = dict(asset=t["asset"],method=t["method"],scores=t["scores"],point=t["point"])
        valid = (t["events"].get("reopen")=="VERIFIED" and
                 t["events"]["termination"]=="CONVERGED" and
                 all(v.get("status") in ("PASS","FAIL") for v in current["scores"].values()))
        if valid:
            current["residuals"] = assumption_search.loss(current["scores"])
        verdict = evidence.evaluate(test,current.get("residuals")) if test else None
        if valid and assumption_search.retain(incumbent,current):
            incumbent = current
        past.append(current)
        results.append(dict(asset=t["asset"],test=test,observed_point=current["point"],
                            offline_proposal=point,planner=method,actual_trial_test=verdict,
                            actual_method=current["method"],eligible=valid))
    # Grade after all proposals are sealed. Never assign a different point's outcome.
    for i,entry in enumerate(results):
        point=entry["offline_proposal"]
        if point is None:
            continue
        match=next((j for j in range(i,len(past)) if past[j]["point"]==point and "residuals" in past[j]),None)
        entry["first_future_exact_match"]=match
        entry["offline_proposal_test"]=evidence.evaluate(entry["test"],
            None if match is None else past[match]["residuals"])
    return results


def prepare(clinic, archive, article):
    # No field file, improvement history, future scores or decisions used.
    draft=(clinic/"PC8-004-scores.review.json").read_bytes()
    binding=json.loads((clinic/"PC8-004-task-fields.review.json").read_bytes())
    assert sha(draft)==binding["score_binding"]["sha256"]
    spec=json.loads(draft)
    result={"004":dict(source=sha(draft),status=spec["provenance"]["status"],
                       checks=evidence.design({}, {}, spec["reports"],spec["metrics"]))}
    raw=(clinic/"PC7-C1-100-original-8e5e77c9.zip").read_bytes()
    with zipfile.ZipFile(clinic/"PC7-C1-100-original-8e5e77c9.zip") as z:
        sub=json.loads(z.read("submitted.json"))
        result["021"]=dict(source=sha(raw),adjustable=list(sub["adjustable"]),
                           checks=evidence.design({}, {}, [],sub["metrics"]))
    with zipfile.ZipFile(archive) as z:
        submitted=json.loads(z.read(next(k for k in z.namelist() if k.endswith("/submitted.json"))))
        paper=article.read_bytes()
        assert sha(paper)==submitted["repair_source"]["paper_sha256"]
        cond=evidence.scoped_conditions(adaptive_repair.pages(paper,True),submitted["physics"]["conditions"])
        plan=json.loads(z.read("run21/plan.json"))
        reports=plan["reports"]
        baseline=json.loads(z.read("run21/baseline/manifest.json"))["sha256"]
        assert baseline["prepared.cas.h5"]==submitted["asset_sha256"]
        assert baseline["status.json"]==sha(z.read("run21/baseline/status.json"))
        assets={submitted["asset_sha256"]:"run21/baseline/status.json"}
        for k in z.namelist():
            if not k.endswith("/prepared.json"):
                continue
            receipt=json.loads(z.read(k))
            assert receipt["parent_sha256"]==submitted["asset_sha256"]
            assets[receipt["sha256"]]=k.rsplit("/",1)[0]+"/status.json"
        entries={}
        for asset,key in sorted(assets.items()):
            status=json.loads(z.read(key))
            assert status["phase"]=="COMPLETE"
            entries[asset]=dict(status_sha256=sha(z.read(key)),status_key=key,
                                checks=evidence.design(cond,status,reports))
        result["024"]=dict(conditions=cond,source=sha(paper),reports=reports,assets=entries,
                           metrics=submitted["metrics"],adjustable=submitted["adjustable"])
    return result


def reveal(clinic,archive,article,fields,frozen):
    expected=prepare(clinic,archive,article)
    assert frozen==expected
    report={}
    with zipfile.ZipFile(clinic/"PC7-C1-100-original-8e5e77c9.zip") as z:
        history=json.loads(z.read("improvement.json"))["history"]
        report["021"]=dict(sequence=blind_sequence(history,json.loads(z.read("submitted.json"))["adjustable"]),scope="scores only; missing linked native and raw fields")
    report["004"]=dict(scope="review only; no solved data or blind outcome",
                       checks=frozen["004"]["checks"])
    f=json.loads(fields.read_bytes())
    data=frozen["024"]
    assert set(f)==set(data["assets"])
    trials=[]
    with zipfile.ZipFile(archive) as z:
        history=json.loads(z.read(next(k for k in z.namelist() if k.endswith("/improvement.json"))))["history"]
        seq=blind_sequence(history,data["adjustable"])
        for i,t in enumerate(history):
            key=t["asset"]
            assert f[key]["index"]==i
            row=data["assets"][key]
            native=json.loads(z.read(row["status_key"]))
            assert row["checks"]==evidence.design(data["conditions"],native,data["reports"])
            # The predeclared report identities and predicted SI values are frozen above.
            result=evidence.compare(data["conditions"],data["metrics"],native,data["reports"],
                                   f[key]["raw"],t["scores"],t["events"].get("reopen")=="VERIFIED")
            trials.append(dict(index=i,check=result,termination=t["events"]["termination"],**seq[i]))
    report["024"]=dict(trials=trials,fields_sha256=sha(fields.read_bytes()),
                       archive_sha256=sha(archive.read_bytes()))
    return report


if __name__=="__main__":
    action,clinic,archive,article,fields,plan=sys.argv[1:]
    args=tuple(map(Path,(clinic,archive,article)))
    if action=="prepare":
        result=prepare(*args)
    elif action=="reveal":
        result=reveal(*args,Path(fields),json.loads(Path(plan).read_bytes()))
        result["plan_sha256"]=sha(Path(plan).read_bytes())
    else:
        raise ValueError(action)
    print(json.dumps(result,ensure_ascii=True,indent=2,allow_nan=False))

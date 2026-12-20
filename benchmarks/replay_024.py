"""Offline only. Observations are revealed after choosing a coordinate."""
import json,sqlite3,sys,random
from pathlib import Path
from statistics import median
from server.basin_search import capacity,choose
from server.assumption_search import retain


def load(root):
    data=json.loads(next(root.glob(".paper2simu-science/*/improvement.json")).read_bytes())
    db=root/".paper2simu-local/cases.sqlite3"
    with sqlite3.connect(db.as_uri()+"?mode=ro",uri=True) as conn:
        ledger={r["input_sha256"]:r for table in ["cases","case_revisions"]
                for raw, in conn.execute("select data from "+table) for r in [json.loads(raw)]}
    trials=[]
    for i,t in enumerate(data["history"]):
        r=ledger[t["asset"]]
        assert r["first_submit_ns"]==data["first_submit_ns"] and r["deadline_ns"]==data["deadline_ns"]
        cost=r["finished_ns"]-r.get("started_ns",r["first_submit_ns"])
        assert cost>0 and r["submissions"]==1
        rec=dict(point=t["point"],cost=cost,index=i)
        if t["decision"] in ("KEEP","REVERT") and t["events"]["reopen"]=="VERIFIED":
            rec.update(residuals=t["residuals"])
        trials.append(rec)
    return trials


def play(trials,seconds,mode,seed=0):
    available=list(trials)
    rng=random.Random(seed)
    h,valid=[],[]
    left=seconds*10**9
    best=None
    while available and left>0:
        if not h:
            idx=0
        else:
            b=capacity([t["cost"] for t in h],left,0,None)
            if not b["slots"]:
                break
            if mode=="search":
                p,info=choose(valid,best,dict(d_inlet=(.2,.4),property_case=(1,4)),
                    h,{},b,catalogue=[a["point"] for a in available])
                if not p:
                    break
                idx=next(i for i,a in enumerate(available) if a["point"]==p)
            elif mode=="random":
                idx=rng.randrange(len(available))
            else:
                idx=0
        trial=available.pop(idx)
        left-=trial["cost"]
        if left<0:
            break
        h.append(trial)
        if "residuals" in trial:
            valid.append(trial)
            if retain(best,trial):
                best=trial
    return dict(order=[t["index"] for t in h],best=best["index"],
                worst_pct=round(max(abs(float(r)) for r in best["residuals"].values())*15,3),
                invalid=len(h)-len(valid),seconds=round(seconds-max(left,0)/1e9,2))


def compare(data):
    # Repeated coordinates at different iteration caps cannot be treated as independent options.
    unique={}
    for row in data:
        unique.setdefault(tuple(sorted(row["point"].items())),row)
    pool=list(unique.values())
    results=dict(total=len(data),scored=sum("residuals" in t for t in data),unique=len(pool))
    for seconds in (1200,2400,3600,7200,14400):
        a=play(pool,seconds,"search")
        r=[play(pool,seconds,"random",i)["worst_pct"] for i in range(200)]
        results[seconds]=dict(search=a,chronological=play(pool,seconds,"original"),
                random_median=median(r),strictly_beats=sum(v>a["worst_pct"] for v in r))
    return results


if __name__=="__main__":
    print(json.dumps(compare(load(Path(sys.argv[1]).resolve())),indent=2))

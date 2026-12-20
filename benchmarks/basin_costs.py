"""Sequential duration checks. Compare each forecast to the next same-case job."""
import csv,json,sys
from pathlib import Path
from collections import defaultdict
from benchmarks.replay_024 import load
from server.basin_search import capacity


def check(groups):
    forecasts=[]
    for costs in groups.values():
        for i,actual in enumerate(costs[1:],1):
            est=capacity(costs[:i],14400*10**9,0,None)["forecast_ns"]
            forecasts.append((est>=actual,costs[i-1]>=actual,actual/est,max(costs[:i])>=actual))
    return dict(jobs=sum(map(len,groups.values())),pairs=len(forecasts),
        prefix_max=sum(t[3] for t in forecasts),covered=sum(t[0] for t in forecasts),previous_only=sum(t[1] for t in forecasts),
        max_ratio=round(max(t[2] for t in forecasts),3))


if __name__=="__main__":
    root=Path(sys.argv[2])
    out={"024":check({"024":[t["cost"] for t in load(Path(sys.argv[1]).resolve())]})}
    for paper,path,key,time in [("005","005/trials.csv","case_id","elapsed_processes_s"),
                                ("008","008-19*.csv","工况","原生进程_s"),
                                ("056","P056/trial.csv","job","native_s")]:
        groups=defaultdict(list)
        with next(root.glob(path)).open(encoding="utf-8-sig") as f:
            for t in csv.DictReader(f):
                case=t[key].split("-")[0] if paper=="056" else t[key]
                groups[case].append(round(float(t[time])*1e9))
        out[paper]=check(groups)
    print(json.dumps(out,indent=2))

"""Paired toy checks of the two selectors. No simulation claims."""
from server.adaptive_repair import propose
from server.assumption_search import retain
import json,statistics


def cases(x,y):
    a,b=x-.5,y-.5
    return {
        "bowl": 50*((x-.74)**2+(y-.28)**2),
        "two_wells": min(1.3+25*((x-.22)**2+(y-.25)**2),50*((x-.79)**2+(y-.83)**2)),
        "saddle": 80*((a*a-.12)**2+b*b),
        "rotated_saddle": 80*(((a+b)**2/2-.12)**2+(a-b)**2/2),
        "curved_valley": 5*((1-2*x)**2+20*(y-(2*x)**2)**2)
    }


def run(name,start,n,version):
    p=dict(x=start[0],y=start[1])
    bounds=dict(x=(0,1),y=(0,1))
    history=[]
    best=None
    for i in range(n):
        v=cases(**p)[name]
        t=dict(point=p,residuals=dict(loss=v))
        history.append(t)
        if retain(best,t):
            best=t
        if v<1 or i==n-1:
            break
        doc=dict(improvement=dict(trial_policy=version+"-v1",parameter_learning="paired-v1"))
        note=dict(text_pages=1,domains=[],knowledge={"geometry":{"hits":[]}},locked={},
                  fields={k:dict(bounds=v,domain="geometry",action="ASSUMPTION") for k,v in bounds.items()},
                  planning_budget=dict(slots=n-i-1))
        report=dict(queue=[dict(domain="calibration")])
        _,p,_=propose(doc,report,dict(history=history),note)
        if not p:
            break
    return dict(best=best["residuals"]["loss"],evaluations=len(history))


if __name__=="__main__":
    starts=[(.5,.5),(.1,.1),(.1,.9),(.9,.1),(.9,.9),(.25,.25),(.25,.75),(.75,.25),(.75,.75)]
    report={}
    for name in cases(0,0):
        report[name]={}
        for ver in ("response","basin"):
            rows=[run(name,s,16,ver) for s in starts]
            report[name][ver]=dict(success=sum(r["best"]<1 for r in rows),
                median_loss=statistics.median(r["best"] for r in rows),runs=rows)
    print(json.dumps(report,indent=2))

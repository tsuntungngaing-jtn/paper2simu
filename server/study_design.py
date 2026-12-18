"""Pure next-point policy. No solver, disk writes, clock reset or authority."""
from itertools import product
from math import isfinite
from . import assumption_search as old


def archive(valid):
    def v(t):
        return tuple(abs(float(t["residuals"][k])) for k in sorted(t["residuals"]))
    front = []
    for t in valid:
        y = v(t)
        if any(all(a <= b for a,b in zip(x,y)) for x,_ in front):
            continue
        front = [(x,r) for x,r in front if not all(a <= b for a,b in zip(y,x))]
        front.append((y,t))
    return [r["asset"] for _,r in front]


def plan(doc, valid, best, bounds, history):
    names = sorted(bounds)
    n = len(names)
    metrics = sorted(best["residuals"])
    if not n or not metrics or any(set(t["residuals"]) != set(metrics) for t in valid):
        return None
    if any(not isfinite(float(x)) for t in valid for x in t["residuals"].values()):
        return None
    center = best["point"]
    lo = [float(bounds[k][0]) for k in names]
    span = [float(bounds[k][1])-a for a,k in zip(lo,names)]
    if not all(s > 0 and isfinite(s) for s in span):
        return None
    def norm(t):
        return [(float(t["point"][k])-a)/s for k,a,s in zip(names,lo,span)]
    def point(x):
        return dict(center, **{k:min(float(bounds[k][1]),max(a,a+s*float(z)))
                               for k,a,s,z in zip(names,lo,span,x)})
    def key(p):
        return tuple(round((float(p[k])-a)/s,10) for k,a,s in zip(names,lo,span))
    seen = {key(t["point"]) for t in history}
    known = {key(t["point"]):t for t in valid}
    worst = max(metrics,key=lambda k:abs(float(best["residuals"][k])))
    cap = doc["improvement"].get("max_revisions")
    slots = cap-len(history)+1 if type(cap) is int else 10**6
    # For replay, estimate only from timestamps already persisted before this decision.
    if len(history)>1:
        elapsed = (history[-1]["submission_ns"]-history[0]["submission_ns"])/1e9
        if elapsed>0:
            slots = min(slots,max(1,int((14400-elapsed)*(len(history)-1)/elapsed)))
    elif type(cap) is not int:
        slots = 1
    loss = [max(abs(float(v)) for v in t["residuals"].values()) for t in valid]
    stalled = len(loss)>=5 and min(loss[-3:])>=min(loss[:-3])*.995
    report = dict(axes=names,metrics=metrics,worst=worst,pareto=archive(valid),
                  plateau=stalled,estimated_slots=slots,paired={},alternatives=[])
    def result(p,m):
        return p,m,dict(report,method=m,proposal=p)
    moves=[]
    for k,s in zip(names,span):
        line = sorted([t for t in valid if all(t["point"][j]==v for j,v in center.items() if j!=k)],
                      key=lambda t:t["point"][k])
        if len(line)>1:
            stats={}
            for name in metrics:
                y=[float(t["residuals"][name]) for t in line]
                stats[name]=dict(span=max(y)-min(y),turns=[
                    dict(kind="peak" if y[i]>y[i-1] else "valley",
                         bracket=[t["point"][k] for t in line[i-1:i+2]])
                    for i in range(1,len(y)-1) if (y[i]-y[i-1])*(y[i+1]-y[i])<0])
            report["paired"][k]=stats
        p,m=old.propose({k:bounds[k]},history,best)
        if p and key(p) not in seen:
            score=min(abs(float(p[k])-float(t["point"][k])) for t in line)/s
            moves.append((m.startswith("bracket"),len(line)==1,score,k,p,m))
    if moves and max(moves)[0] and not stalled and n<4:
        return result(*max(moves)[-2:])
    if n>=4 and slots>=2*(n+1) and len(valid)<=2:
        report["start_morris"]=True
    if n>=4 and (report.get("start_morris") or doc["improvement"].get("screen")=="morris"
                 or any(all(abs(3*v-round(3*v))<1e-8 for v in x)
                        and any(.1<v<.9 for v in x) for x in map(norm,valid))):
        import numpy as np
        from .fit_search import morris
        class Missing(Exception):
            pass
        def evaluate(x):
            p=point(x)
            t=known.get(key(p))
            if t is None:
                raise Missing(p)
            return {"residuals":[float(t["residuals"][k]) for k in metrics]}
        try:
            report["mu_star"]=morris(evaluate,n,2,np.random.default_rng(42))
        except Missing as e:
            if key(e.args[0]) not in seen:
                return result(e.args[0],"morris_screen")
    if moves and (max(moves)[0] or max(moves)[1]) and not stalled:
        return result(*max(moves)[-2:])
    if n==2 and not stalled:
        corners=list(product([0.,1.],repeat=2))
        if all(x in known for x in corners):
            report["interaction"]={k:sum((1 if x[0]==x[1] else -1)*float(known[x]["residuals"][k])
                                           for x in corners) for k in metrics}
        for x in corners+[(.5,.5)]:
            if x not in seen:
                return result(point(x),"factorial" if x in corners else "center")
    if len(valid)>=max(4,n+1):
        import numpy as np
        from .fit_search import expected_improvement
        rng=np.random.default_rng(42+len(history))
        x=np.array([norm(t) for t in valid])
        c=rng.random((512,n))
        if not stalled:
            c[:256]=np.clip(np.array(norm(best))+rng.normal(0,.12,(256,n)),0,1)
        if "mu_star" in report and n>3 and not stalled:
            order=np.argsort(np.max(report["mu_star"],axis=1))
            c[:,order[:-3]]=np.array(norm(best))[order[:-3]]
        ei=expected_improvement(x,loss,c)
        if not np.all(np.isfinite(ei)):
            return None
        if stalled:
            ei=ei+np.array([np.linalg.norm(x-z,axis=1).min() for z in c])*.1
        for i in np.argsort(-ei):
            p=point(c[i])
            if key(p) not in seen:
                report["alternatives"].append(p)
                if len(report["alternatives"])==3:
                    break
        if report["alternatives"]:
            return result(report["alternatives"][0],"gp_explore" if stalled else "gp_ei")
    if moves:
        return result(*max(moves)[-2:])
    return None

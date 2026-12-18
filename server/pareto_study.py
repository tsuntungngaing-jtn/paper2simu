"""Sequential independent-output GP, Monte Carlo expected hypervolume improvement.
Cost = absolute signed residual in tolerance units. No model authority here.
"""
from pathlib import Path
import json
import numpy as np
from .material_study import KEY,CASES
from .study_design import archive


def books(tags):
    g=json.loads((Path(__file__).resolve().parents[1]/"agent-knowledge/packs/Optimization21/knowledge-graph.json").read_bytes())
    src={s["id"]:s for s in g["sources"]}
    return [dict(h,title=src[h["source_id"]]["title"],sha=src[h["source_id"]]["sha256"])
            for h in g["evidence"] if h["chapter"] in tags]


def raw(t):
    if not t.get("folder"):
        return {}
    try:
        x=json.loads((Path(t["folder"])/"readback.json").read_bytes())
        d={k:v[0] for item in x["raw"] for k,v in item.items()}
        return dict(mass=d["minput"],heat_net=d["qinlet"]+d["qoutlet"]+d["qheater"],
                    hot=d["tmax"],cold=d["tmin"],pressure=d["pin"]-d["pout"],
                    volume=d["fluidvolume"],heated=d["heatarea"],wet=d["pairarea"])
    except (KeyError,ValueError,TypeError,OSError,IndexError):
        return {}


def investigate(rows,axes,metrics):
    turns=[]
    for k in axes:
        groups={}
        for r in rows:
            groups.setdefault(tuple(sorted((a,b) for a,b in r["point"].items() if a!=k)),[]).append(r)
        for line in groups.values():
            line.sort(key=lambda r:r["point"][k])
            for trio in zip(line,line[1:],line[2:]):
                x=[r["point"][k] for r in trio]
                if not x[0]<x[1]<x[2]:
                    continue
                for m in metrics:
                    y=[float(r["residuals"][m]) for r in trio]
                    if (y[1]-y[0])*(y[2]-y[1])>=0:
                        continue
                    obs=[raw(t) for t in trio]
                    mechanism=[]
                    if all(obs):
                        for field in obs[0]:
                            a,b,c=[t[field] for t in obs]
                            if (b-a)*(c-b)<0:
                                mechanism.append(field)
                    turns.append(dict(axis=k,metric=m,levels=x,kind="peak" if y[1]>y[0] else "valley",
                        prominence=min(abs(y[1]-y[i]) for i in (0,2)),responses=y,
                        assets=[t["asset"] for t in trio],diagnostics=obs,co_turns=mechanism,
                        interpretation="coincident reversal only, investigate flow redistribution, hotspot and heat balance; no causal claim"))
    return sorted(turns,key=lambda t:-t["prominence"])


def acquisition(X,Y,C,rng):
    # GP posterior sampled in signed space. Integrate the fraction of each new
    # dominated box not already covered by the measured non-dominated frontier.
    def kernel(a,b):
        return np.exp(-np.sum((a[:,None,:]-b[None,:,:])**2,axis=2)/(2*.46**2))
    K=kernel(X,X)
    L=np.linalg.cholesky(K+np.eye(len(K))*1e-6)
    V=np.linalg.solve(L,kernel(X,C))
    mean=Y.mean(axis=0)
    mu=mean+V.T@np.linalg.solve(L,Y-mean)
    sd=np.sqrt(np.maximum(1-(V*V).sum(axis=0),1e-12))[:,None]*np.maximum(Y.std(axis=0),.35)
    ref=np.maximum(1.25,np.abs(Y).max(axis=0)*1.15)
    eps=rng.normal(size=(256,Y.shape[1]))
    samples=np.abs(mu[:,None,:]+sd[:,None,:]*eps)/ref
    width=np.maximum(1-samples,0)
    probe=samples+width*rng.random(eps.shape)
    vol=width.prod(axis=2)
    for y in np.abs(Y)/ref:
        vol[np.all(probe>=y,axis=2)]=0
    return vol.mean(axis=1),ref


def choose(valid,best,bounds,history,policy=None):
    keys=sorted(set(bounds)-{KEY})
    metrics=sorted(best["residuals"])
    center=best["point"]
    seen=[r["point"] for r in history]
    rng=np.random.default_rng(1729+len(history))
    y=np.array([[float(t["residuals"][k]) for k in metrics] for t in valid])
    if not np.isfinite(y).all():
        return None
    losses=np.abs(y).max(axis=1)
    stale=len(valid)>=5 and losses[-3:].min()>=.995*losses[:-3].min()
    turns=investigate(valid,keys,metrics)
    pool=[]
    def add(p):
        if p not in seen and p not in pool and all(bounds[k][0]<=p[k]<=bounds[k][1] for k in bounds):
            pool.append(p)
    # Paired contrasts isolate material effects from geometry. Only when the
    # paper study explicitly enrolled this set of conditional alternatives.
    if KEY in bounds:
        for profile in CASES:
            add(dict(valid[0]["point"],property_case=profile))
    stage="material_pairs"
    if not pool:
        stage="expand" if stale else "local_global"
        for t in turns:
            if not all(t["assets"][1]==r["asset"] or r["point"][t["axis"]]!=t["levels"][1]
                       for r in [best]):
                continue
            mid=next(r["point"] for r in valid if r["asset"]==t["assets"][1])
            a,b,c=t["levels"]
            for v in ((a+b)/2,(b+c)/2):
                add(dict(mid,**{t["axis"]:v}))
            if pool and not stale:
                stage="peak_flanks"
                break
        if stage!="peak_flanks":
            for k in keys:
                lo,hi=bounds[k]
                for v in (lo,hi,(lo+hi)/2):
                    add(dict(center,**{k:v}))
            for i in range(128):
                p=center.copy()
                for k in keys:
                    lo,hi=bounds[k]
                    p[k]=float(rng.uniform(lo,hi) if stale or i%2 else
                               np.clip(rng.normal(center[k],(hi-lo)*.13),lo,hi))
                if KEY in bounds and i%3==0:
                    p[KEY]=int(rng.integers(1,5))
                add(p)
    if not pool:
        return None
    def encode(p):
        x=[(p[k]-bounds[k][0])/(bounds[k][1]-bounds[k][0]) for k in keys]
        if KEY in bounds:
            x.extend([.5*(p[KEY]>=3),.5*(p[KEY] in (2,4))])
        return x
    X=np.array([encode(t["point"]) for t in valid])
    C=np.array([encode(p) for p in pool])
    score,ref=acquisition(X,y,C,rng)
    if not np.isfinite(score).all():
        return None
    distance=np.linalg.norm(C[:,None,:]-X,axis=2).min(axis=1)
    rank=score.copy()
    if stale or score.max()==0:
        rank+=distance*max(.0001,score.max()*.35)
    policy_data=None
    method="MC_EHVI"
    if policy:
        from .strategy22 import rank as select
        # A stalled point consumes one exploration slot, regardless of numerical retries.
        failed=set()
        for t in reversed(history):
            if "residuals" in t:
                break
            if t.get("events",{}).get("termination")=="LIMIT_UNCONFIRMED":
                failed.add(tuple(sorted(t["point"].items())))
        updated,method,policy_data=select(X,y,C,valid,metrics,policy,len(failed))
        if updated is not None:
            rank=updated
    ids=np.argsort(-rank)
    evidence=books({"pareto","ehvi","gp","review","identifiability"}|({"peak"} if turns else set())|({"plateau"} if stale else set()))
    info=dict(metrics=metrics,method="MC_EHVI",observations=len(valid),stage=stage,plateau=bool(stale),
              front=archive(valid),reference=ref.tolist(),samples=256,turns=turns[:6],
              alternatives=[dict(point=pool[i],ehvi=float(score[i]),rank=float(rank[i])) for i in ids[:4]],
              sources=evidence,profiles={str(k):v for k,v in CASES.items()} if KEY in bounds else {},
              diagnostics=[raw(t) for t in valid[-4:]])
    if policy_data:
        info.update(strategy=policy_data,method=method,plateau=policy_data["plateau"])
        for a in info["alternatives"]:
            a["legacy_ehvi"]=a.pop("ehvi")
    return pool[ids[0]],method,info

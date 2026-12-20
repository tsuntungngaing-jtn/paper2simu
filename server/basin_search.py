"""Sequential bounded search. No solver, filesystem or acceptance authority."""
import math
import numpy as np

VERSION = "basin-v1"
CATEGORY = "property_case"


def capacity(durations, remaining, reserve, limit):
    """All times in ns. Include failed work and do not spend the closeout reserve."""
    if not durations or min(durations) <= 0 or reserve < 0:
        raise ValueError("missing or invalid observed duration")
    cost = max(max(durations), math.ceil(1.15 * sum(durations[-3:])/len(durations[-3:])))
    slots = max(0, (remaining-reserve-1)//cost)
    if limit is not None:
        slots = max(0, min(limit, slots))
    return dict(remaining_ns=remaining, reserve_ns=reserve, observed_ns=durations[-1],
                forecast_ns=cost, slots=int(slots))


def halton(i, base):
    x, weight = 0., 1.
    while i:
        i, digit = divmod(i, base)
        weight /= base
        x += digit*weight
    return x


def posterior(x, y, candidates):
    """Fixed-scale RBF GP on signed per-metric residuals. No fitted confidence claims."""
    def kernel(a,b):
        return np.exp(-np.sum((a[:,None,:]-b[None,:,:])**2, axis=2)/(.32**2*2))
    k = kernel(x,x) + .0001*np.eye(len(x))
    cross = kernel(candidates,x)
    center = y.mean(axis=0)
    weights = np.linalg.solve(k, cross.T).T
    mean = center + weights @ (y-center)
    uncertainty = np.sqrt(np.maximum(0, 1-(weights*cross).sum(axis=1)))
    return mean, uncertainty


def choose(valid, best, bounds, history, config, budget, *, catalogue=None):
    """A catalogue is only for offline ranking of previously evaluated coordinates."""
    slots = budget["slots"]
    info = dict(version=VERSION, budget=budget, observations=len(valid))
    if slots < 1:
        return None,dict(info,route="insufficient_time")
    keys = sorted(set(bounds)-{CATEGORY})
    if len(keys)>6 or (not keys and CATEGORY not in bounds):
        return None,dict(info,route="review_definition",next_check="Screen independent dimensions")
    categories = [None]
    if CATEGORY in bounds:
        if tuple(bounds[CATEGORY]) != (1,4):
            raise ValueError("unsupported material alternatives")
        categories = [1,2,3,4]
    center = best["point"]
    names = sorted(best["residuals"])
    if not names or any(sorted(t["residuals"])!=names for t in valid):
        raise ValueError("incomparable targets")
    lo = np.array([bounds[k][0] for k in keys],float)
    width = np.array([bounds[k][1] for k in keys],float)-lo
    res = np.array([config.get("resolution",{}).get(k,0.) for k in keys],float)
    if np.any(width<=0) or np.any(res<0) or not np.isfinite([lo,width,res]).all():
        raise ValueError("invalid range or resolution")
    def encode(p):
        z = (np.array([p[k] for k in keys],float)-lo)/width
        if not np.isfinite(z).all() or np.any(z<0) or np.any(z>1):
            raise ValueError("point outside prior")
        if CATEGORY in bounds:
            if p[CATEGORY] not in categories:
                raise ValueError("invalid material")
            z = np.r_[z,[float(p[CATEGORY]==c) for c in categories]]
        return z
    def decode(z,cat):
        p = center.copy()
        p.update({k:float(np.clip(v,*bounds[k])) for k,v in zip(keys,lo+width*np.clip(z,0,1))})
        if CATEGORY in bounds:
            p[CATEGORY]=cat
        return p
    # Do not fit across changes to fixed inputs or numerical controls.
    def same(p):
        return all(p.get(k)==v for k,v in center.items() if k not in bounds)
    valid = [t for t in valid if same(t["point"])]
    x = np.array([encode(t["point"]) for t in valid])
    y = np.array([[float(t["residuals"][k]) for k in names] for t in valid])
    if not np.isfinite(y).all():
        raise ValueError("nonfinite response")
    losses = abs(y).max(axis=1)
    n,d = len(x),len(keys)
    last = int(np.argmin(losses))
    stale = n-1-last
    info.update(observations=n,stale=stale,target=max(names,key=lambda k:abs(float(best["residuals"][k]))))
    if n>=4 and np.max(np.ptp(y[-4:],axis=0)) <= .005*max(1.,max(losses[-4:])) and stale>=2:
        return None,dict(info,route="review_definition",next_check="Flat response: check active inputs and QoI extraction")
    # Retain spatially distinct promising centers, including other material profiles.
    centers = [encode(center)]
    for i in np.argsort(losses,kind="stable"):
        if len(centers)>=3:
            break
        if min(np.linalg.norm(x[i]-c) for c in centers)>.22:
            centers.append(x[i])
    radius = max(.015625,.25/(2**min(4,stale)))
    # Tighten spacing only near the incumbent after a resolved local response.
    distance = np.linalg.norm(x-centers[0],axis=1)
    nearby = np.flatnonzero((distance>0)&(distance<.15))
    refine = len(nearby)>=2 and np.ptp(losses[nearby])>.005*max(1.,losses.min())
    if refine:
        radius = max(.00001,min(radius,float(min(distance[nearby]))/2))
    info["refined_spacing"] = bool(refine)
    pool = []
    if catalogue is not None:
        pool = list(catalogue)
    else:
        for cat in categories:
            pool.append(decode(centers[0][:d],cat))
            for i in range(1,97):
                pool.append(decode([halton(i,b) for b in (2,3,5,7,11,13)[:d]],cat))
        for c in centers:
            cat = categories[int(np.argmax(c[d:]))] if CATEGORY in bounds else None
            for direction in list(np.eye(d))+[np.ones(d),np.array([(-1.)**i for i in range(d)])]:
                for side in (-1,1):
                    pool.append(decode(c[:d]+side*radius*direction,cat))
    seen = np.array([encode(t["point"]) for t in history if same(t["point"])])
    floor = np.maximum(res/width,.001)
    if CATEGORY in bounds:
        floor = np.r_[floor,np.ones(4)]
    pool = [p for p in pool if same(p)]
    if not pool:
        return None,dict(info,route="review_definition",next_check="No comparable candidates")
    c = np.array([encode(p) for p in pool])
    delta = np.abs(c[:,None,:]-seen[None,:,:])
    eligible = np.all(np.any(delta>=floor,axis=2),axis=1)
    if refine:
        fine = np.maximum(res/width,.00001)
        if CATEGORY in bounds:
            fine = np.r_[fine,np.ones(4)]
        local_zone = np.linalg.norm(c-centers[0],axis=1)<.05
        eligible |= local_zone & np.all(np.any(delta>=fine,axis=2),axis=1)
    ids = np.flatnonzero(eligible)
    if not len(ids):
        return None,dict(info,route="review_definition",next_check="No distinct in-range candidates")
    spread = np.linalg.norm(delta,axis=2).min(axis=1)
    near = np.linalg.norm(c-centers[0],axis=1)
    if config.get("trial_policy")=="ai-basin-v1":
        # Only offer already filtered candidates. The reviewer cannot inject a vector.
        info["options"]={"EXPLORE":pool[int(ids[np.argmax(spread[ids])])]}
    route = "global_cover"
    score = -spread
    # A reliable one-dimensional crossing takes precedence over generic sampling.
    if d==1 and len(categories)==1 and catalogue is None and n>=2:
        from .assumption_search import propose
        candidate,method = propose(bounds,valid,best)
        if candidate and method.startswith("bracket"):
            if np.all(np.any(np.abs(encode(candidate)-seen)>=floor,axis=1)):
                return candidate,dict(info,route=method,axis=keys[0],prediction="Reduce worst signed mismatch",
                                      falsifier="No improvement after reopen")
    if n>=max(3,d+1) or slots<=2:
        # Bound dense factorization even on very cheap, long campaigns.
        fit = np.unique(np.r_[np.argsort(losses,kind="stable")[:48],
                              np.arange(max(0,n-80),n)])
        mean,u = posterior(x[fit],y[fit],c)
        info["fit_rows"] = len(fit)
        prior = np.abs([float(best["residuals"][k]) for k in names])
        penalty = np.maximum(abs(mean[:,prior<1])-1,0).sum(axis=1)
        score = abs(mean).max(axis=1)+penalty
        local = ids[near[ids]<=max(.1,radius*math.sqrt(max(1,d)))]
        if "options" in info and len(local) and n>1:
            info["options"]["REFINE"]=pool[int(local[np.argmin(np.round(score[local],10))])]
        if n==1:
            route,score = "single_probe",-spread
        elif stale>=3 and slots>=3 and stale%3==0:
            route,score = "global_restart",-spread
        elif len(local) and (slots<=2 or (stale<2 and n%4!=0)):
            route,ids = "local_refine",local
            score -= .05*u
        else:
            route = "multi_basin"
            score -= (.6 if slots>2 else .05)*u*np.maximum(1.,np.median(losses))
    idx = int(ids[np.argmin(np.round(score[ids],10))])
    point = pool[idx]
    changed = [k for k in sorted(bounds) if point[k]!=center[k]]
    return point,dict(info,route=route,axis=changed[0],axes=changed,centers=len(centers),
                      radius=radius,nearest_distance=round(float(spread[idx]),10),
                      prediction="Reduce worst normalized mismatch without losing passing metrics",
                      falsifier="No improvement or lost metric on verified reopen")

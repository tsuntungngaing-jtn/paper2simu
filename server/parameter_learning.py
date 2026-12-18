"""Rank existing admissible moves using paired changes in tolerance units."""
from .assumption_search import propose
from math import isfinite


def select(valid,best,bounds,history):
    worst=max(best["residuals"],key=lambda k:abs(float(best["residuals"][k])))
    stats={}
    moves=[]
    for key,interval in sorted(bounds.items()):
        line=[t for t in valid if all(t["point"][k]==v for k,v in best["point"].items() if k!=key)]
        line.sort(key=lambda t:t["point"][key])
        if len(line)<2:
            return None
        effects={}
        extrema={}
        for metric in best["residuals"]:
            y=[float(t["residuals"][metric]) for t in line]
            if not all(map(isfinite,y)):
                return None
            effects[metric]=max(y)-min(y)
            extrema[metric]=[dict(value=line[i]["point"][key],kind="peak" if y[i]>y[i-1] else "valley")
                             for i in range(1,len(y)-1) if (y[i]-y[i-1])*(y[i+1]-y[i])<0]
        stats[key]=dict(n=len(line),span=effects,possible_extrema=extrema)
        p,m=propose({key:interval},history,best)
        if p:
            width=min(abs(p[key]-t["point"][key]) for t in line)/(interval[1]-interval[0])
            score=width*effects[worst]
            stats[key]["priority"]=score
            if score>0 and isfinite(score):
                moves.append((m.startswith("bracket"),score,key,p,m))
    if moves:
        _,_,key,p,m=max(moves)
        return key,p,m,dict(target=worst,axes=stats,rule="paired-v1")

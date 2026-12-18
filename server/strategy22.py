"""Optional policy for new studies and explicitly authorized continuations."""
import os,json,subprocess,time
from pathlib import Path
import numpy as np
from . import revision_assets,science_workflow as wf

def engine(payload,folder,deadline,replay):
    key=wf.digest(payload)
    path=folder/("acquisition-"+key+".json")
    if path.exists():
        data=wf.read(path)
        if data["query"]!=key or data["checksum"]!=wf.digest(data["result"]):
            raise ValueError("invalid acquisition cache")
        return data["result"]
    if replay:
        raise ValueError("missing original acquisition")
    exe=os.environ.get("P2S_BO_PYTHON","")
    left=(deadline-time.time_ns())/1e9
    result={}
    if os.path.isabs(exe) and left>20:
        try:
            p=subprocess.run([exe,"-I","-B",str(Path(__file__).with_name("bo_worker.py"))],
                input=json.dumps(payload),text=True,capture_output=True,timeout=min(left-10,90),check=True)
            result=json.loads(p.stdout)
        except (OSError,subprocess.SubprocessError,ValueError) as e:
            result=dict(unavailable=type(e).__name__)
    revision_assets.immutable(path,wf.encode(dict(query=key,result=result,checksum=wf.digest(result))).encode())
    return result

def rank(X,y,C,history,metrics,ctx,failed=0):
    folder,deadline,replay=ctx
    loss=np.abs(y).max(axis=1)
    incumbent=history[0]
    from .assumption_search import retain
    best=[]
    for t in history:
        if retain(incumbent,t):
            incumbent=t
        best.append(max(abs(float(v)) for v in incumbent["residuals"].values()))
    stale=len(best)>=5 and best[-1]>=.995*best[-4]
    delta=np.linalg.norm(C[:,None,:]-X[None,:,:],axis=2)
    spread=delta.min(axis=1)
    data=dict(plateau=bool(stale),best_trace=best,window=3,improvement_threshold=.005)
    if history[-1].get("folder") and (Path(history[-1]["folder"])/"result.dat.h5").is_file():
        payload=dict(mode="extrema",folder=history[-1]["folder"],asset=history[-1]["asset"])
        data["native_extrema"]=engine(payload,folder,deadline,replay)
    if stale:
        # Alternate between a design covering gaps and a local minimax surrogate.
        last=max([i for i in range(1,len(best)) if best[i]<best[i-1]*.995] or [0])
        step=(len(best)-max(last+4,5)+failed)%3
        if step==0:
            return spread,"space_filling",data
        if step==1:
            k=np.exp(-np.linalg.norm(X[:,None,:]-X[None,:,:],axis=2)**2/.32)
            pred=y.mean(axis=0)+np.exp(-delta**2/.32)@np.linalg.solve(k+np.eye(len(k))*1e-5,y-y.mean(axis=0))
            old=np.abs([float(incumbent["residuals"][m]) for m in metrics])
            cost=np.max(np.abs(pred),axis=1)+np.maximum(np.abs(pred[:,old<1])-1,0).sum(axis=1)
            return -cost+.05*spread,"protected_minimax",data
    if len(y)>=4 and y.shape[1]>1:
        r=engine(dict(mode="qnehvi",x=X.tolist(),y=y.tolist(),c=C.tolist()),folder,deadline,replay)
        if "scores" in r and len(r["scores"])==len(C):
            s=np.asarray(r.pop("scores"))
            data.update(backend=r)
            if s.max()>0:
                return s,"qNEHVI",data
            return spread,"zero_gain_expand",data
        data["fallback"]=r.get("unavailable","backend unconfigured or low time")
    return None,"MC_EHVI",data

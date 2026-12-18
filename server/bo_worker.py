"""Optional isolated CPU optimizer. No native solver access."""
import sys,json
import numpy as np

def nehvi(data):
    import torch,botorch
    from botorch.models import SingleTaskGP
    from botorch.fit import fit_gpytorch_mll
    from botorch.sampling.normal import SobolQMCNormalSampler
    from botorch.acquisition.multi_objective.monte_carlo import qNoisyExpectedHypervolumeImprovement
    from gpytorch.mlls import ExactMarginalLogLikelihood
    torch.set_num_threads(1)
    torch.manual_seed(42)
    x,y,c=[torch.tensor(data[k],dtype=torch.double) for k in ("x","y","c")]
    ref=torch.clamp(y.abs().amax(dim=0)*1.15,min=1.25)
    model=SingleTaskGP(x,-y.abs()/ref)
    fit_gpytorch_mll(ExactMarginalLogLikelihood(model.likelihood,model),optimizer_kwargs={"options":{"maxiter":60}})
    sampler=SobolQMCNormalSampler(torch.Size([128]),seed=42)
    acq=qNoisyExpectedHypervolumeImprovement(model=model,ref_point=[-1.]*y.shape[1],
        X_baseline=x,sampler=sampler,prune_baseline=False)
    batches=c.unsqueeze(1) if c.ndim==2 else c
    with torch.no_grad():
        value=torch.cat([acq(chunk) for chunk in batches.split(16)])
    if not torch.isfinite(value).all():
        raise ValueError("nonfinite hypervolume")
    return dict(scores=value.tolist(),ref=ref.tolist(),q=batches.shape[1],samples=128,version=botorch.__version__)

def sobol(data):
    from SALib.sample.sobol import sample
    from SALib.analyze.sobol import analyze
    from scipy.linalg import solve
    x=np.array(data["x"])
    y=np.array(data["y"])
    problem=dict(num_vars=x.shape[1],names=data["names"],bounds=data["bounds"])
    scale=np.diff(problem["bounds"]).ravel()
    x=(x-np.array(problem["bounds"])[:,0])/scale
    if x.shape[1]<2 or len(x)<max(12,4*x.shape[1]) or np.any(np.ptp(x,axis=0)==0):
        return dict(status="INSUFFICIENT_INDEPENDENT_DESIGN")
    def kernel(a,b):
        return np.exp(-np.sum((a[:,None]-b[None,:])**2,axis=2)/.32)
    k=kernel(x,x)+np.eye(len(x))*1e-6
    inv=solve(k,np.eye(len(x)),assume_a="pos")
    center=y.mean(axis=0)
    weights=inv@(y-center)
    rmse=np.sqrt(np.mean((weights/inv.diagonal()[:,None])**2,axis=0))
    z=sample(problem,512,calc_second_order=False,seed=42)
    z=(z-np.array(problem["bounds"])[:,0])/scale
    pred=np.vstack([kernel(batch,x)@weights+center for batch in np.array_split(z,16)])
    results=[]
    for i,v in enumerate(pred.T):
        if np.ptp(v)<1e-10:
            results.append(None)
            continue
        r=analyze(problem,v,calc_second_order=False,seed=42)
        results.append({k:r[k].tolist() for k in ("S1","ST","S1_conf","ST_conf")})
    return dict(status="SURROGATE_ONLY",names=problem["names"],loo_rmse=rmse.tolist(),indices=results)

if __name__=="__main__":
    req=json.load(sys.stdin)
    if req.get("mode")=="extrema":
        from pathlib import Path
        sys.path.insert(0,str(Path(__file__).resolve().parent))
        from temperature_map import track
        result=track(req["folder"])
    else:
        result=(sobol if req.get("mode")=="sobol" else nehvi)(req)
    print(json.dumps(result,allow_nan=False))

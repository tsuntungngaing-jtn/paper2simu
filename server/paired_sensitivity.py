"""Bounded, advisory analysis of comparable native observations. No solver calls."""
import json,sys,hashlib
from pathlib import Path
from decimal import Decimal
import numpy as np
from scipy.optimize import differential_evolution
from scipy.stats import qmc
from .fit_search import expected_improvement
from .assumption_search import retain

def analyse(d):
    rows=d['rows']; keys=list(d['bounds']); metrics=list(d['refs'])
    for k in keys:
        if d.get('roles',{}).get(k,'tentative')!='tentative':
            raise ValueError('only tentative axes may vary')
    if not rows or not keys or not metrics: raise ValueError('empty')
    if len({r['id'] for r in rows})!=len(rows): raise ValueError('duplicate id')
    lo,hi=np.array(list(d['bounds'].values()),float).T
    for r in rows:
        if set(r['x'])!=set(keys) or set(r['y'])!=set(metrics) or r.get('valid',True)!=True:
            raise ValueError('noncomparable data')
    X=np.array([[r['x'][k] for k in keys] for r in rows],float)
    Y=np.array([[r['y'][k] for k in metrics] for r in rows],float)
    ref=np.array(list(d['refs'].values()),float)
    scale=np.array([d.get('abs_tol',{}).get(m,abs(v)*.15) for m,v in zip(metrics,ref)])
    if any(not np.isfinite(z).all() for z in [lo,hi,X,Y,ref,scale]) or np.any(hi<=lo) or np.any(X<lo) or np.any(X>hi) or np.any(scale<=0):raise ValueError('invalid bounds or tolerances')
    x=(X-lo)/(hi-lo); n,p=x.shape
    if len(set(map(tuple,x.round(11))))!=n:raise ValueError('duplicate design; keep replicates separately')
    def residual(k,r):
        a=Decimal(str(r['y'][k]));b=Decimal(str(d['refs'][k]))
        return str((a-b)/Decimal(str(d.get('abs_tol',{}).get(k,abs(b)*Decimal('.15')))))
    scores=[dict(id=r['id'],residuals={k:residual(k,r) for k in metrics}) for r in rows]
    best=None
    for i,t in enumerate(scores):
        t['keep']=retain(best,t)
        if t['keep']:best=t;idx=i
    E=np.array([[float(t['residuals'][k]) for k in metrics] for t in scores])
    losses=np.max(abs(E),axis=1);protected=abs(E[idx])<1
    ans=dict(trials=scores,incumbent=best['id'],diagnostics={},proposal=None,advisory_only=True)
    def point(z):return dict(zip(keys,(lo+z*(hi-lo)).tolist()))
    def novel(z):return np.min(np.max(abs(x-z),axis=1))>1e-8
    queue=[];mat=[]
    for j,k in enumerate(keys):
        delta=x-x[0];same=np.all(abs(np.delete(delta,j,axis=1))<1e-9,axis=1)
        pairs=[]
        for b in np.where(same & (delta[:,j]>1e-9))[0]:
            a=np.where(same & (abs(delta[:,j]+delta[b,j])<1e-9))[0]
            if not len(a):continue
            a=a[0];h=X[b,j]-X[0,j]
            L=(Y[0]-Y[a])/h;R=(Y[b]-Y[0])/h;D=(L+R)/2
            pairs.append(dict(h=float(h),minus=rows[a]['id'],plus=rows[b]['id'],slope=D.tolist(),left=L.tolist(),right=R.tolist(),scaled=(D*(hi[j]-lo[j])/scale).tolist()))
        pairs.sort(key=lambda a:-a['h'])
        labels={}
        for m,name in enumerate(metrics):
            values=[r['slope'][m] for r in pairs]
            floor=float(d.get('noise',{}).get(name,0))
            if not np.isfinite(floor) or floor<0:raise ValueError('noise floor')
            if pairs and any(min(abs(r['left'][m]),abs(r['right'][m]))*r['h']<=floor for r in pairs) and floor>0:flag='NOISE_LIMITED'
            elif len(values)<2:flag='INSUFFICIENT_STEPS'
            elif any(r['left'][m]*r['right'][m]<=0 for r in pairs) or min(values)*max(values)<=0:flag='UNSTABLE_OR_FLAT'
            elif np.ptp(values)>.3*max(map(abs,values)):flag='STEP_DEPENDENT'
            else:flag='SIGN_CONSISTENT'
            labels[name]=flag
        ans['diagnostics'][k]=dict(pairs=pairs,metrics=metrics,flags=labels)
        if pairs:mat.append(pairs[-1]['scaled'])
        radius=min(x[0,j],1-x[0,j])
        for step,f in enumerate((1,.5)):
            for sign in (-1,1):
                z=x[0].copy();z[j]+=sign*radius*f
                if radius>1e-7 and novel(z):queue.append((step,j,sign,z))
    ans['sensitivity_convention']='physical slopes and signed slopes times parameter span divided by acceptance tolerance'
    ans['noise_checked_for']=list(d.get('noise',{}))
    ans['rank_upper_bound']=min(p,len(metrics))
    if len(mat)==p:ans['local_numeric_rank']=int(np.linalg.matrix_rank(np.array(mat)))
    ans['current_protected']=[k for k,m in zip(metrics,protected) if m]
    ans['identifiability_warning']=bool(len(metrics)<p or ans.get('local_numeric_rank',p)<p)
    if protected.all():ans['stop']='ALL_METRICS_WITHIN_TOLERANCE';return ans
    if queue:
        z=queue[0][3] if len(queue)==1 else min(queue,key=lambda v:v[:3])[3]
        ans['proposal']=dict(method='paired_probe',x=point(z),prediction=None,reason='test direction, not guaranteed improvement')
        return ans
    if all(all(f=='NOISE_LIMITED' for f in diag['flags'].values()) for diag in ans['diagnostics'].values()):
        ans['stop']='HOLD_CHECK_NUMERICAL_DRIFT';return ans
    if n<max(4,p+1):
        z=qmc.LatinHypercube(d=p,seed=42).random(64)
        ans['proposal']=dict(method='LHS_space_filling',x=point(max(z,key=lambda v:np.min(np.linalg.norm(x-v,axis=1)))),prediction=None)
        return ans
    # Match fit_search GP kernel, hyperparameters fixed; no claim of calibrated uncertainty.
    def K(a,b):return np.exp(-np.sum((a[:,None]-b[None,:])**2,axis=2)/.18)
    mean=Y.mean(0);w=np.linalg.solve(K(x,x)+np.eye(n)*1e-8,Y-mean)
    def predict(z):return mean+K(z,x)@w
    def objective(z):
        z=np.atleast_2d(z.T)
        pred=abs((predict(z)-ref)/scale)
        feasible=(pred[:,protected]<1).all(axis=1)
        far=np.min(np.max(abs(z[:,None]-x[None,:]),axis=2),axis=1)>.005
        return np.where(feasible & far,-expected_improvement(x,losses,z),1e6)
    result=differential_evolution(objective,[(0.,1.)]*p,seed=42,popsize=12,maxiter=45,vectorized=True,updating='deferred',polish=False)
    if result.fun>=0:ans['stop']='NO_ELIGIBLE_GP_CANDIDATE';return ans
    z=result.x;pred=predict(z[None])[0]
    ans['proposal']=dict(method='continuous_GP_EI',x=point(z),prediction=dict(zip(metrics,pred.tolist())),predicted_delta=dict(zip(metrics,(pred-Y[idx]).tolist())),standardized_EI=-float(result.fun),reason='exploration and improvement; verify physically before execution')
    return ans

def reconcile(plan,observed,refs):
    proposal=plan['proposal']
    if not proposal or set(observed['x'])!=set(proposal['x']) or not all(np.isclose(observed['x'][k],v,rtol=1e-7,atol=1e-12) for k,v in proposal['x'].items()):raise ValueError('point mismatch')
    if set(observed['y'])!=set(refs):raise ValueError('metric mismatch')
    pred=proposal['prediction']
    result={}
    for k,v in observed['y'].items():
        item=dict(actual=v,predicted=pred[k] if pred else None,actual_minus_prediction=v-pred[k] if pred else None)
        if pred:
            dx=proposal['predicted_delta'][k]
            actual_delta=v-(pred[k]-dx)
            item.update(predicted_delta=dx,actual_delta=actual_delta,direction_match=bool(np.sign(dx)==np.sign(actual_delta)))
        result[k]=item
    return result

if __name__=='__main__':
    src,dst=map(Path,sys.argv[1:]);raw=src.read_bytes()
    data=json.loads(raw.decode('utf-8-sig'))
    out=analyse(data);out['input_sha256']=hashlib.sha256(raw).hexdigest()
    out['module_sha256']=hashlib.sha256(Path(__file__).read_bytes()).hexdigest()
    if data.get('previous'):out['reconciliation']=reconcile(data['previous'],data['rows'][-1],data['refs'])
    buf=json.dumps(out,ensure_ascii=False,indent=2,allow_nan=False)
    with dst.open('x',encoding='utf8') as f:f.write(buf)

from server.continuation import authorized
from server.strategy22 import rank
from server.science_workflow import digest
import numpy as np
import pytest,json

def test_cap(tmp_path):
    base=dict(state="CLOSED",submissions=1,operation_id="A",input_sha256="a",
              first_submit_ns=55,deadline_ns=99,active_at_close=0)
    r=dict(base,input_sha256="b",correction_contract="K")
    doc=dict(revision=dict(authorized=True))
    p=tmp_path/"continue-original.json"
    assert not authorized(tmp_path,doc,base,[r],"K",1)
    data=dict(action="continue_until_original_deadline",authorized=True,operation="A",contract="K",
              prior_limit=1,first_submit_ns=55,deadline_ns=99,prior=["a","b"],task=digest(doc))
    p.write_text(json.dumps(data))
    (tmp_path/"correction-contract.json").write_text('{"contract":"K"}')
    assert authorized(tmp_path,doc,base,[r],"K",1)
    for k,v in [("active_at_close",1),("state","SUBMITTED"),("first_submit_ns",51),("deadline_ns",101),
                ("operation_id","B"),("correction_contract","X"),("input_sha256","x")]:
        with pytest.raises(ValueError):
            authorized(tmp_path,doc,base,[dict(r,**{k:v})],"K",1)

def test_adapt(tmp_path):
    for n,method in [(5,"space_filling"),(6,"protected_minimax")]:
        h=[dict(residuals={"x":str(2+i),"y":"0.2"}) for i in range(n)]
        X=np.arange(n)[:,None]/n
        Y=np.array([[i+2,.2] for i in range(n)])
        _,got,d=rank(X,Y,np.array([[.4],[.6]]),h,["x","y"],(tmp_path,0,False))
        assert got==method and d["plateau"]


def test_stalled_stream(tmp_path):
    from server.stagnation import redirect
    import hashlib
    row=dict(operation_id='op',input_sha256='x',deadline_ns=2,folder=str(tmp_path),solver='fluent')
    d=dict(operation='op',input_sha256='x',deadline_ns=2,folder=str(tmp_path),source='session-v1')
    trials=[dict(residuals={'a':1}),dict(events={'termination':'LIMIT_UNCONFIRMED'},asset='x',iteration_cap=200)]
    for ratio in (0.3,1.0):
        d['lines']=[f'{i} {1 if i<140 else ratio}' for i in range(1,201)]
        b=json.dumps(d).encode()
        (tmp_path/'iteration-output.json').write_bytes(b)
        row['returned']=dict(output_sha256=hashlib.sha256(b).hexdigest())
        assert bool(redirect(row,trials,100))==(ratio==1.0)
        assert redirect(dict(row,deadline_ns=3),trials,100) is None
        assert redirect(row,trials[1:],100) is None
        assert redirect(dict(row,returned={}),trials,100) is None

def test_stall_switch(tmp_path):
    h=[dict(residuals={"x":str(2+i),"y":"0.2"}) for i in range(5)]
    x=np.arange(5)[:,None]/5
    y=np.array([[i+2,.2] for i in range(5)])
    _,got,_=rank(x,y,np.array([[.4],[.6]]),h,["x","y"],(tmp_path,0,False),1)
    assert got=="protected_minimax"

def test_discard_unmeasured_only():
    from server.corrective import excluded_retry
    row=dict(state='CLOSED',exit_code=0,returned={'iteration_limit':700})
    events=dict(termination='LIMIT_UNCONFIRMED',actual_iterations=700,save='VERIFIED',reopen='VERIFIED',reopen_iterations='UNKNOWN')
    t=dict(events=events,point={'a':1},diagnosis=[dict(domain='metric',read_only=True)])
    p=dict(iteration_cap=350,point=t['point'])
    def check(trial=t,prior=p):
        return excluded_retry(row,trial,prior,{'unresolved':[]},700)
    assert check()
    assert not check(dict(t,residuals={'x':1}))
    assert not check(t,dict(p,point={'a':2}))
    assert not check(dict(t,events=dict(events,reopen='UNKNOWN')))
    assert not check(dict(t,events=dict(events,termination='CONVERGED')))

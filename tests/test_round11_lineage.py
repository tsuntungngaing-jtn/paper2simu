"""Retained synthetic histories, not native validation."""
import hashlib
import json
import pytest
from server.optimization_contract import evaluate, _history_value
from server.review_authority import ReviewAuthority, content_digest

def setup_case(root, candidate=308.97, average=False):
    kind="time_average" if average else "terminal_time"
    window={"start":0 if average else 30,"end":30,
            "aggregation":"trapezoidal_time_mean" if average else "terminal_sample"}
    def ident(label):
        return dict(case_id="case",plan_sha256="a"*64,model_sha256="b"*64,
                    operation_id="op-"+label,run_id="run-"+label,solution_id="sol-"+label,
                    dataset_id="ds-"+label,provider_instance="runtime")
    lineage={k:ident(k) for k in ("baseline","candidate")}
    ref=309.65 if average else 308.97
    c=dict(objective_type=kind,expression="2*Ts/3+Ti/3",selection="plate",unit="K",
           evaluation_time=30,algorithm="MMA",direction="min",reference_objective=ref,
           reference_baseline=310.33,gain_absolute_tolerance=.5,
           constraints={"gamma":{"lower":0,"upper":1}},lineage=lineage,extraction_window=window)
    index={}
    def put(key,obj):
        data=json.dumps(obj).encode()
        (root/key).write_bytes(data)
        index[key]={"path":key,"sha256":hashlib.sha256(data).hexdigest()}
    for label,end in (("baseline",310.33),("candidate",candidate)):
        hist=label+"-history"
        put(hist,dict(lineage=lineage[label],extraction_window=window,
                      samples=[[0,310.33],[30,end]] if average else [[30,end]]))
        put(label,dict(receipt_id=label,lineage=lineage[label],extraction_window=window,
                       contract_sha256=content_digest(c),native_terminal=True,fresh_solution=True,
                       history_artifact_id=hist,objective_binding={k:c[k] for k in
                       ("objective_type","expression","selection","unit","algorithm","evaluation_time")}))
    r=dict(c,contract_sha256=content_digest(c),objective=(310.33+candidate)/2 if average else candidate,
           baseline=310.33,constraint_values={"gamma":.5},fresh_solution=True,native_terminal=True,
           converged=True,independent_validation=True,lineage_receipts={"baseline":"baseline","candidate":"candidate"})
    auth=ReviewAuthority("a"*64,content_digest(index),lambda k,v:True)
    return c,r,dict(root=root,index=index,authority=auth)

@pytest.mark.parametrize("candidate,expected",[(308.97,"PASS_ADDITIONAL_CHECKS"),(310.33,"FAIL_ADDITIONAL_CHECKS")])
def test_terminal(tmp_path,candidate,expected):
    c,r,kw=setup_case(tmp_path,candidate)
    x=evaluate(c,r,**kw)
    assert x["status"]==expected and not x["reproduction_pass"]
    assert x["objective_relative_error"]<.15
    r["constraint_values"]["gamma"]=1.1
    assert evaluate(c,r,**kw)["status"]=="FAIL_ADDITIONAL_CHECKS"

def test_old_run_even_with_true_boolean(tmp_path):
    c,r,kw=setup_case(tmp_path)
    r["lineage"]=json.loads(json.dumps(r["lineage"]))
    r["lineage"]["candidate"]["run_id"]="old"
    with pytest.raises(ValueError,match="lineage"):
        evaluate(c,r,**kw)

def test_average_and_nonlinear_holdout(tmp_path):
    c,r,kw=setup_case(tmp_path,average=True)
    assert evaluate(c,r,**kw)["gain_observed"]==pytest.approx(.68)
    w={"start":0,"end":30,"aggregation":"trapezoidal_time_mean"}
    assert _history_value([[0,310.33],[10,310.1],[30,308.97]],w,"time_average")==pytest.approx((10*(310.33+310.1)/2+20*(310.1+308.97)/2)/30)
    with pytest.raises(ValueError,match="window"):
        _history_value([[1,310.33],[30,308.97]],w,"time_average")
    r["objective"]-=1
    with pytest.raises(ValueError,match="retained extraction"):
        evaluate(c,r,**kw)

import json
from types import SimpleNamespace
from unittest.mock import patch

import pytest
from server import discovery as d, review_evidence as evidence


def test_review_binding(tmp_path):
    task=tmp_path/"task.json"
    task.write_text(json.dumps(dict(improvement=dict(trial_policy="response-v1",
        pivot_strategy="physics-discovery-v1"))))
    owner=SimpleNamespace(task=task,root=tmp_path.resolve(),key="profile")
    rows=[dict(input_sha256="model",state="CLOSED")]
    data=dict(asset="model",enrollment="profile",finding="check export node",source_sha256="f"*64)
    file=tmp_path/"review-evidence.json"
    file.write_text(json.dumps(data))
    assert evidence.refresh(owner,rows,{}) and owner.supplement==data
    assert not evidence.refresh(owner,rows,dict(review_key=d.wf.digest([1,data])))
    file.write_text(json.dumps(dict(data,asset="other")))
    assert evidence.read(owner,rows) is None
    file.write_text(json.dumps(dict(data,deadline_ns=20)))
    with pytest.raises(ValueError):
        evidence.read(owner,rows)


def test_veto_pivot_replay(tmp_path):
    first=dict(mechanism="heat",changes=[dict(field="x",value=1)],parameters=[],
               direction="increase",expected_value=2,target="T")
    other=dict(first,mechanism="loss",changes=[dict(field="x",value=2)])
    owner=SimpleNamespace(supplement=dict(asset="h",finding="inspect"))
    def ask(folder,out,base,contract,ctx,prompt,*args):
        if prompt==d.CRITIC:
            return dict({k:ctx["experiment"]==other for k in d.REVIEW["required"]},reason="review")
        trials=[first]
        if "exhausted" in ctx:
            assert ctx["exhausted"]["diagnostic"]["finding"]=="inspect"
            trials.append(other)
        return dict(diagnosis="check",next_check="inspect",trials=trials)
    def run(replay):
        return d.search(tmp_path,dict(agent_calls=[]),dict(deadline_ns=77),"contract",
            dict(history=[dict(asset="h")],parent_state={}),replay,5,{},
            dict(point={},asset="h",residuals=[]),dict(x=dict(value=0)))
    with patch.object(d,"ask",ask),patch.object(d,"validate",return_value=(1,dict(x=2))), \
            patch.object(d.response_evidence,"prediction",return_value={}):
        assert run(True)["point"] is None
        token=d.managed_job.binding.set(owner)
        try:
            chosen=run(False)
            assert chosen["point"]==dict(x=2)
            assert chosen["trial_plan"]["deadline_ns"]==77
            assert chosen["research"]["rejected"]==["repeat of exhausted mechanism or changes"]
            owner.supplement=None
            assert run(True)==chosen
        finally:
            d.managed_job.binding.reset(token)


def test_refine_retains_parent(tmp_path):
    import hashlib
    from pathlib import Path
    from server import implementation_controls as impl
    raw=b"flux=71; n=/*p2s:n*/4;"
    stamp=hashlib.sha256(raw).hexdigest()
    path=tmp_path/("repair-"+stamp+".java")
    path.write_bytes(raw)
    doc=dict(controls=[dict(key="n",role="resolution",source="paper",upper=16,post_physics=8)])
    trial=dict(point=dict(n=4,flux=71),asset=stamp,decision="KEEP",events=dict(reopen="VERIFIED"),
               residuals=[1],trial_plan=dict(state=dict(flux=71)))
    note=dict(unresolved=[],text_pages=[1],knowledge=dict(numerics=dict(hits=[1],query="mesh")))
    point,method=impl.choose(doc,dict(history=[trial]),note,physical_trial=True)
    assert method=="RETAINED_RESOLUTION"
    note["trial_plan"]=dict(prior_asset=stamp,state=dict(flux=71))
    def build(p):
        return impl.refine(tmp_path,doc,dict(solver="comsol"),dict(input_sha256="base"),p,note,True)
    assert Path(build(point)["recipe"]).read_bytes()==b"flux=71; n=/*p2s:n*/8.0;"
    with pytest.raises(ValueError):
        build(dict(point,flux=72))
    path.write_bytes(b"changed")
    with pytest.raises(ValueError):
        build(point)


def test_failed_build_exclusion_by_prefix(tmp_path):
    from server.unreleased_revision import excluded_points
    from server.workflow_progress import action
    rows=[dict(input_sha256="base"),dict(input_sha256="rejected",unreleased_sha256="seal",
          attempted_point=dict(x=1)),dict(input_sha256="next")]
    excluded=excluded_points(rows)
    assert excluded=={"base":[dict(x=1)]}
    result=action(dict(state="REVIEW_FAILED_BUILD"),dict(phase="CLOSED",deadline_ns=70))
    assert result["step"]=="REVIEW_FAILED_BUILD" and not result["case_complete"]
    ctx=dict(failed_build_points_do_not_repeat=excluded["base"],parent_state={})
    trials=[dict(mechanism="model",changes=[dict(field="x",value=i)],parameters=[],
            direction="increase",expected_value=2,target="T") for i in (1,2)]
    answers=[dict(diagnosis="check",next_check="inspect",trials=trials),
             dict({k:True for k in d.REVIEW["required"]},reason="review")]
    def validate(t,ctx):
        return 1,dict(x=t["changes"][0]["value"])
    with patch.object(d,"ask",side_effect=answers),patch.object(d,"validate",validate), \
            patch.object(d.response_evidence,"prediction",return_value={}):
        chosen=d.search(tmp_path,dict(agent_calls=[]),dict(deadline_ns=77),"contract",
            ctx,False,5,{},dict(point={},asset="base",residuals=[]),dict(x=dict(value=0)))
    assert chosen["point"]==dict(x=2)
    assert chosen["research"]["rejected"]==["previously failed preparation"]

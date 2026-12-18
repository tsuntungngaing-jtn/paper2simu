"""One geometry-only correction before parameter fitting, under the existing parent."""
from copy import deepcopy
import time
from . import local_cases,channel_revision as builder,case_revision,revision_assets
from .science_workflow import read,encode,digest


def correct(task,execute=False):
    from .improve_case import history
    from .science_workflow import undefined_metrics
    root=task.resolve().parent
    doc=read(task)
    cfg=doc.get("improvement",{})
    if "inlet_area_target" not in cfg or not doc.get("construction") or doc.get("environment_block"):
        return None
    plan_path=(root/doc["plan"]).resolve()
    if plan_path.parent!=root:
        raise ValueError("foreign plan")
    plan,=local_cases.selected(plan_path)
    if plan.get("solver")!="fluent" or local_cases.identity(plan)!=local_cases.identity(doc):
        return None
    base,rows=history(root,plan)
    if not base or base.get("state")!="CLOSED" or base.get("active_at_close")!=0:
        return None
    folder=(root/plan["case"]).resolve().parent
    if not folder.is_relative_to(root):
        raise ValueError("nonlocal build")
    item=read(folder/"input.json")
    model=item["model"]
    if not model.get("program") or model["program"]["spec"].get("cad_backend")=="structured":
        return None
    if base["plan_sha256"]!=local_cases.fr.content_digest(plan):
        raise ValueError("original plan changed")
    if undefined_metrics(doc.get("metrics",{})):
        raise ValueError("invalid correction metrics")
    if base["deadline_ns"]<=time.time_ns():
        raise ValueError("original case expired")
    if base["input_sha256"]!=builder.check(folder,item,read(folder/"job.json")):
        raise ValueError("changed parent case")
    manifest=read(folder/"manifest.json")["sha256"]
    for k in ("input.json","status.json","channel.msh","prepared.cas.h5","job.json"):
        if manifest[k]!=local_cases.fr._hash(folder/k):
            raise ValueError("parent artifact changed")
    status=read(folder/"status.json")
    result=deepcopy(item)
    spec=result["model"]["program"]["spec"]
    tol=cfg.get("inlet_area_target",.01)
    target=status["derived"].get("cad")
    before=status["mesh"].get("inlet_relative_error")
    if not target:
        from .cad_route import choose
        target=choose(dict(model["program"],spec=dict(spec,cad_area_tol=tol)),status["derived"]["layout"])
        if target:
            before=target["relative_error"]
    if not 0<tol<1:
        raise ValueError("invalid inlet area target")
    if not target or before<=tol:
        return None
    spec.update(cad_backend="solidworks",cad_area_tol=tol)
    builder.channel.compile_case(result["model"])
    report=dict(state="CAD_CORRECTION",before=before,target=tol,
                deadline_ns=base["deadline_ns"],new_submissions=0)
    if rows:
        return dict(state="EXISTING_REVISION",deadline_ns=base["deadline_ns"],new_submissions=0,
                    attempts=[dict(state=v["state"],sha256=v["input_sha256"]) for v in rows])
    if not execute:
        return report
    limit=cfg.get("max_revisions",0)
    if (doc.get("revision",{}).get("authorized") is not True or
        not (limit=="until_deadline" or type(limit) is int and limit>0)):
        raise ValueError("no authorized revision")
    work=root/".paper2simu-science"/digest(list(local_cases.identity(plan)[:2]))[:24]
    work.mkdir(parents=True,exist_ok=True)
    contract=digest(["CAD_AREA",base["input_sha256"],base["deadline_ns"],result])
    point={"inlet_area_target":tol}
    asset=builder.prepare(root,work,doc,plan,base,point,result,contract)
    candidate=dict(plan,case=asset["case"],case_sha256=asset["sha256"])
    from .round_events import describe
    if describe(base)["termination"]=="LIMIT_UNCONFIRMED" and "limit_retry_iterations" in cfg:
        cap=cfg["limit_retry_iterations"]
        if type(cap) is not int or cap<=plan["iterations"]:
            raise ValueError("expected higher numerical iteration limit")
        candidate["iterations"]=cap
    from pathlib import Path
    after=read(Path(asset["source"]))["mesh"]["inlet_relative_error"]
    if after>=report["before"] or after>tol:
        raise ValueError("no measured CAD improvement")
    revision=dict(doc["revision"],input_sha256=asset["sha256"],parent_sha256=base["input_sha256"])
    new=root/("cad-plan-"+contract[:20]+".json")
    request=root/("cad-request-"+contract[:20]+".json")
    revision_assets.immutable(new,encode(candidate).encode())
    revision_assets.immutable(request,encode(dict(doc,revision=revision)).encode())
    receipt=case_revision.run(new,True,request)
    report.update(receipt,after=after)
    report["outcome"]=receipt["state"]
    if base.get("science_snapshot_sha256") and receipt.get("scientific_pass"):
        report["state"]="CONDITIONAL_PASS"
    return report

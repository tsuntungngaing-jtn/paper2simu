"""Opt-in, single-axis template rebuilds. Never launch a process from this module."""
import os, sqlite3, time
from contextlib import closing
from decimal import Decimal
from pathlib import Path
from . import channel_revision as builder, assumption_search as search
from .recovery import need, read, digest
from .science_workflow import digest as fingerprint

def enabled(doc):
    return "after_prepared" in doc.get("improvement", {})

def contract(root, doc):
    cfg = doc["improvement"]
    policy = cfg["after_prepared"]
    req = doc.get("revision", {})
    need(doc.get("prepared_study") is True and doc.get("template_type") == "channel"
         and cfg.get("prepared") and req.get("authorized") is True
         and not req.get("input_sha256") and not any(doc.get(k) for k in
             ("controls", "construction", "calibration_plan", "study", "environment_block"))
         and not cfg.get("resolution_axis") and not cfg.get("corrections")
         and policy.get("authorized") is True and policy.get("builder")=="channel"
         and req.get("stop_receipt","stop-drill/stop.json")=="stop-drill/stop.json",
         "unsupported rebuild contract")
    for k in ("axis","hypothesis","evidence","prediction","falsifier"):
        need(isinstance(policy.get(k),str) and policy[k].strip(),"missing reasoning: "+k)
    excluded=policy.get("excluded_values")
    need(isinstance(excluded,list) and all(type(x) in (float,int) for x in excluded),
         "missing cross-machine exclusions")
    spec = doc["inputs"][policy["axis"]]
    need(spec["assumed_range"]["initial"] not in excluded,"historical baseline")
    limits = spec.get("assumed_range", {})
    need(limits.get("basis") and limits.get("source") and not spec.get("reported"),
         "requires sourced unreported assumption")
    path=root/doc["template"]
    need(path.resolve(strict=True)==path and path.is_relative_to(root),"external template")
    normalized={"policy":"adaptive-22","parameter_learning":"paired-v1","max_revisions":"until_deadline",**cfg}
    return fingerprint([normalized, digest(path),req.get("authorized"),doc.get("diagnosis")])

def check_point(doc, initial, point):
    key=doc["improvement"]["after_prepared"]["axis"]
    r=doc["inputs"][key]["assumed_range"]
    need(set(point)==set(initial)=={key} and initial[key]==r["initial"]
         and type(point[key]) in (int,float) and point!=initial
         and point[key] not in doc["improvement"]["after_prepared"]["excluded_values"]
         and r["lower"]<=point[key]<=r["upper"],"unapproved change")

def propose(doc, bounds, history, best):
    pol=doc["improvement"]["after_prepared"]
    axis=pol["axis"]
    banned=[dict(point={axis:v}) for v in pol["excluded_values"]]
    point,method=search.propose(bounds,history+banned,best)
    if point is not None:
        import math
        for r in history+banned:
            if math.isclose(point[axis],r["point"][axis],rel_tol=1e-12):
                return None,"EXHAUSTED"
    return point,method

def review(root,doc,report,folder,history,best,point,method,token,until,replay):
    from . import adaptive_repair, research_agent
    note=adaptive_repair.inspect_result(root,doc,report,history[-1])
    need(note["text_pages"]>0 and not note["unresolved"] and not note["locked"],
         "source unavailable, ambiguous or reported: re-examine frozen inputs")
    evidence=dict(paper=note["paper_sha256"],matches=note["paper_matches"],
                  domains=note["domains"],fields=note["fields"],mode="LOCAL_RULES")
    if doc["improvement"].get("research_agent") is True:
        context=dict(history=history,best=best)
        try:
            suggestion,reason=research_agent.respond(root,doc,folder,report,note,context,point,
                                                     method,token,until,replay)
        except research_agent.ConsultationFailed as exc:
            # With no proposal, persist a hold. Never authorize a local substitute.
            if point is not None or replay or not isinstance(exc.__cause__, OSError):
                raise
            evidence.update(applied=False, error=type(exc.__cause__).__name__,
                            next_action="RETRY_REQUIRED_CONSULTATION")
            return None, "HOLD_AGENT_REVIEW", evidence
        agent=note["agent"]
        evidence.update(mode=agent["mode"],request=agent["request"],answer=agent["answer"],
                        applied=agent["applied"],hits=len(agent["followup"]["hits"]))
        if point is None and (agent["mode"]!="CODEX" or not agent["applied"]):
            evidence["applied"]=False
            return None,"EXHAUSTED",evidence
        if agent["applied"]:
            import math
            axis=doc["improvement"]["after_prepared"]["axis"]
            used=[r["point"][axis] for r in history]+doc["improvement"]["after_prepared"]["excluded_values"]
            if any(math.isclose(suggestion[axis],x,rel_tol=1e-12) for x in used):
                evidence.update(applied=False,excluded="duplicate or excluded")
            else:
                point,method=suggestion,reason
        elif "excluded" in agent:
            evidence["excluded"]=agent["excluded"]
    return point,method,evidence

def explain(doc, history, best, point, method):
    pol=doc["improvement"]["after_prepared"]
    name=pol["axis"]
    worst=max(best["residuals"],key=lambda k:abs(Decimal(best["residuals"][k])))
    delta={k:str(Decimal(v)-Decimal(best["residuals"][k])) for k,v in history[-1]["residuals"].items()}
    others=[r for r in history if r["asset"]!=best["asset"]]
    trend={}
    if others:
        other=min(others,key=lambda r:abs(r["point"][name]-best["point"][name]))
        for k,v in best["residuals"].items():
            slope=(Decimal(v)-Decimal(other["residuals"][k]))/(Decimal(str(best["point"][name]))-Decimal(str(other["point"][name])))
            estimate=Decimal(v)+slope*(Decimal(str(point[name]))-Decimal(str(best["point"][name])))
            trend[k]=dict(neighbor=other["asset"],observed_slope=str(slope),predicted_normalized=str(estimate))
    return dict(worst=worst,linear_estimate=trend,signed_normalized=best["residuals"],last_minus_best=delta,
                selected=best["asset"],previous=best["point"][name],proposed=point[name],
                method=method,reasoning=pol,scope="conditional",observations=len(history))

def compare(trial,analysis):
    return {k:dict(observed=v,forecast_error=str(Decimal(v)-Decimal(analysis["linear_estimate"][k]["predicted_normalized"]))
                   if k in analysis["linear_estimate"] else None)
            for k,v in trial["residuals"].items()}

def publish(folder,out):
    from .science_report import replace
    from .science_workflow import encode
    rows=[]
    for item in out["history"]:
        rows.append({k:item.get(k) for k in ("asset","point","analysis","observed","scores",
                    "reason","decision","selected_after","submission_ns")})
    record=dict(state=out["state"],deadline_ns=out.get("deadline_ns"),rounds=rows,
                validation="NOT_RUN",next_analysis=out.get("next_analysis"))
    replace(folder/"model-decisions.json",encode(record))

def check_row(row, base):
    need(type(row["readback"].get("additional_iterations")) is int
         and row["state"]=="CLOSED" and row["submissions"]==1
         and row["exit_code"]==row["active_at_close"]==0
         and row["readback"].get("additional_iterations")==0
         and row["readback"].get("iteration_evidence")=="MEASURED_ZERO"
         and type(row["readback"].get("iterations_before")) is int
         and row["readback"]["iterations_before"]==row["readback"].get("iterations_after")
         and row["first_submit_ns"]==base["first_submit_ns"]
         and row["deadline_ns"]==base["deadline_ns"]
         and row["finished_ns"]<=base["deadline_ns"]
         and row.get("stop_requested_ns") is None,"unverified native revision")

def clock(base):
    need(time.time_ns()<base["deadline_ns"] and time.perf_counter_ns()<base["watch_end_tick"],
         "expired parent")

def reservation(plan, stamp=None, *, create=False):
    file=Path(os.environ["LOCALAPPDATA"])/"Paper2Simu"/"online"/"reservations.sqlite3"
    with closing(sqlite3.connect(file.as_uri()+("?mode=rw" if create else "?mode=ro"),uri=True,timeout=0)) as db:
        db.execute("BEGIN IMMEDIATE" if create else "BEGIN")
        def owner(h):
            return db.execute("SELECT campaign FROM reserved WHERE k=?",("case:"+h,)).fetchone()
        parent=owner(plan["case_sha256"])
        need(parent,"missing online reservation")
        if stamp:
            if create:
                need(not owner(stamp),"prior reservation")
                db.execute("INSERT INTO reserved VALUES(?,?,?)",("case:"+stamp,parent[0],time.time_ns()))
                db.commit()
            else:
                need(owner(stamp)==parent,"unreserved generated case")

def recover(p, doc, plan, pool, rows, folder):
    from .science_inputs import reconstruct
    pin=read(folder/"submitted.json")
    base=rows[0]
    need(fingerprint(pin)==base["science_snapshot_sha256"] and
         pin["after_prepared"]==contract(p.parent,doc),"changed rebuild contract")
    inputs,_,_=reconstruct(p.parent,doc)
    variables={k:i["variable"] for k,i in inputs.items() if i.get("variable")}
    need(pin["adjustable"]==variables,"changed bounds")
    cfg=doc["improvement"]
    token=fingerprint([pin,variables,base["first_submit_ns"],base["deadline_ns"],
                       cfg.get("max_revisions","until_deadline"),None])
    if len(rows)>1:
        need(read(folder/"improvement.json")["variables"]==variables,"changed proposal bounds")
    seen=set()
    seeds=set(pool)
    for row in rows:
        check_row(row,base)
        h=row["input_sha256"]
        if row is not base:
            reservation(plan,h)
        if row is not base and h not in seeds:
            need(seeds<=seen,"premature generated child")
            link=read(folder/("candidate-"+h+".json"))
            point=link["point"]
            check_point(doc,{k:i["value"] for k,i in variables.items()},point)
            need(link["contract"]==token and link["generated_channel"] is True
                 and not any(point==v["point"] for v in pool.values()),"wrong generation link")
            model=builder.candidate(p.parent,doc,dict(inputs=inputs,binding=pin),plan,point)
            item=builder.recorded(folder,token,point,base,model)
            need(item["sha256"]==h and read(Path(item["case"]).parent/"input.json")==model,
                 "changed generated case")
            build_job=read(Path(item["case"]).parent/"job.json")
            need(build_job["watch_end_tick"]==base["watch_end_tick"],"build clock mismatch")
            pool[h]=item
        seen.add(h)
    return dict(inputs=inputs,binding=pin),token

"""Diagnosis-driven input corrections. Only case_revision may release a solve."""
from pathlib import Path
import time
import os

from . import failed_diagnosis, local_cases as local, revision_assets, round_events
from . import science_workflow as wf
from .science_review import number

require = failed_diagnosis.require


def numerical_retry(row,trial,note,cap):
    """A positively observed cap can justify more steps, never an inferred convergence."""
    events = trial["events"]
    return (events["termination"]=="LIMIT_UNCONFIRMED"
            and events["actual_iterations"]==cap==row["returned"]["iteration_limit"]
            and events["reopen_iterations"]=="MEASURED_ZERO"
            and events["save"]==events["reopen"]=="VERIFIED"
            and row["state"]=="CLOSED" and row["exit_code"]==0
            and not trial.get("diagnosis") and not note["unresolved"]
            and all(trial["point"][k]==v for k,v in note["locked"].items()))


def excluded_retry(row, trial, previous, note, cap):
    """An unmeasured reopen cannot supply any fitted output. Use a verified prior cap only."""
    events=trial["events"]
    return (events["termination"]=="LIMIT_UNCONFIRMED"
            and events["actual_iterations"]==cap==row["returned"]["iteration_limit"]
            and events["save"]==events["reopen"]=="VERIFIED"
            and events["reopen_iterations"]=="UNKNOWN"
            and row["state"]=="CLOSED" and row["exit_code"]==0
            and "residuals" not in trial and not note["unresolved"]
            and previous["point"]==trial["point"] and previous["iteration_cap"]*2==cap
            and len(trial.get("diagnosis",[]))==1 and trial["diagnosis"][0]["domain"]=="metric"
            and trial["diagnosis"][0].get("read_only") is True)


def terminal_checkpoint(directory, row):
    """Called by the original writer after the Job drains, before FAILED is committed."""
    if row["solver"] == "fluent":
        names = ("result.cas.h5", "result.dat.h5")
    else:
        native = Path(row["ready"]["folder"])
        require(native.parent == directory and native.resolve(strict=True) == native,
                "unexpected Java worker folder")
        directory = native
        names = ("solved-before-results.mph",)
    hashes = {}
    for name in names:
        path = directory / name
        require(path.resolve(strict=True) == path and path.is_file() and path.stat().st_size > 0,
                "invalid terminal checkpoint")
        hashes[name] = local.fr._hash(path)
    if row["solver"] == "fluent":
        require(wf.read(directory/"saved.json") == hashes, "failed save pair inconsistent")
    return hashes


def failed_binding(root, base):
    """Keep the failed parent immutable. No inference from a file alone."""
    if base["solver"] == "fluent":
        _, pair = failed_diagnosis.check_parent(root,base,returning_owner=True)
        require(base.get("failed_checkpoint") == pair, "missing or changed terminal checkpoint")
        return wf.digest([base,pair])
    from .windows_job import process_identity
    folder = Path(base["folder"])
    native = Path(base["ready"]["folder"])
    require(base["solver"] == "comsol" and base["state"] == "FAILED"
            and base["submissions"] == 1 and base["active_at_close"] == 0
            and type(base["exit_code"]) is int and base["finished_ns"] >= base["returned"]["at_ns"]
            >= base["first_submit_ns"] > 0 and folder.resolve(strict=True) == folder
            and folder.parent == root/".paper2simu-local" and folder.name.startswith("run-")
            and native.resolve(strict=True) == native and native.parent == folder,
            "unknown failed Java Job")
    for pid, birth in (("job_root_pid","job_created"),("supervisor_pid","supervisor_birth")):
        require(number(base[birth]) > 0 and (process_identity(base[pid]) != base[birth]
                or (pid=="supervisor_pid" and base[pid]==os.getpid())), "parent still active")
    for name in ("ready","returned"):
        require(wf.read(folder/(name+".json")) == base[name], "changed Java receipt")
    require(wf.read(folder/"release.json") == dict(operation_id=base["operation_id"],
            deadline_ns=base["deadline_ns"]) and
            local.fr._hash(folder/"NativeRecipe.java") == base["input_sha256"], "changed Java parent")
    solved = native/"solved-before-results.mph"
    require(solved.resolve(strict=True) == solved and solved.stat().st_size > 0,
            "no pre-extraction MPH checkpoint")
    require(base.get("failed_checkpoint") == terminal_checkpoint(folder, base),
            "missing or changed terminal checkpoint")
    return wf.digest(base)


def candidates(root, doc, plan, base, generated=None):
    key = "case" if base["solver"] == "fluent" else "recipe"
    result = {}
    items = [generated] if generated else doc["improvement"].get("corrections", [])
    for i, item in enumerate(items):
        path = root / item[key]
        stamp = item["sha256"]
        extra = set()
        if generated and doc.get("study") and "construction" in doc and key=="case":
            cap = item["iterations"]
            require(type(cap) is int and cap>=plan["iterations"], "invalid study iteration cap")
            extra.add("iterations")
        require(path.resolve(strict=True) == path and path.is_relative_to(root)
                and path.is_file() and path.name.endswith(".cas.h5" if key=="case" else ".java")
                and path.stat().st_size and local.fr._hash(path) == stamp
                and stamp not in result and stamp != base["input_sha256"]
                and stamp not in plan.get("historical_case_hashes", [])
                and item["origin"] == "NEW_FROM_PAPER" and item["parent_sha256"] == base["input_sha256"]
                and item["domain"] in ("metric","numerics","geometry","flow","thermal","material")
                and isinstance(item["source"],str) and item["source"].strip()
                and set(item) == {key,"sha256","origin","parent_sha256","domain","source"} | extra,
                "invalid, duplicate or changed corrective asset")
        child = dict(plan, **{key:item[key]}, case_sha256=stamp)
        if extra:
            child["iterations"] = cap
        if key == "case" and not child.get("version"):
            child["version"] = wf.read(Path(base["folder"])/"plan.json")["version"]
        result[stamp] = (i, item, child)
    return result


def verify_release(root, base, task, child, stamp, guard, history):
    """Reconcile inside the same writer transaction as the ordinary revision."""
    source, expected, binding, prior, *auto = guard
    doc = wf.read(source)
    require(source.parent == root and wf.digest(doc) == expected
            and doc["revision"]["authorized"] is True
            and not doc["revision"].get("input_sha256")
            and base["science_snapshot_sha256"] and base.get("stop_requested_ns") is None
            and [r["input_sha256"] for r in history] == prior
            and all(r.get("active_at_close")==0 and r["submissions"]==1 and
                    r["state"] in ("CLOSED","FAILED") for r in history),
            "changed recovery scope or stale attempt sequence")
    (plan,) = local.selected(root/doc["plan"])
    generated = None
    if auto:
        from .adaptive_repair import materialize
        folder, report, point, contract, note = auto
        generated = materialize(root,folder,doc,report,plan,base,point,contract,note,False)
        require(wf.read(folder/("decision-"+wf.digest(note)+".json"))==note,
                "changed repair evidence")
    require(local.fr.content_digest(plan) == base["plan_sha256"] and
            candidates(root,doc,plan,base,generated)[stamp][2] == child, "changed recovery input")
    if base["state"] == "FAILED":
        require(failed_binding(root,base)==binding, "failed checkpoint changed")
    else:
        require(base["state"]=="CLOSED" and base["exit_code"]==0 and
                not round_events.checkpoint_changed(base), "closed checkpoint changed")
    child_doc = wf.read(task)
    request = child_doc["revision"]
    require(child_doc == dict(doc, plan=child_doc["plan"], revision=request)
            and wf.read(root/child_doc["plan"]) == child
            and request.get("authorized") is True, "changed corrective task")
    require(request["stop_receipt"] == doc["revision"]["stop_receipt"]
            and request["parent_sha256"] == base["input_sha256"], "changed recovery request")


def run(path, report, folder, doc, out, finish, execute):
    from . import improve_case as loop, case_revision
    root = path.parent
    plan_path = (root/doc["plan"]).resolve(strict=True)
    (plan,) = local.selected(plan_path)
    base, rows = loop.history(root,plan)
    first, end = base["first_submit_ns"],base["deadline_ns"]
    cfg = doc["improvement"]
    req = doc.get("revision",{})
    limit = cfg.get("max_revisions")
    reserve = number(cfg.get("reserve_s",0))
    parent = base["input_sha256"]
    out.update(first_submit_ns=first, deadline_ns=end, actions=report["queue"])
    if (plan_path.parent != root or base["submissions"] != 1 or base["active_at_close"] != 0
            or not 0 < first <= time.time_ns() or end-first != local.FOUR_HOURS_NS
            or base.get("stop_requested_ns") is not None or doc.get("environment_block")
            or doc.get("calibration_plan") or reserve < 0 or wf.undefined_metrics(doc["metrics"])
            or (limit != "until_deadline" and (type(limit) is not int or limit<0))
            or base.get("science_snapshot_sha256") != wf.digest(report["binding"])
            or wf.read(folder/"submitted.json") != report["binding"]
            or base["plan_sha256"] != local.fr.content_digest(plan)
            or parent != report["binding"]["asset_sha256"]):
        return finish("BASELINE_MISMATCH")
    if execute and (req.get("authorized") is not True or not str(req.get("reason") or "").strip()
                    or req.get("parent_sha256",parent)!=parent or req.get("input_sha256")):
        return finish("NO_REVISION_AUTHORITY")
    binding = failed_binding(root,base) if base["state"]=="FAILED" else None
    auto = not cfg.get("corrections")
    study = bool(auto and doc.get("study") and "construction" in doc and plan["solver"]=="fluent")
    cap = plan.get("iterations")
    pool = candidates(root,doc,plan,base)
    point = {k:v["value"] for k,v in report["binding"].get("adjustable",{}).items()} if auto else {}
    controls = auto and doc.get("controls") and plan["solver"]=="comsol"
    if controls:
        from . import implementation_controls as impl
        point.update(impl.initial(doc))
    contract = wf.digest([report["binding"],first,end,binding,cfg,req])
    lock = folder/"correction-contract.json"
    if lock.exists() and wf.read(lock)["contract"] != contract:
        return finish("REVISION_MISMATCH")
    from .continuation import authorized
    previous_cap=limit
    resumed=authorized(folder,doc,base,rows,contract,limit)
    if resumed:
        limit="until_deadline"
        out["continuation"]=wf.digest(wf.read(folder/"continue-original.json"))
    science = dict(doc,diagnostic_readbacks={**doc.get("diagnostic_readbacks",{}),
                   **report["binding"].get("diagnostic_readbacks",{})})
    durations = []
    estimate = base["finished_ns"]-first
    reread = False
    seen = []
    row = base
    while True:
        stamp = row["input_sha256"]
        if row is not base:
            if (stamp not in pool or stamp in seen or row["revision_of"]!=parent
                    or row.get("correction_contract") != contract
                    or local.identity(row)!=local.identity(plan) or row["first_submit_ns"]!=first
                    or row["deadline_ns"]!=end or row["metrics"]!=doc["metrics"]
                    or row["plan_sha256"] != local.fr.content_digest(pool[stamp][2])):
                return finish("REVISION_MISMATCH")
            seen.append(stamp)
        if (row["state"] not in ("FAILED","CLOSED") or row.get("active_at_close")!=0
                or row["submissions"]!=1 or row.get("stop_requested_ns") is not None
                or row.get("finished_ns",end+1)>end or type(row.get("exit_code")) is not int):
            return finish("REVISION_ACTIVE_OR_UNCERTAIN")
        if round_events.checkpoint_changed(row):
            out["best"] = None
            return finish("CHECKPOINT_CHANGED")
        trial, error = loop.assess(science,row,point)
        from .trial_policy import enabled
        if enabled(doc) and not error and trial["events"].get("reopen") != "VERIFIED":
            trial.pop("residuals",None)
            trial.pop("objective",None)
            error="REOPEN_NOT_VERIFIED"
        trial["method"] = "baseline" if row is base else pool[stamp][1]["domain"]
        trial["decision"] = "INVALID" if error else "REVERT"
        out["history"].append(trial)
        if error:
            trial["reason"] = error
        if auto:
            from . import adaptive_repair
            note = adaptive_repair.inspect_result(root,doc,report,trial)
            if study:
                trial["iteration_cap"] = cap
            if reread:
                from .research_agent import reread as revisit
                if not revisit(root,doc,report,note):
                    return finish("REVISION_MISMATCH", reason="source verification lost")
            if note["unresolved"] or any(point[k]!=v for k,v in note["locked"].items()):
                trial.pop("residuals",None)
                trial.pop("objective",None)
                if not error:
                    trial["decision"] = "SUPERSEDED"
                    trial["reason"] = "SOURCE_REVIEW" if note["unresolved"] else "SOURCE_MISMATCH"
        if "residuals" in trial and loop.search.retain(out["best"],trial):
            trial["decision"] = "KEEP"
            out["best"] = trial
        trial["selected_after"] = out["best"]["asset"] if out["best"] else None
        if auto and cfg.get("trial_policy")=="ai-basin-v1" and out.get("decisions"):
            source = out["decisions"][-1]
            prior = wf.read(Path(source))
            trial["feedback"] = dict(record=source,selected=prior["point"],asset=stamp,
                prediction=prior["trial_plan"].get("prediction"),falsifier=prior["trial_plan"].get("falsifier"),
                observed=trial.get("residuals"),decision=trial["decision"],
                termination=trial["events"]["termination"],reopen=trial["events"]["reopen"])
        estimate = max(estimate,row["finished_ns"]-row.get("started_ns",first))
        durations.append(max(1,row["finished_ns"]-row.get("started_ns",row.get("revision_submit_ns",first))))
        replay = len(seen)<len(rows)
        if replay and not auto:
            row = rows[len(seen)]
            continue
        if out["best"] and all(v["status"]=="PASS" for v in out["best"]["scores"].values()):
            return finish("CONDITIONAL_PASS")
        left = end-time.time_ns()
        out["remaining_s"] = max(left,0)/1e9
        if not replay and left<=0:
            return finish("EXPIRED")
        if limit!="until_deadline" and len(seen)>=limit:
            return finish("BUDGET_EXHAUSTED")
        budget = estimate+int(reserve*10**9)
        if not replay and left<=budget:
            return finish("INSUFFICIENT_TIME")
        if auto and cfg.get("trial_policy") in ("basin-v1","ai-basin-v1"):
            from .basin_search import capacity
            # Bind the planning clock to the original prefix for deterministic replay.
            token = wf.digest([contract, stamp, seen])
            snapshot = folder/("planning-"+token+".json")
            if replay:
                if not snapshot.is_file():
                    return finish("REVISION_MISMATCH",reason="missing original planning clock")
                observed = wf.read(snapshot)["remaining_ns"]
            else:
                observed = left
                if execute and snapshot.exists():
                    observed = wf.read(snapshot)["remaining_ns"]
            if type(observed) is not int or not 0 < observed <= end-first:
                return finish("REVISION_MISMATCH",reason="invalid planning clock")
            plan_budget = capacity(durations,observed,int(reserve*10**9),
                                   None if limit=="until_deadline" else limit-len(seen))
            # A resumed prefix may have less time now. Real-time guards remain authoritative.
            if not replay and (not plan_budget["slots"] or left<=plan_budget["forecast_ns"]+int(reserve*10**9)):
                return finish("INSUFFICIENT_TIME",planning=plan_budget)
            if execute and not replay:
                revision_assets.immutable(snapshot,wf.encode(dict(remaining_ns=observed)).encode())
            budget = max(budget,plan_budget["forecast_ns"]+int(reserve*10**9))
            note["planning_budget"] = plan_budget
        issues = [v["domain"] for v in trial.get("diagnosis",[])]
        if trial["events"]["termination"]=="LIMIT_UNCONFIRMED":
            issues.insert(0,"numerics")
        if error=="EXTRACTION_REVIEW" or (trial["events"].get("checkpoint_diagnostic") or {}).get("invalid"):
            issues.insert(0,"metric")
        guard = (path,wf.digest(doc),binding,list(seen))
        if auto:
            policy = (folder,end-budget,replay) if (
                (resumed and len(seen)>=previous_cap) or cfg.get("policy")=="adaptive-22") else None
            # A recorded iteration-only retry stays immutable on replay.
            redirect = None
            if (study and policy and cfg.get("parameter_learning")=="study-v3"
                    and not (replay and (rows[len(seen)].get("returned") or {}).get("iteration_limit")==2*cap)):
                from .stagnation import redirect as stalled
                if numerical_retry(row,trial,note,cap):
                    redirect=stalled(row,out["history"],plan["iterations"])
                elif len(seen)>=2 and excluded_retry(row,trial,out["history"][-2],note,cap):
                    previous=out["history"][-2]
                    prior=rows[len(seen)-2]
                    if numerical_retry(prior,previous,note,previous["iteration_cap"]):
                        redirect=stalled(prior,out["history"][:-1],plan["iterations"])
                        if redirect:
                            redirect["discarded_unknown_reopen"]=stamp
                if redirect:
                    note["numerical_redirect"]=redirect
            selected_control=False
            if controls:
                impl.enrich(root,doc,note)
                point,method=impl.choose(doc,out,note)
                selected_control=point is not None or method!="NO_FURTHER_SUPPORTED_CONTROL" or not note["fields"]
            if selected_control:
                pass
            elif policy:
                note,point,method=adaptive_repair.propose(doc,report,out,note,policy=policy)
            else:
                note,point,method = adaptive_repair.propose(doc,report,out,note)
            if study:
                if redirect:
                    if not note.get("design") or not point or point==trial["point"]:
                        return finish("DIAGNOSE",reason="no distinct valid alternative to stalled point")
                    cap=plan["iterations"]
                elif numerical_retry(row,trial,note,cap):
                    # Fixed physical inputs; an invalid iterate is never a calibration target.
                    point,method = dict(trial["point"]),"NUMERICAL_REBUILD"
                    cap *= 2
                    budget += int((trial["events"]["timing"]["solve_s"] or 0)*1e9)
                    if not replay and left<=budget:
                        return finish("INSUFFICIENT_TIME", required_s=budget/1e9)
                elif error:
                    point,method = None,"DIAGNOSE"
                note["iteration_cap"] = cap
            from . import research_agent
            agent_route = ("construction" in doc or doc.get("template_type") in research_agent.TYPES
                           or cfg.get("research_agent") is True
                           or (report["binding"].get("approval_key") and doc.get("template_type")=="channel"
                               and cfg.get("research_agent",True) is True))
            routing = note.get("response_policy", {})
            if error=="REOPEN_NOT_VERIFIED":
                return finish("DIAGNOSE",reason=error)
            if routing.get("route")=="review_definition" and method=="DIAGNOSE":
                out["diagnostic"]=routing
                agent_route=False
            from . import ai_basin, uncertainty_plan
            hybrid = cfg.get("trial_policy")==ai_basin.VERSION
            if hybrid:
                triggers=ai_basin.events(out["history"],note,point,method)
                if uncertainty_plan.enabled() or cfg.get("research_agent") is True:
                    triggers.append("required_review")
                note["ai_events"]=triggers
                agent_route=bool(triggers)
                if agent_route and cfg.get("research_agent",True) is not True:
                    return finish("HOLD_AGENT_REVIEW",reason="AI policy requires an enabled reviewer")
            if agent_route and (not selected_control or hybrid) and (execute or replay):
                if not replay and (not req.get("stop_receipt") or not (root/req["stop_receipt"]).is_file()):
                    return finish("STOP_RECEIPT_UNAVAILABLE")
                if wf.read(path)!=doc:
                    return finish("INPUT_CHANGED")
                point,method = research_agent.respond(root,doc,folder,report,note,out,point,method,
                                                       contract,end-budget,replay)
                if "construction" in doc and method!="NUMERICAL_REBUILD":
                    from .program_author import resolved_point
                    point,method=resolved_point(doc,folder,report,note,out,point,method)
                if method=="REEXTRACT_REQUIRED":
                    from .science_review import checked_scores
                    scores,findings=checked_scores(science,row,trial["events"])
                    note["read_only_recheck"]=dict(asset=stamp,scores=scores,findings=findings,
                        same_scores=scores==trial["scores"],scope="SAVED_READBACK_ONLY",
                        unresolved="Confirm sections, weights and window against source before another trial")
                reread = reread or note["agent"].get("reread",False)
                if not replay and time.time_ns()+budget>=end:
                    return finish("INSUFFICIENT_TIME")
            elif hybrid and not agent_route and "construction" in doc and point and (execute or replay):
                from .program_author import resolved_point
                note["agent"]=dict(mode="PROGRAM_ONLY",applied=False)
                point,method=resolved_point(doc,folder,report,note,out,point,method)
            if controls and point and not selected_control:
                point={**{k:trial["point"][k] for k in impl.initial(doc)},**point}
            if "design" in note and point and out.get("best"):
                note["changed_fields"] = sorted(k for k in point if point[k]!=out["best"]["point"][k])
                if note["changed_fields"]:
                    note["field"] = note["changed_fields"][0]
            if enabled(doc):
                # Replay uses the original finish timestamp, never a fresh clock.
                note["trial_plan"] = dict(
                    method=method, prior_asset=stamp, deadline_ns=end,
                    remaining_at_checkpoint_ns=end-row["finished_ns"], estimated_ns=budget,
                    prediction=routing.get("prediction", "Resolve observed discrepancy: "+method),
                    falsifier=routing.get("falsifier", "Unresolved discrepancy or invalid reopened result"),
                    next_check=routing.get("next_check"))
            if hybrid:
                decision=note.get("agent",{})
                if decision.get("research_plan"):
                    note["trial_plan"].update(decision["research_plan"])
                note["selection"]=dict(method=method,point=point,review=decision.get("controller_decision"),
                                       status="PLANNED" if point else "NO_SUBMISSION")
            note.update(contract=contract,point=point,method=method)
            record = folder/("decision-"+wf.digest(note)+".json")
            if replay and not record.is_file():
                return finish("REVISION_MISMATCH",reason="missing or changed evidence record")
            revision_assets.immutable(record,wf.encode(note).encode())
            out.setdefault("decisions",[]).append(str(record))
            if point is None or (not point and method!="NUMERICAL_REBUILD"):
                if selected_control:
                    return finish("REVISION_MISMATCH" if replay else method,reason=method,evidence=str(record))
                if agent_route and execute:
                    out["unresolved"] = {"evidence":str(record),"reason":method,
                                         "fields":note["unresolved"]}
                    return finish("REVISION_MISMATCH" if replay else method)
                out["agent_request"] = {"source":str(record),"reason":method,
                    "next":"A01 核实目标图表及单位，A02 检索适用依据，A03 排查诊断，A04 按原截止重建"}
                return finish("REVISION_MISMATCH" if replay else method)
            out["proposal"] = dict(point=point,method=method,evidence=str(record))
            if not replay:
                if not execute:
                    return finish("CORRECTION_PROPOSED")
                if not req.get("stop_receipt") or not (root/req["stop_receipt"]).is_file():
                    return finish("STOP_RECEIPT_UNAVAILABLE")
                if wf.read(path)!=doc or time.time_ns()+budget>=end:
                    return finish("INPUT_CHANGED" if wf.read(path)!=doc else "INSUFFICIENT_TIME")
                revision_assets.immutable(lock,wf.encode({"contract":contract}).encode())
            try:
                item = adaptive_repair.materialize(root,folder,doc,report,plan,base,point,
                                                   contract,note,not replay)
            except (KeyError, ValueError, OSError, TypeError, RuntimeError) as exc:
                out["agent_request"] = {"source":str(record),"next":"A04 复核模型绑定和原生重建回执"}
                return finish("REVISION_MISMATCH" if replay else "BUILD_REQUIRED",reason=str(exc))
            addition = candidates(root,doc,plan,base,item)
            require(item["sha256"] not in pool,"duplicate generated input")
            pool.update(addition)
            if replay:
                row = rows[len(seen)]
                if row["input_sha256"]!=item["sha256"]:
                    return finish("REVISION_MISMATCH")
                continue
            guard += (folder,report,point,contract,note)
        options = [(item["domain"] not in issues, i, h) for h,(i,item,_) in pool.items() if h not in seen]
        if not options:
            return finish("EXHAUSTED")
        _,_,target = min(options)
        _,item,child = pool[target]
        out["proposal"] = item
        if not execute:
            return finish("CORRECTION_PROPOSED")
        if not req.get("stop_receipt") or not (root/req["stop_receipt"]).is_file():
            return finish("STOP_RECEIPT_UNAVAILABLE")
        if wf.read(path)!=doc:
            return finish("INPUT_CHANGED")
        revision_assets.immutable(lock,wf.encode({"contract":contract}).encode())
        prefix = ".p2s-correct-"+wf.digest([contract,target])
        sibling,task = root/(prefix+".json"),root/(prefix+"-task.json")
        revision_assets.immutable(sibling,wf.encode(child).encode())
        request = dict(req,parent_sha256=parent,input_sha256=target,
                       reason=req["reason"]+" / "+item["domain"]+" / "+item["source"])
        revision_assets.immutable(task,wf.encode(dict(doc,plan=sibling.name,revision=request)).encode())
        finish("REQUESTED")
        if time.time_ns()+budget>=end:
            return finish("INSUFFICIENT_TIME")
        receipt = case_revision.run(sibling,True,task,
            correction=guard,contract=contract)
        out["new_submissions"] += receipt["new_submissions"]
        if receipt["state"] not in ("CLOSED","FAILED","REPLAY"):
            return finish(receipt["state"])
        _,rows = loop.history(root,plan)
        if len(rows)<=len(seen) or rows[len(seen)]["input_sha256"]!=target:
            return finish("RECONCILE_LEDGER")
        row = rows[len(seen)]

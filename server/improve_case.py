"""Iterate reviewed assumptions only. All native work stays in case_revision."""

import argparse
import hashlib
import json
import sqlite3
import time
from contextlib import closing
from decimal import Decimal
from pathlib import Path

from . import managed_job, trial_policy
from . import assumption_search as search
from . import case_revision, local_cases, revision_assets, round_events
from . import science_workflow as wf
from .science_report import replace
from .science_review import checked_scores, number


def history(root, plan):
    dbpath = root / ".paper2simu-local/cases.sqlite3"
    with closing(sqlite3.connect(dbpath.as_uri() + "?mode=ro", uri=True)) as db:
        db.execute("BEGIN")
        base = local_cases.snapshot(db, plan)
        rows = []
        if db.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name='case_revisions'"
        ).fetchone():
            rows = [
                json.loads(v)
                for (v,) in db.execute(
                    "SELECT data FROM case_revisions WHERE paper=? AND case_id=? ORDER BY rowid",
                    local_cases.identity(plan)[:2],
                )
            ]
    return base, rows


def assess(doc, row, point):
    events = round_events.describe(row)
    scores, findings = checked_scores(doc, row, events)
    trial = {
        "point": point,
        "asset": row["input_sha256"],
        "folder": row.get("folder"),
        "scores": scores,
        "events": events,
        "state": row["state"],
        "submission_ns": row.get("revision_submit_ns", row["first_submit_ns"]),
    }
    if findings:
        trial["diagnosis"] = findings
    if (
        row["state"] != "CLOSED"
        or row.get("active_at_close") != 0
        or row.get("finished_ns", row["deadline_ns"] + 1) > row["deadline_ns"]
        or events["termination"] not in ("CONVERGED", "SOLVER_RETURNED")
        or (row["solver"] == "fluent" and events["iteration_started"] is not True)
    ):
        if row.get("failure") or row.get("error"):
            trial["failure"] = row.get("failure") or {
                "message": row.get("error"), "exit_code": row.get("exit_code"),
                "active_at_close": row.get("active_at_close"),
            }
        return trial, "NATIVE_REVIEW"
    if findings:
        return trial, "CORRECT_MODEL"
    if not scores or any(s["status"] not in ("PASS", "FAIL") for s in scores.values()):
        return trial, "EXTRACTION_REVIEW"
    trial["residuals"] = search.loss(scores)
    trial["objective"] = str(max(abs(Decimal(x)) for x in trial["residuals"].values()))
    return trial, None


def channel_limit(fit, variables, doc, plan):
    """Keep a legacy single-condition budget and its reserved holdout slots."""
    from .channel_fit import validate

    validate(fit)
    if (
        fit.get("issue")
        or len(fit["train"]) != 1
        or fit["solver"] != plan["solver"]
        or fit["version"] != plan.get("version")
        or fit["variables"].keys() != variables.keys()
        or fit.get("method", "auto") != "auto"
        or fit.get("min_improvement", 0)
    ):
        return None
    case = fit["train"][0]
    if (
        case["id"].casefold() != local_cases.identity(plan)[1]
        or case["re"] != fit["base"]["re"]
        or case["targets"].keys() != doc["metrics"].keys()
    ):
        return None
    for key, target in case["targets"].items():
        metric = doc["metrics"][key]
        if (
            target["value"] != metric["reference"]
            or target.get("abs_tol") != metric.get("abs_tol")
            or bool(target.get("near_zero")) != bool(metric.get("near_zero"))
        ):
            return None
    for key, spec in fit["variables"].items():
        value = fit["base"]
        for part in key.split("."):
            value = value[part]
        if (
            value != variables[key]["value"]
            or spec["unit"] != variables[key]["unit"]
            or spec["bounds"] != variables[key]["bounds"]
        ):
            return None
    return fit["budget"] - 1 - len(fit["holdout"])


def original_locks(folder, report, variables):
    frozen = report["binding"].get("adjustable", {})
    return [key for key, variable in variables.items() if frozen.get(key) != variable]


def run(path, execute=False, *, supplement=None):
    path = Path(path).resolve(strict=True)
    root = path.parent
    if execute:
        from .fyp_managed import protect
        protect(path.parent)
    source_doc = wf.read(path)
    doc = dict(source_doc)
    cfg = doc.get("improvement", {})
    if supplement is not None:
        from .supplement import Evidence
        if type(supplement) is not Evidence:raise ValueError("live observation required")
        report,folder=wf.run(path,False,supplement=supplement)
    else:
        report, folder = wf.run(path, False)
    out = {
        **({"verification":report["verification"]} if report.get("verification") else {}),
        "state": report["verdict"],
        "history": [],
        "best": None,
        "new_submissions": 0,
        "baseline_report": str(folder / "report.md"),
        "inputs": report.get("inputs",{}),
        "case_id": report.get("case"),
        "independent_validation": "NOT_RUN",
    }

    def finish(state, **fields):
        out.update(fields, state=state)
        if "after_prepared" in cfg and out["history"]:
            from .adaptive_channel import publish
            publish(folder,out)
        if out.get("history"):
            from .round_review import annotate
            from copy import deepcopy
            reviewed=deepcopy(out["history"])
            try:
                annotate(root,doc,reviewed)
                out["round_reviews"]=[item["review"] for item in reviewed]
            except (OSError,ValueError,TypeError,KeyError,AttributeError,ArithmeticError) as exc:
                out.pop("round_reviews",None)
                out["review_error"]=str(exc)
        from .next_review import attach
        attach(folder,source_doc,report,out,execute)
        data = wf.encode(out)
        journal = folder / "improvements"
        journal.mkdir(exist_ok=True)
        revision_assets.immutable(journal / (wf.digest(out) + ".json"), data.encode())
        replace(folder / "improvement.json", data)
        # Optional render after the authoritative checkpoint, never changes solver state.
        if out.get('history'):
            try:
                from scripts.round_pdf import render
                target = journal / (wf.digest(out) + '.pdf')
                if not target.exists():
                    render(folder / 'improvement.json', target)
            except Exception as exc:
                import warnings
                warnings.warn('Round PDF unavailable: '+str(exc))

        if source_doc.get("study"):
            replace(folder / "progress.json",wf.encode({k:out.get(k) for k in
                    ("state","best","deadline_ns","new_submissions","proposal","reason")}))
        return out

    if report.get("numerical_first"):
        return finish("DIAGNOSE",reason="Incomplete transient solution; preserve fields and diagnose numerics",
                      actions=report["numerical_first"],time_history=report.get("time_history",[]),
                      last_partial=report.get("last_partial"))
    auto = (report.get("binding",{}).get("repair_source") and cfg
            and not cfg.get("prepared") and not doc.get("calibration_plan"))
    if (cfg.get("corrections") or auto) and report["verdict"] in ("FAILED","REVIEW"):
        from . import corrective
        try:
            return corrective.run(path,report,folder,source_doc,out,finish,execute)
        except (ValueError, KeyError, TypeError, OSError, RuntimeError, ImportError, sqlite3.Error) as exc:
            return finish("CORRECTION_REVIEW", reason=str(exc))
    if report["verdict"] != "REVIEW":
        return finish(report["verdict"])
    if report["queue"] and report["queue"][0].get("read_only"):
        return finish("DIAGNOSE", actions=report["queue"])
    numerical_study=(cfg.get("resolution_axis")=="mesh_cells" and doc.get("prepared_study") is True
                     and report.get("verification") and report["queue"] and report["queue"][0]["domain"]=="numerics")
    if not numerical_study and (not report["queue"] or report["queue"][0]["domain"] != "calibration"):
        return finish("DIAGNOSE", actions=report["queue"])
    variables = {
        k: i["variable"] for k, i in report["inputs"].items() if i.get("variable")
    }
    if not variables:
        return finish("NO_BOUNDED_ASSUMPTIONS")
    locked = original_locks(folder, report, variables)
    if locked:
        return finish("PROTECTED_INPUT", locked=locked)
    doc["diagnostic_readbacks"] = {**doc.get("diagnostic_readbacks", {}),
                                   **report["binding"].get("diagnostic_readbacks", {})}
    initial = {k: v["value"] for k, v in variables.items()}
    bounds = {k: v["bounds"] for k, v in variables.items()}
    out["variables"] = variables
    (plan,) = local_cases.selected(root / doc["plan"])
    original = (
        root / plan["recipe" if plan["solver"] == "comsol" else "case"]
    ).read_bytes()
    parent = hashlib.sha256(original).hexdigest()
    if parent != report["binding"]["asset_sha256"]:
        return finish("INPUT_CHANGED")
    pool = (
        revision_assets.cases(root, cfg, bounds, parent)
        if plan["solver"] == "fluent"
        else {}
    )
    auto_channel = plan["solver"] == "fluent" and doc.get("template_type") == "channel"
    from . import adaptive_channel as ac
    dynamic=ac.enabled(doc)
    if dynamic:
        from .attended_revision import candidates
        if not auto_channel or candidates(path,doc,plan)!=pool:
            return finish("REVISION_MISMATCH")
        if execute:
            ac.reservation(plan)
    if auto_channel:
        from . import channel_revision
    limit = cfg.get("max_revisions")
    if limit != "until_deadline" and (type(limit) is not int or limit < 0):
        return finish("REVISION_SCOPE_UNSPECIFIED")
    fit = None
    if doc.get("calibration_plan"):
        fit = wf.read(root / doc["calibration_plan"])
        cap = channel_limit(fit, variables, doc, plan)
        if cap is None:
            return finish("CHANNEL_PLAN_REVIEW", actions=report["next"])
        limit = cap if limit == "until_deadline" else min(cap, limit)
    reserve = number(cfg.get("reserve_s", 0))
    if reserve < 0:
        raise ValueError("negative reserve")
    base, rows = history(root, plan)
    if supplement is not None:
        if rows:raise ValueError("already revised")
        base=supplement.effective(base)
    first, end = base["first_submit_ns"], base["deadline_ns"]
    if (
        end - first != local_cases.FOUR_HOURS_NS
        or not 0 < first <= time.time_ns()
        or base.get("science_snapshot_sha256") != wf.digest(report["binding"])
        or base["input_sha256"] != parent
        or base["plan_sha256"] != local_cases.fr.content_digest(plan)
    ):
        return finish("BASELINE_MISMATCH")
    out.update(first_submit_ns=first, deadline_ns=end)
    contract = wf.digest([report["binding"], variables, first, end, limit, fit])
    binding = folder / "improvement-contract.json"
    if binding.exists() and wf.read(binding)["contract"] != contract:
        return finish("REVISION_MISMATCH")
    estimate = 0
    row = base
    while True:
        if row is base:
            point, method = initial, "baseline"
        else:
            if row["state"] not in ("CLOSED", "TIMEOUT", "FAILED") or row.get(
                "active_at_close"
            ) != 0:
                return finish("REVISION_ACTIVE_OR_UNCERTAIN")
            stamp = row["input_sha256"]
            link = folder / ("candidate-" + stamp + ".json")
            if not link.exists():
                return finish("UNMAPPED_REVISION", unmapped=stamp)
            info = wf.read(link)
            if (
                info["contract"] != contract
                or info["asset"] != stamp
                or row["metrics"] != doc["metrics"]
                or row["revision_of"] != parent
                or row["first_submit_ns"] != first
                or row["deadline_ns"] != end
                or local_cases.identity(row) != local_cases.identity(plan)
                or row["plan_sha256"] != info["plan_sha256"]
            ):
                return finish("REVISION_MISMATCH")
            point, method = info["point"], info["method"]
            if plan["solver"] == "comsol":
                if (
                    hashlib.sha256(
                        revision_assets.java_recipe(original, initial, point)
                    ).hexdigest()
                    != stamp
                ):
                    return finish("REVISION_MISMATCH")
            elif info.get("generated_channel") and auto_channel:
                try:
                    model = channel_revision.candidate(root, doc, report, plan, point)
                    built = channel_revision.recorded(
                        folder, contract, point, base, model
                    )
                    if built["sha256"] != stamp:
                        return finish("REVISION_MISMATCH")
                    pool[stamp] = built
                except (ValueError, OSError, TypeError, KeyError) as exc:
                    return finish("REVISION_MISMATCH", reason=str(exc))
            elif pool.get(stamp, {}).get("point") != point:
                return finish("REVISION_MISMATCH")
        if dynamic:
            ac.check_row(row,base)
            if row is not base and info.get("generated_channel"):
                ac.reservation(plan,stamp)
            if round_events.checkpoint_changed(row):
                return finish("REVISION_MISMATCH")
        trial, error = assess(doc, row, point)
        from .numerical_verification import record, supported
        record(doc,report,row,trial,out)
        trial["method"] = method
        trial["elapsed_s"]=max(0,row["finished_ns"]-row.get("started_ns",first))/1e9
        out["history"].append(trial)
        if error and (dynamic or row is base or row["state"]=="TIMEOUT" or row.get("submissions")!=1
                      or row.get("stop_requested_ns") is not None
                      or type(row.get("exit_code")) is not int
                      or row.get("finished_ns",end+1)>end or round_events.checkpoint_changed(row)):
            trial["decision"] = "HOLD"
            return finish(error)
        if dynamic and row is not base:
            past=out["history"][:-1]
            expected=ac.explain(doc,past,out["best"],point,method)
            if info.get("generated_channel"):
                raw,why=ac.propose(doc,bounds,past,out["best"])
                checked,how,source=ac.review(root,doc,report,folder,past,out["best"],raw,why,contract,end,True)
                if (checked,how)!=(point,method):
                    return finish("REVISION_MISMATCH")
                expected["source_review"]=source
            if info.get("analysis")!=expected:
                return finish("REVISION_MISMATCH")
            trial["analysis"]=expected
            trial["observed"]=ac.compare(trial,expected)
            out.pop("next_analysis",None)
        better = not error and search.retain(out["best"], trial)
        trial["decision"] = "INVALID" if error else "KEEP" if better else trial.get("decision","REVERT")
        if error:
            trial["reason"] = error
        if better:
            out["best"] = trial
        estimate = max(estimate, row["finished_ns"] - row.get("started_ns", first))
        trial["selected_after"] = out["best"]["asset"] if out["best"] else None
        if len(out["history"])>len(rows) and supported(trial) and not error and all(s["status"] == "PASS" for s in trial["scores"].values()):
            return finish("CONDITIONAL_PASS" if row is not base else "PASS")
        index = len(out["history"]) - 1
        if index < len(rows):
            row = rows[index]
            continue
        out["comparable_trial_s"]=estimate/1e9
        remaining = managed_job.remaining(end)
        out["remaining_s"] = max(remaining, 0) / 1e9
        if remaining <= 0:
            return finish("EXPIRED")
        if limit != "until_deadline" and len(rows) >= limit:
            return finish("BUDGET_EXHAUSTED")
        if remaining <= estimate + int(reserve * 10**9):
            return finish("INSUFFICIENT_TIME")
        if not supported(trial) and not numerical_study:
            return finish("DIAGNOSE",reason=trial["verification"]["next_action"])
        if cfg.get("resolution_axis") is not None:
            from .attended_revision import candidates
            if not pool or pool!=candidates(path,doc,plan):return finish("REVISION_MISMATCH")
            if len(rows)==len(pool):return finish("PREPARED_EXHAUSTED")
            from .numerical_verification import permitted
            if not permitted(doc.get("numerical_verification") or {},list(pool)[len(rows)],
                             dict(domain="numerics"),trial.get("verification")):
                return finish("DIAGNOSE",reason="Review the next mesh experiment against observed evidence")
            point,method=list(pool.values())[len(rows)]["point"],"ORDERED_RESOLUTION"
        else:
            point, method = (ac.propose(doc,bounds,out["history"],out["best"]) if dynamic
                             else search.propose(bounds, out["history"], out["best"]))
        if point is None:
            # A depleted proposal generator is not evidence of a physically admissible point.
            if not (execute and dynamic and auto_channel and (cfg.get("research_agent") is True or trial_policy.local_pivot(cfg))
                    and len(rows)>=len(pool) and out["best"] and
                    all(any(t["point"]==v["point"] for t in out["history"]) for v in pool.values())):
                return finish("EXHAUSTED")
        model = None
        if plan["solver"] == "fluent":
            ready = search.choose_pool(
                [i["point"] for i in pool.values()], out["history"], point, bounds
            )
            if ready is None:
                if pool and doc.get('prepared_study') is True and not auto_channel and len(rows)==len(pool):
                    return finish('PREPARED_EXHAUSTED',proposal=point,method=method)
                if not auto_channel:
                    return finish("BUILD_REQUIRED", proposal=point, method=method)
                if dynamic and execute:
                    req=doc["revision"]
                    if not managed_job.stop_path(root,req["stop_receipt"]).is_file():
                        return finish("STOP_RECEIPT_UNAVAILABLE")
                    ac.clock(base)
                    until=min(end,time.time_ns()+base["watch_end_tick"]-time.perf_counter_ns())
                    point,method,source=ac.review(root,doc,report,folder,out["history"],out["best"],
                                                  point,method,contract,until,False)
                    ac.clock(base)
                    if time.time_ns()>=until:
                        return finish("INSUFFICIENT_TIME")
                    if point is None:
                        answer=source.get("answer",{})
                        explicit=(source.get("mode")=="CODEX" and answer.get("action")=="default"
                                  and answer.get("field")=="" and answer.get("value")==0)
                        return finish("EXHAUSTED" if explicit else "HOLD_AGENT_REVIEW",agent_review=source)
                    ac.check_point(doc,initial,point)
                try:
                    model = channel_revision.candidate(root, doc, report, plan, point)
                except (KeyError, TypeError, ValueError, OSError) as exc:
                    return finish(
                        "BUILD_REQUIRED", proposal=point, method=method, reason=str(exc)
                    )
                if not execute:
                    return finish(
                        "BUILD_PROPOSED", proposal=point, method=method, channel=model
                    )
            elif ready != point:
                method = "nearest_prepared_" + method
                point = ready
        if dynamic:
            ac.check_point(doc,initial,point)
            analysis=ac.explain(doc,out["history"],out["best"],point,method)
            if model and execute:
                analysis["source_review"]=source
            out["next_analysis"]=analysis
        if not execute:
            return finish("PROPOSED", proposal=point, method=method)
        req = doc.get("revision", {})
        if (
            req.get("authorized") is not True
            or not str(req.get("reason") or "").strip()
        ):
            return finish("NO_REVISION_AUTHORITY")
        if req.get("parent_sha256", parent) != parent or req.get("input_sha256"):
            return finish("SPECIFIC_REVISION_ONLY")
        if not req.get("stop_receipt") or not managed_job.stop_path(root,req["stop_receipt"]).is_file():
            return finish("STOP_RECEIPT_UNAVAILABLE", proposal=point)
        if (
            wf.read(path) != source_doc
            or (fit and wf.read(root / doc["calibration_plan"]) != fit)
            or wf.read(folder / "submitted.json") != report["binding"]
            or local_cases.selected(root / doc["plan"]) != [plan]
            or local_cases.fr._hash(
                root / plan["recipe" if plan["solver"] == "comsol" else "case"]
            )
            != parent
        ):
            return finish("INPUT_CHANGED")
        if plan["solver"] == "comsol":
            try:
                revision_assets.java_recipe(original, initial, point)
            except ValueError as exc:
                return finish("BUILD_REQUIRED", proposal=point, reason=str(exc))
        revision_assets.immutable(binding, wf.encode({"contract": contract}).encode())
        if model:
            if dynamic:
                ac.clock(base)
            finish("BUILDING", proposal=point, method=method)
            try:
                item = channel_revision.prepare(
                    root, folder, doc, plan, base, point, model, contract
                )
            except TimeoutError as exc:
                return finish("EXPIRED", reason=str(exc))
            except (KeyError, TypeError, ValueError, OSError, RuntimeError) as exc:
                return finish("BUILD_REVIEW", reason=str(exc))
            if item["sha256"] in pool:
                return finish("DUPLICATE_ASSET")
            if dynamic:
                ac.clock(base)
                ac.reservation(plan,item["sha256"],create=True)
            pool[item["sha256"]] = item
            out.setdefault("builds", []).append(item)
            if (
                wf.read(path) != source_doc
                or local_cases.selected(root / doc["plan"]) != [plan]
                or wf.read(folder / "submitted.json") != report["binding"]
                or (fit and wf.read(root / doc["calibration_plan"]) != fit)
                or local_cases.fr._hash(root / plan["case"]) != parent
            ):
                return finish("INPUT_CHANGED")
            if managed_job.remaining(end) <= estimate + int(reserve * 10**9):
                return finish("INSUFFICIENT_TIME")
        # Match case_revision.request before hashing the child, without mutating the baseline.
        child_plan = plan
        if plan["solver"] == "fluent" and not plan.get("version"):
            original_plan = wf.read(Path(base["folder"]) / "plan.json")
            child_plan = dict(plan, version=original_plan["version"])
        if dynamic:
            ac.clock(base)
            if not model:
                ac.reservation(plan,next(h for h,v in pool.items() if v["point"]==point))
        sibling, task, stamp = revision_assets.stage(
            root, child_plan, doc, initial, point, method, original, pool
        )
        (child,) = local_cases.selected(sibling)
        info = {
            "contract": contract,
            "asset": stamp,
            "point": point,
            "method": method,
            "plan_sha256": local_cases.fr.content_digest(child),
            "task": str(task),
            "generated_channel": bool(model),
        }
        if dynamic:
            info["analysis"]=analysis
        revision_assets.immutable(
            folder / ("candidate-" + stamp + ".json"), wf.encode(info).encode()
        )
        finish("REQUESTED", pending=info)
        if managed_job.remaining(end) <= estimate + int(reserve * 10**9):
            return finish("INSUFFICIENT_TIME")
        try:
            if supplement is not None:supplement.alive()
            receipt = case_revision.run(sibling, True, task)
        except (ValueError, KeyError, OSError, RuntimeError, sqlite3.Error) as exc:
            return finish("REVISION_REVIEW", reason=str(exc))
        out["new_submissions"] += receipt["new_submissions"]
        if receipt["state"] not in ("CLOSED", "FAILED", "TIMEOUT", "REPLAY"):
            return finish(receipt["state"])
        out.pop("pending", None)
        _, rows = history(root, plan)
        if index >= len(rows) or rows[index]["input_sha256"] != stamp:
            return finish("RECONCILE_LEDGER")
        row = rows[index]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("task", type=Path)
    parser.add_argument("--execute", action="store_true")
    args = parser.parse_args()
    try:
        out = run(args.task, args.execute)
        print(wf.encode(out))
        return (
            0 if not args.execute or out["state"] in ("PASS", "CONDITIONAL_PASS") else 2
        )
    except (
        ValueError,
        KeyError,
        OSError,
        RuntimeError,
        TypeError,
        sqlite3.Error,
    ) as exc:
        print(json.dumps({"error": str(exc), "auto_retry": False}))
        return 2

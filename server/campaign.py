"""Ordinary workflow delivery. A campaign indexes cases; only local_cases owns solver time."""
from pathlib import Path
import json
import os
import time
from . import science_workflow as wf, local_cases, implementation_controls
from .revision_assets import immutable
from .science_report import replace


def compile_task(path, policy=None):
    from .score_binding import compile_scores
    path=compile_scores(path)
    doc=wf.read(path)
    if not doc.get("plan") or doc.get("environment_block"):
        return path
    if policy is None and not (doc.get("revision",{}).get("authorized") is True
                               or doc.get("autonomy",{}).get("authorized") is True):
        return path
    from .trial_policy import VERSION, requested
    adaptive = (requested(doc)
                and not doc.get("prepared_study") and not doc.get("calibration_plan"))
    if adaptive:
        # Resolve a split build back to its frozen task. Never retrofit a submitted case.
        folder=path.parent/".paper2simu-science"/wf.digest(list(local_cases.identity(doc)[:2]))[:24]
        if (folder/"submitted.json").exists() and not wf.read(folder/"submitted.json").get("trial_policy_sha256"):
            return path
        if doc.get("ordinary_recovery") and doc.get("improvement",{}).get("trial_policy")==VERSION:
            return path
        if doc.get("improvement") and not doc.get("autonomy",{}).get("trial_policy") and not doc.get("trial_policy"):
            return path
    if not adaptive and not policy and not doc.get("prepared_study") and doc.get("improvement") and not doc.get("controls"):
        return path
    root=path.parent
    plan_path=(root/doc["plan"]).resolve(strict=True)
    plan,=local_cases.selected(plan_path)
    if plan_path.parent!=root or local_cases.identity(doc)!=local_cases.identity(plan):
        raise ValueError("task identity mismatch")
    if doc.get("revision",{}).get("authorized",True) is not True:
        return path
    if doc.get("revision",{}).get("input_sha256"):
        raise ValueError("revision request cannot replace a baseline")
    if not doc.get("paper_file") or not (root/doc["paper_file"]).is_file():
        raise ValueError("paper file required for autonomous recovery")
    doc.setdefault("revision",{}).update(authorized=True)
    doc["revision"].setdefault("stop_receipt","stop-drill/stop.json")
    doc["revision"].setdefault("reason","Original case: correct observed implementation discrepancies then evaluate supported assumptions")
    cfg=doc.setdefault("improvement",{})
    if adaptive:
        cfg.setdefault("trial_policy", VERSION)
    cfg.setdefault("max_revisions","until_deadline")
    cfg.setdefault("policy","adaptive-22")
    cfg.setdefault("parameter_learning","study-v3" if doc.get("construction") else "paired-v1")
    implementation_controls.validate(doc,root,plan)
    doc["ordinary_recovery"]=True
    compiled=root/("ordinary-"+wf.digest(doc)[:20]+".json")
    immutable(compiled,wf.encode(doc).encode())
    return compiled


def entries(path,spec):
    root=path.resolve().parent
    if spec.get("authorized") is not True or not spec.get("tasks"):
        raise ValueError("no selected authorized batch")
    cases=set()
    paths=[]
    for record in spec["tasks"]:
        item=(root/record["task"]).resolve(strict=True)
        if not item.is_relative_to(root) or item.parent==root:
            raise ValueError("expected case directory inside batch")
        doc=wf.read(item)
        identity=local_cases.identity(doc)
        if (identity[:2] in cases or item.parent in {p.parent for p in paths}
                or identity!=local_cases.identity(record)):
            raise ValueError("duplicate case or selection mismatch")
        cases.add(identity[:2])
        paths.append(item)
    return paths


def one(path,execute,built,policy=None):
    # Split build / execute uses the same derived task as a combined first run.
    from .trial_policy import requested
    from .score_binding import compile_scores
    path=compile_scores(path)
    split = (execute or built) and requested(wf.read(path))
    if (execute and built) or split:
        from .paper_study import bootstrap
        path=compile_task(bootstrap(path) if execute and built else path,policy)
    doc=wf.read(path)
    result,folder=wf.run(path,execute,built)
    path=Path(result.get("effective_task",path))
    follow=wf.continue_authorized(path,result,execute)
    from .c3_research import supplement
    supplement(path,folder,result,follow,execute)
    if execute and not follow and result["verdict"] in ("FAILED","REVIEW"):
        from .trial_policy import continuation
        follow=dict(state="DIAGNOSE",reason=continuation(wf.read(path),result,execute),
                    actions=result.get("next",[]))
        from .next_review import attach
        attach(folder,wf.read(path),result,follow,execute)
    return result,folder,follow,path


def ledger_rows(path):
    """A campaign reserves one case directory. A study brief may have no plan."""
    import json
    import sqlite3
    from contextlib import closing
    key = local_cases.identity(wf.read(path))
    file = path.parent / ".paper2simu-local" / "cases.sqlite3"
    try:
        file.stat()
    except FileNotFoundError:
        if file.is_symlink() or file.parent.is_symlink():
            raise ValueError("unresolved ledger path")
        if file.parent.exists() and any(x.name.startswith(("run-", "revision-")) for x in file.parent.iterdir()):
            raise ValueError("run without ledger")
        if any((path.parent/".paper2simu-science").glob("*/submitted.json")):
            raise ValueError("submission receipt without ledger")
        return []
    if file.resolve() != file:
        raise ValueError("unexpected ledger location")
    with closing(sqlite3.connect(file.as_uri()+"?mode=ro", uri=True, timeout=1)) as db:
        db.execute("BEGIN")
        bases = db.execute("SELECT paper,id,op,data FROM cases").fetchall()
        if len(bases) != 1 or bases[0][:3] != key:
            raise ValueError("unbound case ledger")
        base = json.loads(bases[0][3])
        if local_cases.identity(base) != key:
            raise ValueError("case identity changed")
        rows = [base]
        if db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='case_revisions'").fetchone():
            # Legacy campaign tables have no separate asset key. They can be
            # observed but cannot establish the managed pre-create barrier.
            keyed=any(col[1]=="input_sha256" for col in db.execute("PRAGMA table_info(case_revisions)"))
            query=("SELECT paper,case_id,input_sha256,data FROM case_revisions ORDER BY rowid" if keyed else
                   "SELECT paper,case_id,NULL,data FROM case_revisions ORDER BY rowid")
            for paper, case, asset, data in db.execute(query):
                child = json.loads(data)
                if ((paper, case) != key[:2] or local_cases.identity(child)[:2] != key[:2]
                        or (keyed and (not asset or child.get("input_sha256")!=asset))
                        or (not keyed and "launch_phase" in child)):
                    raise ValueError("revision identity changed")
                rows.append(child)
        return rows


def clear_to_advance(path,*,reconciled_source=None,comparison=None):
    import sqlite3
    try:
        rows = ledger_rows(path)
        if len(rows)==1 and rows[0].get("state")=="SUBMITTED" and path.parent.parent.name==".paper2simu-comparisons":
            from .comparison_audit import for_task
            receipt = for_task(path)
            if comparison is not None:
                comparison.update(receipt)
            return True
        for row in rows:
            if row.get("state")=="RECONCILED_CONTINUATION":
                from .recovery import digest
                proof=row.get("continuation") or {}
                d=Path(row["folder"])/"continuation"
                if not (reconciled_source and proof.get("source")==reconciled_source and row.get("submissions")==1 and proof.get("original_state")=="SUBMITTED"
                        and proof.get("original_exit")=="UNKNOWN" and proof.get("scientific_pass") is False
                        and proof.get("verified_ns",row["deadline_ns"])<row["deadline_ns"]
                        and proof.get("proof",{}).get("pair")=={n:digest(d/n) for n in ("result.cas.h5","result.dat.h5")}
                        and proof["proof"].get("files")=={n:digest(d/n) for n in ("intent.json","progress.json","before.json","after.json","verified.json","residuals.json")}):
                    return False
            elif row["state"] not in ("CLOSED","FAILED","TIMEOUT"):
                return False
            active = row.get("active_at_close")
            if row.get("job_root_pid") or row.get("submissions") or row["state"] != "FAILED" or active is not None:
                if type(active) is not int or active != 0:
                    return False
        return True
    except (sqlite3.Error, OSError, ValueError, TypeError, KeyError, AttributeError, IndexError) as exc:
        if comparison is not None:
            comparison.update(reason=type(exc).__name__+": "+str(exc))
        return False


def draft(path, selected):
    """Explicit order only. A generated draft never grants execution."""
    root = path.resolve().parent
    records = []
    for name in selected:
        item = (root/name).resolve(strict=True)
        paper, case, op = local_cases.identity(wf.read(item))
        records.append(dict(task=item.relative_to(root).as_posix(), paper=paper,
                            case_id=case, operation_id=op))
    spec = dict(authorized=False, tasks=records)
    entries(path, dict(spec, authorized=True))
    with path.open("x", encoding="utf8") as out:
        out.write(wf.encode(spec))
    print(wf.encode(dict(state="DRAFT", count=len(records), authorized=False)))
    return 0


def progress(path):
    import sqlite3
    spec = wf.read(path)
    paths = entries(path, spec)
    manifest = path.resolve().parent/"campaign-results.json"
    report = wf.read(manifest) if manifest.exists() else dict(results={}, state="NOT_STARTED")
    if manifest.exists() and report.get("snapshot") != wf.digest([spec,[wf.digest(wf.read(p)) for p in paths]]):
        raise ValueError("batch selection changed")
    rows = []
    for item in paths:
        key = str(item.relative_to(manifest.parent))
        outcome = report["results"].get(key,{})
        rec = dict(task=key, outcome=outcome.get("state"), report=outcome.get("report"))
        try:
            jobs = ledger_rows(item)
            rec["trials"] = [dict(state=j["state"], pid=j.get("job_root_pid"),
                                  deadline_ns=j.get("deadline_ns"),
                                  elapsed_ns=(j.get("returned") or {}).get("iterate_elapsed_ns"))
                             for j in jobs]
        except (sqlite3.Error, OSError, ValueError, TypeError, KeyError, AttributeError) as error:
            rec["ledger_error"] = str(error)
        rows.append(rec)
    print(wf.encode(dict(state=report["state"], current=report.get("current"), planned=len(rows),
                         processed=len(report["results"]), acceptable=sum(
                         r.get("acceptable") is True for r in report["results"].values()), cases=rows)))
    return 0


def run(path,spec,execute,built):
    paths=entries(path,spec)
    if not execute:
        print(wf.encode(dict(state="PLAN_ONLY",tasks=[str(p) for p in paths])))
        return 0
    if not built:
        raise ValueError("use --built for prepared campaign inputs")
    import sqlite3
    from contextlib import closing
    root=path.resolve().parent
    with closing(sqlite3.connect(root/"campaign.lock.sqlite",timeout=0)) as lock:
        lock.execute("BEGIN IMMEDIATE")
        manifest=root/"campaign-results.json"
        snapshot=wf.digest([spec,[wf.digest(wf.read(p)) for p in paths]])
        report=wf.read(manifest) if manifest.exists() else dict(snapshot=snapshot,results={})
        if report["snapshot"]!=snapshot:
            raise ValueError("batch selection changed")
        def save(state):
            report.update(state=state,updated_ns=time.time_ns())
            replace(manifest,wf.encode(report))
        holds = report.setdefault("unresolved", {})
        if report.get("pending") and report.get("current"):
            holds.setdefault(report["current"], report["pending"])
        if report.get("state") == "RUNNING" and report.get("current"):
            prior = report["current"]
            if not (root/prior).parent.joinpath(".paper2simu-local/cases.sqlite3").is_file():
                holds.setdefault(prior, dict(state="INTERRUPTED_NO_LEDGER", task=prior))
        for item in paths:
            key=str(item.relative_to(root))
            pending_here = key in holds
            missing = pending_here and not (item.parent/".paper2simu-local/cases.sqlite3").is_file()
            comparison = {}
            prior_proof = report.get("nonoverlap",{}).get(key)
            if (missing or not clear_to_advance(item,comparison=comparison)
                    or (prior_proof and prior_proof != comparison)):
                report["current"]=key
                report["pending"]=holds.setdefault(key, dict(state="LEDGER_UNCERTAIN",task=key))
                if comparison.get("reason"):
                    report["pending"]["reason"] = comparison["reason"]
                elif prior_proof and prior_proof != comparison:
                    report["pending"]["reason"] = "comparison proof changed"
                save("RECONCILE_ACTIVE")
                return 2
            if pending_here:
                holds.pop(key)
                report.pop("pending",None)
            if comparison:
                # An already consumed sibling can never be submitted by campaign.one.
                report.setdefault("nonoverlap",{})[key] = comparison
                report["results"][key]=dict(**comparison,acceptable=False,task=key)
                save("ADVANCING")
                continue
            if key in report["results"]:
                continue
            report["current"]=key
            save("RUNNING")
            try:
                result,folder,follow,task=one(item,True,True,spec)
                state=(follow or {}).get("state",result["verdict"])
                result_row=dict(state=state,verdict=result["verdict"],native=result["native_state"],
                    report=str(folder/"report.md"),task=str(task),follow=follow,
                    acceptable=state in ("PASS","CONDITIONAL_PASS"))
                replace(folder/"outcome.json",wf.encode(result_row))
            except Exception as error:
                from . import uncertainty_plan as r4
                if (r4.enabled() and not (item.parent/".paper2simu-local/cases.sqlite3").exists()
                    and not list((item.parent/".paper2simu-science").glob("*/submitted.json"))
                    and (str(error).startswith(("R4 REVIEW","HOLD_APPROVAL","HOLD_TRUST")) or
                         list((item.parent/".paper2simu-science").glob("*/pending-*.json")) or
                         list((item.parent/".paper2simu-science").glob("*/c3-error-*.json")))):
                    report.setdefault("deferred",{})[key]=dict(reason=repr(error),acceptable=False)
                    report["current"]=None
                    save("RESEARCH_PENDING")
                    return 2
                result_row=dict(state="BLOCKED",reason=repr(error),acceptable=False)
            report.get("deferred",{}).pop(key,None)
            if not clear_to_advance(item):
                holds[key]=report["pending"]=result_row
                save("RECONCILE_ACTIVE")
                return 2
            report["results"][key]=result_row
            print(key,result_row["state"],flush=True)
            report.pop("pending",None)
            save("ADVANCING")
        report.pop("pending",None)
        report["current"]=None
        save("COMPLETED")
        return int(not all(r["acceptable"] for r in report["results"].values()))

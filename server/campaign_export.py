"""Offline ledger exports. Never initiate, resume, or score a solve."""
import csv
import json
import sqlite3
import socket
import time
from pathlib import Path
from . import campaign as c, science_workflow as wf

def read_optional(path):
    return wf.read(path) if path.is_file() else {}

def match(job, trial, *, baseline_report=False):
    key=(trial.get("events") or {}).get("job_key") or []
    return (bool(job.get("job_root_pid")) and bool(job.get("input_sha256"))
            and (baseline_report or trial.get("folder")==job.get("folder"))
            and trial.get("asset")==job["input_sha256"]
            and key==[socket.gethostname()]+[job[k] for k in
                ("paper","case_id","operation_id","solver","job_root_pid","job_created","input_sha256")])

def collect(path, outcome):
    paper,case,op=c.local_cases.identity(wf.read(path))
    folder=path.parent/".paper2simu-science"/wf.digest([paper,case])[:24]
    jobs=c.ledger_rows(path)
    report=read_optional(folder/"report.json")
    history=read_optional(folder/"improvement.json")
    best=history.get("best") or {}
    trials=history.get("history",[])
    state=outcome.get("state") or history.get("state") or report.get("verdict","NOT_STARTED")
    rows=[]
    for i,job in enumerate(jobs):
        hits=[t for t in trials if match(job,t)]
        if not i and not trials and report:
            t=dict(asset=report.get("binding",{}).get("asset_sha256"),
                   events=report.get("native_events"),scores=report.get("metrics"))
            if match(job,t,baseline_report=True):
                hits=[t]
        t=hits[0] if len(hits)==1 else {}
        chosen=bool(t and job["state"]=="CLOSED" and
                    (match(job,best) if best else not i and state=="PASS"))
        rows.append(dict(paper=paper,case=case,trial=i,folder=job.get("folder"),
            pid=job.get("job_root_pid"),asset=job.get("input_sha256"),
            state=job["state"],active=job.get("active_at_close"),first_ns=job.get("first_submit_ns"),
            deadline_ns=job.get("deadline_ns"),elapsed_ns=(job.get("returned") or {}).get("iterate_elapsed_ns"),
            bound=bool(t),selected=chosen,method=t.get("method"),decision=t.get("decision"),
            reason=t.get("reason"),point=t.get("point"),scores=t.get("scores") or {}))
    if any(r["state"] not in ("CLOSED","FAILED","TIMEOUT") or r["active"]!=0 for r in rows):
        state="IN_PROGRESS_OR_UNCERTAIN"
    elif not rows:
        state="NO_LEDGER"
    elif not all(r["bound"] for r in rows):
        state="UNMATCHED_RECORDS"
    return dict(paper=paper,case=case,operation=op,source=str(path),outcome=state,
                report=str(folder/"report.md"),history_count=len(trials),runs=rows)

def cell(value):
    if isinstance(value,(list,dict)):
        value=json.dumps(value,ensure_ascii=False)
    if isinstance(value,str) and value.lstrip().startswith(("=", "+", "-", "@")):
        return "'"+value
    return value

def export(path, target):
    path=path.resolve(strict=True)
    spec=wf.read(path)
    batch="tasks" in spec
    paths=c.entries(path,spec) if batch else [path]
    manifest=read_optional(path.parent/"campaign-results.json") if batch else {}
    if manifest and manifest.get("snapshot")!=wf.digest([spec,[wf.digest(wf.read(p)) for p in paths]]):
        raise ValueError("batch selection changed")
    items=[]
    for item in paths:
        outcome=manifest.get("results",{}).get(str(item.relative_to(path.parent)),{})
        try:
            items.append(collect(item,outcome))
        except (sqlite3.Error,OSError,ValueError,KeyError,TypeError,AttributeError) as exc:
            items.append(dict(source=str(item),outcome="UNKNOWN",error=str(exc),runs=[]))
    target.mkdir(parents=True,exist_ok=False)
    summary=["# 工况与修订记录","", "按原始账本与作业身份匹配。未匹配的轮次不填指标。保留轮次沿用原决策，可能未达标。","",
             "|论文 / 工况|流程状态|账本轮数|匹配轮数|保留轮次|保留轮次逐项误差|",
             "|---|---|---:|---:|---:|---|"]
    keys="paper case trial folder pid asset state active first_ns deadline_ns elapsed_ns bound selected method decision reason point".split()
    metrics="reference actual unit mode error status definition source".split()
    with (target/"runs.csv").open("x",encoding="utf-8-sig",newline="") as f:
        writer=csv.writer(f)
        writer.writerow(keys+["metric"]+metrics)
        for item in items:
            rows=item["runs"]
            chosen="—"
            errors=[]
            for row in rows:
                if row["selected"]:
                    chosen=row["trial"]
                for name,score in (row["scores"] or {"":{}}).items():
                    writer.writerow([cell(row[k]) for k in keys]+[cell(name)]+[cell(score.get(k)) for k in metrics])
                    if row["selected"] and score.get("error") is not None:
                        error=score["error"]
                        label=(format(float(error)*100,".4f")+"%" if score.get("mode")=="relative"
                               else str(error)+" "+str(score.get("unit","")))
                        errors.append(str(name)+" "+label+" "+str(score.get("status","")))
            fields=[item.get("paper","?")+" / "+item.get("case","?"),item["outcome"],len(rows),
                    sum(r["bound"] for r in rows),chosen," · ".join(errors) or "—"]
            summary.append("|"+"|".join(str(v).replace("|","/").replace("\n"," ") for v in fields)+"|")
    (target/"summary.md").write_text("\n".join(summary)+"\n",encoding="utf8")
    (target/"snapshot.json").write_text(wf.encode(dict(at_ns=time.time_ns(),source=str(path),
        state=manifest.get("state"),current=manifest.get("current"),cases=items)),encoding="utf8")
    incomplete=any(i["outcome"] in ("IN_PROGRESS_OR_UNCERTAIN","UNKNOWN","UNMATCHED_RECORDS","NO_LEDGER") for i in items)
    print(wf.encode(dict(export_only=True,incomplete=incomplete,archive=str(target),cases=len(items),runs=sum(len(i["runs"]) for i in items))))
    return 2 if any("error" in i for i in items) else 0

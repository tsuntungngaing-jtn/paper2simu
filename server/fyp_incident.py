"""Original-host administrative clearance. Never edits a native or FYP ledger."""
from contextlib import closing
from pathlib import Path
import re
import socket
import sqlite3
import time

from . import campaign, clinic_approval as approval, local_cases as local
from . import science_workflow as wf, windows_job
from .fyp_legacy import direct, require, sha


def authority():
    # The machine administrator must expressly delegate this additional role.
    try:
        key,reviewer,_=approval.trust()
        delegate,=approval.machine_values("IncidentReviewerSID")
    except (ImportError,OSError) as exc:
        raise ValueError("HOLD_TRUST ClinicC2 "+type(exc).__name__) from exc
    except ValueError as exc:
        raise ValueError("HOLD_TRUST "+str(exc)) from exc
    require(delegate==reviewer,"HOLD_APPROVAL incident reviewer not delegated")
    return key


def directory(parent,name):
    path=parent/".fyp-incidents"/name
    require(path.resolve()==path and path.parent.parent==parent and Path(name).name==name,
            "indirect incident path")
    return path


def inventory(folder):
    require(folder.resolve(strict=True)==folder and folder.is_dir(),"indirect incident folder")
    files={}
    for p in folder.rglob("*"):
        require(p.resolve(strict=True)==p and not p.is_symlink(),"indirect evidence")
        if not p.is_dir():
            require(p.is_file() and p.stat().st_nlink==1,"linked incident evidence")
            files[p.relative_to(folder).as_posix()]=sha(p)
    return files


def clearance(row,folder):
    """Positive evidence from the kernel or the original inherited Job handle."""
    from . import managed_workflow as managed
    guard=row["guard"]
    pids=[row["job_root_pid"],row["supervisor_pid"],guard["pid"]]
    require(len(set(pids))==3 and all(type(p) is int and p>0 and
            windows_job.process_identity(p) is None for p in pids),"live or reused process identity")
    token=guard["token"]
    require(isinstance(token,str) and re.fullmatch("[a-f0-9]{32}",token)
            and guard["state"]=="ARMED" and guard["job_root_pid"]==pids[0]
            and guard["deadline_ns"]==row["deadline_ns"] and 0<guard["end_tick"]<=row["watch_end_tick"],
            "guard binding")
    path=folder/("guard-"+token+".json")
    empty=folder/("guard-"+token+"-empty.json")
    old=row["workflow_boot"]
    boot=managed.boot_marker()
    if path.exists() or empty.exists():
        gr=wf.read(direct(path))
        proof=wf.read(direct(empty))
        require(gr["reason"] in ("OWNER_LOST","DEADLINE") and gr["terminated"] is True
                and proof["reason"]==gr["reason"] and proof["workflow_owner"]==row["workflow_owner"]
                and proof["job_root_pid"]==pids[0] and type(proof["active_at_close"]) is int
                and proof["active_at_close"]==0 and all(guard[k]==gr[k]==proof[k]
                    for k in ("token","pid","deadline_ns","end_tick"))
                and row["started_ns"]<=gr["request_ns"]<=gr["returned_ns"]<=proof["empty_observed_ns"]<=time.time_ns(),
                "unverified guard termination or Job accounting")
        return dict(method="BOUND_JOB_EMPTY",empty_sha256=sha(empty),guard_sha256=sha(path))
    # A kernel start strictly after the entire window also rules out a
    # surviving member. Cross-check uptime to reject a stale or resumed boot.
    uptime=managed.uptime_ns()
    require(boot["record"]>old["record"]>0 and 0<old["started_ns"]<=row["started_ns"]
            and row["deadline_ns"]<boot["started_ns"]<=time.time_ns()
            and 0<uptime<time.time_ns()-row["deadline_ns"],
            "need original Job empty receipt or independently verified post-deadline kernel boot")
    return dict(method="POST_DEADLINE_BOOT",original=old,current=boot)


def evidence(parent,frozen,pin,name,event):
    from . import managed_workflow as managed
    root=parent/name
    case=frozen["cases"][name]
    task=direct(root/case["task"])
    require(frozen["host"]==socket.gethostname() and frozen["root"]==str(parent)
            and sha(direct(parent/"fyp.json"))==pin and sha(task)==case["task_sha256"]
            and event["round_id"]==frozen["round_id"] and event["reserved"] is True
            and event.get("complete") is False,"unbound incident reservation")
    rows=campaign.ledger_rows(task)
    require(len(rows)>=2,"missing revision")
    base,last=rows[0],rows[-1]
    identity=local.identity(wf.read(task))
    end=base["deadline_ns"]
    require(end==base["first_submit_ns"]+local.FOUR_HOURS_NS and time.time_ns()>=end
            and base["solver"]=="comsol" and last["state"]=="PREPARING"
            and type(last["submissions"]) is int and last["submissions"]==0
            and last.get("launch_phase")!="NOT_STARTED" and last["job_created"]>0
            and rows[-2]["finished_ns"]<=last["started_ns"]<end
            and not any(k in last for k in ("ready","returned","release_published_ns","revision_submit_ns",
                                          "exit_code","empty_observed_ns","terminal_sha256")),
            "not an expired interrupted preparation")
    for row in rows:
        require(local.identity(row)==identity and row["workflow_owner"]==event["owner"]
                and row["solver"]=="comsol" and row["deadline_ns"]==end
                and row["first_submit_ns"]==base["first_submit_ns"]
                and (row is base or (row["revision_of"]==base["input_sha256"] and
                     row["evidence"]["parent_job"]==[base["job_root_pid"],base["job_created"]])),
                "operation, owner, parent or clock conflict")
        if row is not last:
            require(row["submissions"]==1 and row["empty_observed_ns"]<=row["finished_ns"]
                    and windows_job.process_identity(row["job_root_pid"])!=row["job_created"],
                    "unconfirmed preceding Job")
            managed.audit(row,root)
    folder=Path(last["folder"])
    require(folder.parent==root/".paper2simu-local" and folder.name.startswith("revision-")
            and len({r["input_sha256"] for r in rows})==len(rows)
            and len({r["folder"] for r in rows})==len(rows),"foreign or duplicate revision")
    files=inventory(folder)
    require(files.get("NativeRecipe.java")==last["input_sha256"] and not set(files).intersection(
        ("ready.json","release.json","returned.json","settled.json","terminal-c2.json","reader-ready.json",
         "reader-member.json","saved.json","readback.json")) and
        not any(Path(n).name in ("model.mph","independent.tsv","post-time.json") for n in files),
        "release evidence conflict or different recipe")
    proof=clearance(last,folder)
    return dict(purpose="FYP_ARCHIVE_INTERRUPTED_REVISION_ONLY_V1",host=frozen["host"],
                root=str(root),register_sha256=pin,round_id=frozen["round_id"],identity=list(identity),
                owner=event["owner"],reservation_sha256=wf.digest(event),ledger_rows_sha256=wf.digest(rows),
                files_sha256=wf.digest(files),file_count=len(files),input_sha256=last["input_sha256"],
                parent_terminals=[r["terminal_sha256"] for r in rows[:-1]],
                job=[last["job_root_pid"],last["job_created"]],supervisor=last["supervisor_pid"],
                guard_pid=last["guard"]["pid"],first_submit_ns=base["first_submit_ns"],deadline_ns=end,
                resource_evidence=proof,historical_state="PREPARING",recorded_submissions=0,
                release="UNKNOWN",exit_code="UNKNOWN",hard_stop="UNKNOWN",retry_authorized=False,
                scientific_pass=False,original_budget="EXPIRED",scope="advance frozen queue only; no solver permit")


def apply(parent,frozen,pin,done):
    """Overlay a signed incident only on the original, unchanged reservation."""
    for name in frozen["cases"]:
        entry=done.get(name,{})
        require("incident" not in entry,"incident cannot be supplied by journal")
        folder=directory(parent,name)
        records=list(folder.glob("accepted-*.json"))
        if not records:
            continue
        request=evidence(parent,frozen,pin,name,entry)
        key=authority()
        for path in records:
            signed=wf.read(direct(path))
            require(path.name=="accepted-"+sha(path)+".json","changed incident record")
            if signed.get("request")==request and signed["expires_ns"]>time.time_ns():
                approval.verify(request,signed,key)
                break
        else:
            raise ValueError("HOLD_APPROVAL renew incident decision against current evidence")
        done[name]=dict(entry,complete=True,physical_pass=False,action="ADMIN_ARCHIVED_UNMET",
                        incident=request,terminal_chain=request["parent_terminals"])


def managed_predecessor(parent,frozen,name,case,task,propose):
    """New research grant is independent of incident clearance and old enrolment."""
    from . import fyp_managed as queue, managed_workflow as managed
    source=direct(Path(case["previous_register"]))
    old=source.parent
    pin=case["previous_sha256"]
    require(old.parent==parent.parent and old!=parent and source.name=="fyp.json"
            and sha(source)==pin,"wrong predecessor register")
    prior=wf.read(source)
    require(prior["root"]==str(old) and prior["host"]==socket.gethostname()
            and prior["paper"]==frozen["paper"] and prior["paper_sha256"]==frozen["paper_sha256"]
            and prior["round_id"]!=frozen["round_id"] and name in prior["cases"],
            "different study or reused round")
    queue.verify_owners(old,prior,pin)
    done={}
    with closing(sqlite3.connect(direct(old/".fyp.sqlite3").as_uri()+"?mode=ro",uri=True)) as db:
        for p,k,data in db.execute("SELECT * FROM journal ORDER BY rowid"):
            require(p==pin and k in prior["cases"],"foreign predecessor event")
            done[k]=wf.decode(data)
    apply(old,prior,pin,done)
    require(all(done[k].get("complete") is True for k in prior["cases"]),
            "finish original selected queue first")
    queue.neighbors(old,prior["cases"],None,done)
    previous=prior["cases"][name]
    event=done[name]
    original=direct(old/name/previous["task"])
    historical=wf.read(original)
    require(original.parent==old/name and sha(original)==previous["task_sha256"]
            and sha(direct(original.parent/historical["paper_file"]))==prior["paper_sha256"]
            and event["physical_pass"] is False and event["action"] in ("EXPIRED_UNMET","ADMIN_ARCHIVED_UNMET")
            and local.identity(historical)==local.identity(dict(previous,paper=prior["paper"]))
            and previous["case_id"]==case["case_id"] and wf.digest(historical["metrics"])==case["reference"]["metrics_sha256"]
            and case["operation_id"].strip().casefold() not in
                {c["operation_id"].strip().casefold() for c in prior["cases"].values()},
            "predecessor identity, outcome or metrics changed")
    rows=campaign.ledger_rows(original)
    base=rows[0]
    for row in rows[:len(event["terminal_chain"])]:
        require(row["solver"]=="comsol" and local.identity(row)==local.identity(historical)
                and row["first_submit_ns"]==base["first_submit_ns"]
                and row["deadline_ns"]==base["first_submit_ns"]+local.FOUR_HOURS_NS<=time.time_ns()
                and (row is base or row["revision_of"]==base["input_sha256"]),
                "invalid predecessor identity or clock")
        if row["state"]=="CLOSED":
            managed.audit(row,old/name)
        else:
            queue.terminal(row,old/name/".paper2simu-local",None,time.time_ns(),managed_failure=True)
    plan,=local.selected(task.parent/wf.read(task)["plan"])
    require(plan["solver"]=="comsol" and local.identity(plan)==local.identity(wf.read(task))
            and plan["case_sha256"] not in {r["input_sha256"] for r in rows}
            and sha(direct(task.parent/plan["recipe"]))==plan["case_sha256"],
            "new authorized native build required")
    if propose:
        require(not (parent/".fyp.sqlite3").exists() and not (task.parent/".paper2simu-local").exists()
                and not campaign.ledger_rows(task),"prior work in new round")
    request=dict(purpose="INDEPENDENT_MANAGED_STUDY_V1",host=frozen["host"],root=str(parent),
                 selection_sha256=frozen["selection_sha256"],round_id=frozen["round_id"],
                 previous_register=pin,previous_rows=wf.digest(rows),previous_event=wf.digest(event),
                 previous_operation=previous["operation_id"],case=case,build=plan["case_sha256"],
                 plan_sha256=sha(direct(task.parent/wf.read(task)["plan"])))
    key=authority()
    if propose:
        approval.issue(parent,request,key)
    else:
        import hashlib
        stamp=hashlib.sha256(approval.encode(request)).hexdigest()
        approval.verify(request,wf.read(direct(parent/("approval-"+stamp+".json"))),key)


def review(owner,commit):
    from . import fyp_managed as queue
    parent=owner.root.parent
    name=owner.root.name
    file=direct(parent/"fyp.json")
    pin=owner.cfg["fyp_sha256"]
    frozen=wf.read(file)
    require(sha(file)==pin,"changed registration")
    queue.validate(file,frozen,owner)
    queue.verify_owners(parent,frozen,pin)
    ledger=direct(parent/".fyp.sqlite3")
    with closing(sqlite3.connect(ledger.as_uri()+"?mode=ro",uri=True)) as db:
        db.execute("BEGIN")
        done={}
        for digest,k,data in db.execute("SELECT * FROM journal ORDER BY rowid"):
            require(digest==pin and k in frozen["cases"],"foreign journal")
            done[k]=wf.decode(data)
        event=done[name]
        require(event["owner"]==owner.key,"foreign reservation")
        first=next(k for k in frozen["cases"] if not done.get(k,{}).get("complete"))
        require(first==name,"wrong queue head")
        rows=campaign.ledger_rows(owner.task)
        for row in rows:
            owner.check_binding(row,rows[0])
        owner.check(rows[0],rows[0])
        request=evidence(parent,frozen,pin,name,event)
        folder=directory(parent,name)
        if not list(folder.glob("accepted-*.json")):
            queue.neighbors(parent,frozen["cases"],name,done)
        folder.mkdir(parents=True,exist_ok=True)
        stem=wf.digest(request)
        path=folder/("request-"+stem+".json")
        if not path.exists():
            with path.open("xb") as f:
                f.write(approval.encode(request))
        require(direct(path).read_bytes()==approval.encode(request),"changed administrative request")
        signed=folder/("approval-"+stem+".json")
        if not commit:
            try:
                authority()
                trust="CONFIGURED"
            except ValueError as exc:
                trust=str(exc)
            return dict(state="REVIEW_REQUIRED",request_file=str(path),request=request,
                        request_sha256=sha(path),approval_file=str(signed),trust=trust,
                        approval="PRESENT_UNVERIFIED" if signed.exists() else "MISSING",
                        retry_authorized=False,execution_performed=False)
        key=authority()
        require(signed.is_file(),"HOLD_APPROVAL missing "+signed.name)
        signed=direct(signed)
        raw=signed.read_bytes()
        approval.verify(request,wf.decode(raw.decode("utf8")),key)
        require(request==evidence(parent,frozen,pin,name,event),"incident changed during review")
        import hashlib
        target=folder/("accepted-"+hashlib.sha256(raw).hexdigest()+".json")
        if not target.exists():
            with target.open("xb") as f:
                f.write(raw)
        require(direct(target).read_bytes()==raw,"incomplete incident archive")
        return dict(state="ADMIN_ARCHIVED_UNMET",decision_sha256=sha(target),
                    scientific_pass=False,retry_authorized=False,execution_performed=False)

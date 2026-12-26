"""Enrolled FYP queue. Invoked inside Service.work's original host mutex."""
from contextlib import closing
from contextvars import ContextVar
import json
from pathlib import Path
import socket
import sqlite3
import time

from . import campaign, science_workflow as wf, local_cases as local
from .fyp_legacy import audit, direct, require, sha, terminal

active = ContextVar("active_fyp_root", default=None)


def register(root):
    return root.parent / "fyp.json"


def protect(root):
    if (register(root).exists() or (root.parent/".fyp.sqlite3").exists()) and active.get()!=root:
        raise ValueError("use enrolled FYP workflow_run")


def validate(file, frozen, owner=None):
    parent = file.parent
    require(frozen["authorized"] is True and frozen["authorization_ref"].strip()
            and frozen["host"] == socket.gethostname() and frozen["root"] == str(parent)
            and frozen["round_id"].strip() and (owner is None or owner.cfg["action"]=="RUN_AND_REVIEW"),
            "unbound new round")
    cases = frozen["cases"]
    if frozen.get("governance")=="personal-v1" or (owner and owner.cfg.get("governance")=="personal-v1"):
        from . import uncertainty_plan
        require(frozen.get("governance")=="personal-v1" and not uncertainty_plan.enabled() and
                (owner is None or (owner.cfg.get("governance")=="personal-v1" and owner.cfg["r4"] is False
                 and owner.cfg["fyp_sha256"]==sha(file))),"unbound personal selection or R4")
    require(cases and len({k.casefold() for k in cases}) == len(cases), "duplicate selection")
    ids, operations, jobs = set(), set(), set()
    legacy_jobs = []
    for name, case in cases.items():
        require(Path(name).name == name and name not in (".",".."), "invalid case directory")
        task = direct(parent/name/case["task"])
        require(task.parent==parent/name, "task outside selected directory")
        doc = wf.read(task)
        identity = local.identity(doc)
        require(case["operation_id"].strip() and case["case_id"].strip() and
                identity == local.identity(dict(case,paper=frozen["paper"])) and
                identity[1] not in ids and identity[2] not in operations and
                sha(task) == case["task_sha256"], "duplicate or changed selection")
        ids.add(identity[1])
        operations.add(identity[2])
        ref = case["reference"]
        require(doc["metrics"] and ref["case_id"] == case["case_id"] and ref["source"].strip()
                and wf.digest(doc["metrics"]) == ref["metrics_sha256"] and
                sha(direct(task.parent/doc["paper_file"])) == frozen["paper_sha256"],
                "missing frozen reference")
        if owner and name == owner.root.name:
            require(task == owner.task and identity == owner.identity, "wrong enrollment")
        if case.get("admission")=="managed-successor-v1":
            from .fyp_incident import managed_predecessor
            managed_predecessor(parent,frozen,name,case,task,owner is None)
            continue
        if case.get("admission") == "first-managed-v1":
            require(case.get("never_submitted") is True and
                    not any(k.startswith("legacy") or k=="ledger_sha256" for k in case)
                    and not doc.get("revision",{}).get("input_sha256"),
                    "first admission requires a genuinely unsubmitted operation")
            if owner is None:
                require(not (parent/".fyp.sqlite3").exists()
                        and not (task.parent/".paper2simu-local").exists()
                        and not campaign.ledger_rows(task), "existing history requires reconciliation")
            continue
        require("admission" not in case, "unknown FYP admission")
        legacy = direct(Path(case["legacy_task"]))
        old = wf.read(legacy)
        require(not legacy.is_relative_to(parent) and sha(legacy) == case["legacy_task_sha256"]
                and local.identity(old)[:2] == identity[:2] and local.identity(old)[2] != identity[2]
                and wf.digest(old["metrics"]) == ref["metrics_sha256"]
                and sha(direct(legacy.parent/old["paper_file"])) == frozen["paper_sha256"],
                "changed paper, case, metrics or reused operation")
        require(case["ledger_sha256"] and len(case["ledger_sha256"])==64, "unbound legacy ledger")
        prior = audit(legacy,case["ledger_sha256"])
        report_sha = prior["jobs"][0].get("report_sha256")
        if report_sha and owner is None:
            case.setdefault("legacy_report_sha256",report_sha)
        require(case.get("legacy_report_sha256")==report_sha,"changed baseline report")
        proof = prior["jobs"][0].get("task_proof")
        if proof and owner is None:
            case.setdefault("legacy_task_proof",proof)
        if proof and proof["source_task"]!=proof["selected_task"]:
            require(case.get("legacy_task_proof")==proof,"changed historical task linkage")
        legacy_jobs.extend(prior["jobs"])
        for job in prior["jobs"]:
            key = tuple(job["job_key"][5:7])
            require(key not in jobs and job["deadline_ns"] <= time.time_ns(), "overlap or old clock still open")
            jobs.add(key)
    require(operations.isdisjoint(j["job_key"][3].strip().casefold()
                                   for j in legacy_jobs), "operation already used")
    if owner:
        require(owner.root.name in cases, "unselected case")


def verify_owners(parent,frozen,pin):
    """Validate an existing round without recreating lost ownership entries."""
    registry=direct(parent.parent/".fyp-owners.sqlite3")
    keys=[("round",frozen["round_id"])]
    keys.extend(("op",case["operation_id"]) for case in frozen["cases"].values())
    with closing(sqlite3.connect(registry.as_uri()+"?mode=ro",uri=True)) as db:
        db.execute("BEGIN")
        for kind,value in keys:
            key=wf.digest([kind,frozen["paper"].casefold(),value.strip().casefold()])
            require(db.execute("SELECT pin FROM owners WHERE id=?",(key,)).fetchall()==[(pin,)],
                    "missing or changed round owner")


def claim_round(parent, frozen, pin):
    # All rounds in this host workspace share the same durable operation registry.
    registry = parent.parent/".fyp-owners.sqlite3"
    if registry.exists():
        direct(registry)
    with closing(sqlite3.connect(registry,timeout=0)) as db, db:
        db.execute("CREATE TABLE IF NOT EXISTS owners(id TEXT PRIMARY KEY,pin TEXT)")
        db.execute("BEGIN IMMEDIATE")
        keys = [("round",frozen["round_id"])]
        keys.extend(("op",case["operation_id"]) for case in frozen["cases"].values())
        # A renamed directory or new operation must not turn a recorded case into
        # a first submission. Audited migrations may still bind a new operation.
        for case in frozen["cases"].values():
            if case.get("admission")=="managed-successor-v1":
                successor=wf.digest(["successor",case["previous_sha256"],case["case_id"].strip().casefold()])
                db.execute("INSERT OR IGNORE INTO owners VALUES(?,?)",(successor,pin))
                require(db.execute("SELECT pin FROM owners WHERE id=?",(successor,)).fetchone()==(pin,),
                        "predecessor already has a successor")
            if "case_id" in case:
                case_key=wf.digest(["case",frozen["paper"].strip().casefold(),case["case_id"].strip().casefold()])
                db.execute("INSERT OR IGNORE INTO owners VALUES(?,?)",(case_key,pin))
                if case.get("admission")=="first-managed-v1":
                    require(db.execute("SELECT pin FROM owners WHERE id=?",(case_key,)).fetchone()==(pin,),
                            "case already registered; reconcile prior history")
        for kind, value in keys:
            key = wf.digest([kind,frozen["paper"].casefold(),value.strip().casefold()])
            db.execute("INSERT OR IGNORE INTO owners VALUES(?,?)",(key,pin))
            require(db.execute("SELECT pin FROM owners WHERE id=?",(key,)).fetchone()==(pin,),
                    "round or operation already bound")


def neighbors(parent, cases, current, done):
    """A future case cannot hide a previous release outside this journal."""
    from .windows_job import process_identity
    for name,case in cases.items():
        if name == current:
            continue
        record = done.get(name,{})
        rows = campaign.ledger_rows(parent/name/case["task"])
        if not record.get("complete"):
            require(not rows, "unregistered neighboring Job")
            continue
        if "incident" in record:
            require(record["action"]=="ADMIN_ARCHIVED_UNMET" and record["physical_pass"] is False
                    and record["incident"]["ledger_rows_sha256"]==wf.digest(rows),
                    "changed administrative scope")
            rows=rows[:-1]
        if "interrupted_revision_sha256" in record:
            from .workflow_progress import precreate
            require(len(rows)>1 and record["action"]=="EXPIRED_UNMET" and record["physical_pass"] is False
                    and record["interrupted_revision_sha256"]==wf.digest(rows[-1])
                    and precreate(rows[-1],rows[0],record["owner"]), "changed preparation fence")
            rows=rows[:-1]
        require(rows and record["terminal_chain"] == [r["terminal_sha256"] for r in rows],
                "neighboring ledger changed")
        for row in rows:
            folder = Path(row["folder"])
            require(folder.parent == parent/name/".paper2simu-local"
                    and row["workflow_owner"] == record["owner"]
                    and sha(direct(folder/"terminal-c2.json"))==row["terminal_sha256"]
                    and wf.read(folder/"terminal-c2.json")=={k:v for k,v in row.items() if k!="terminal_sha256"}
                    and row["active_at_close"]==0 and row["empty_observed_ns"]
                    and process_identity(row["job_root_pid"]) != row["job_created"],
                    "neighboring Job unresolved")


def observe(owner, rows):
    from . import windows_job
    for row in rows:
        if row["state"]=="PREPARING" or (row["state"] in ("SUBMITTED","SAVING") and "submissions" in row):
            from .workflow_progress import observe as project
            require(row is rows[-1],"later ledger entry after preparation")
            phase=project(owner,rows)["phase"]
            return "OBSERVE_ORIGINAL" if phase in ("PREPARING","RUNNING") else phase
        if row["state"] not in ("CLOSED","TIMEOUT","FAILED"):
            return "OBSERVE_ORIGINAL"
        require(row.get("submissions")==1, row.get("error") or "unconfirmed release")
        require(row.get("workflow_owner")==owner.key and local.identity(row)==owner.identity
                and row["first_submit_ns"]==rows[0]["first_submit_ns"]
                and row["deadline_ns"]==rows[0]["deadline_ns"]
                and type(row["active_at_close"]) is int
                and row["active_at_close"]==0 and row.get("empty_observed_ns")
                and windows_job.process_identity(row["job_root_pid"]) != row["job_created"],
                "unresolved owner or Job")
        if row["state"]=="CLOSED":
            owner.check(row,rows[0])
        elif row["state"]=="TIMEOUT" or time.time_ns()>=row["deadline_ns"]:
            require(row is rows[-1], "job after failed or timed out release")
            owner.check_binding(row,rows[0])
            from .managed_workflow import settle_deadline
            settle_deadline(row)
            terminal(row,owner.root/".paper2simu-local",None,time.time_ns(),managed_failure=True)
            return "EXPIRED_UNMET"
        else:
            raise ValueError("HOLD_RECOVER_NUMERICS: verify failed Job before recovery")


def series_evidence(cases,done,current):
    """Only preceding, archived observations. Never use them as new targets."""
    evidence=[]
    for name,case in cases.items():
        if name==current:
            break
        event=done[name]
        require(event.get("complete") and event.get("terminal_chain"),"unfinished series member")
        trials=event.get("rounds") or []
        evidence.append(dict(case_id=case["case_id"],metrics_sha256=case["reference"]["metrics_sha256"],
            terminal_chain=event["terminal_chain"],outcome=event["action"],
            observations=[dict({k:t.get(k) for k in ("asset","decision","scores","selected_after")},
                               **({k:t.get(k) for k in ("elapsed_s","reason","trial_plan")}
                                  if t.get("reason")=="DEADLINE_NO_REOPEN" else {}))
                          for t in trials]))
    return evidence


def dispatch(owner, run):
    from .fyp import decide
    file = direct(register(owner.root))
    pin = owner.cfg["fyp_sha256"]
    require(sha(file)==pin, "changed FYP register")
    frozen = wf.read(file)
    name = owner.root.name
    dbfile = file.parent/".fyp.sqlite3"
    if dbfile.exists():
        direct(dbfile)
    with closing(sqlite3.connect(dbfile,timeout=0)) as db:
        db.execute("CREATE TABLE IF NOT EXISTS journal(pin,name,event)")
        db.execute("BEGIN IMMEDIATE")
        done = {}
        for old,key,data in db.execute("SELECT * FROM journal ORDER BY rowid"):
            require(old==pin, "changed register")
            done[key] = wf.decode(data)
        cases = frozen["cases"]
        from .fyp_incident import apply as apply_incidents
        apply_incidents(file.parent,frozen,pin,done)
        current = next((k for k in cases if not done.get(k,{}).get("complete")),None)
        require(current==name and done.get(name,{}).get("owner",owner.key)==owner.key,
                f"no skip, duplicate or owner change, current={current}")

        def save(event):
            event.update(owner=owner.key,round_id=frozen["round_id"])
            if event.get("complete"):
                event["terminal_chain"] = [r["terminal_sha256"] for r in rows]
            done[name] = event
            db.execute("INSERT INTO journal VALUES(?,?,?)",(pin,name,json.dumps(event,allow_nan=False)))
            db.commit()
            remaining = [k for k in cases if not done.get(k,{}).get("complete")]
            conditional=[k for k in cases if done.get(k,{}).get("action")=="CONDITIONAL_PASS"]
            return dict(state=event["action"],case=event,remaining=remaining,
                        workflow_complete=not remaining,
                        conditional_cases=conditional,
                        direct_reproduction_pass=not remaining and not conditional and all(done[k]["physical_pass"] for k in cases),
                        scientific_pass=not remaining and all(done[k]["physical_pass"] for k in cases))

        try:
            validate(file,frozen,owner)
            neighbors(file.parent,cases,name,done)
            if any(event.get("reserved") or event.get("complete") for event in done.values()):
                verify_owners(file.parent,frozen,pin)
            claim_round(file.parent,frozen,pin)
            previous = done.get(name,{})
            rows = campaign.ledger_rows(owner.task)
            require(bool(rows)==bool(previous.get("reserved")), "unbound or lost native ledger")
            from .workflow_progress import unreleased
            retry_preparation = len(rows)==1 and unreleased(owner,rows[0])
            status = None if retry_preparation else observe(owner,rows)
            if status=="PREPARATION_INTERRUPTED":
                # Journal the interrupted child separately. No terminal receipt,
                # submission, exit code or scientific score is invented for it.
                interrupted=rows[-1]
                rows=rows[:-1]
                event=decide(rows[0],rows[1:],{"verdict":"EXPIRED_UNMET"},time.time_ns())
                require(event["complete"] and event["action"]=="EXPIRED_UNMET"
                        and not event["physical_pass"], "unconfirmed parent expiry")
                return save(dict(event,reserved=True,interrupted_revision_sha256=wf.digest(interrupted),
                                 preparation="EXPIRED_BEFORE_CREATE",rounds=previous.get("rounds",[])))
            if status in ("HOLD_RECONCILE","OBSERVE_ORIGINAL"):
                return dict(state=status,case_complete=False,workflow_complete=False,scientific_pass=False)
            if status or (rows and not retry_preparation and time.time_ns()>=rows[0]["deadline_ns"]):
                verdict={"verdict":status or "EXPIRED"}
                if len(rows)>1 and rows[-1]["state"]=="TIMEOUT":
                    from .next_review import expired_revision
                    verdict["improvement"]=expired_revision(owner.task,rows)
                event=decide(rows[0],rows[1:],verdict,time.time_ns())
                if previous.get("rounds") and not event.get("rounds"):
                    event["rounds"]=previous["rounds"]
                if previous.get("verification") and not event.get("verification"):
                    event["verification"]=previous["verification"]
                event["previous_reason"]=previous.get("reason")
                result=save(dict(event,reserved=True))
                if verdict.get("improvement"):
                    result["native"]=dict(correction=verdict["improvement"])
                return result
            if not rows:
                save(dict(action="RESERVED",complete=False,reserved=True))
                db.execute("BEGIN IMMEDIATE")
            owner.in_preflight = None  # only the executing path can witness a pre-launch refusal
            if wf.read(owner.task).get("improvement",{}).get("series_review") is True:
                owner.series_evidence=series_evidence(cases,done,name)
            token = active.set(owner.root)
            try:
                result = run(owner)
            except Exception:
                # Recover a synchronous approval/tool refusal before local_cases
                # even created storage. Never release an orphaned reservation.
                if (owner.in_preflight is True and not rows and not (owner.root/".paper2simu-local").exists()
                        and not (owner.folder/"submitted.json").exists()
                        and not campaign.ledger_rows(owner.task)):
                    done[name]["reserved"]=False
                raise
            finally:
                active.reset(token)
            rows = campaign.ledger_rows(owner.task)
            if not rows:
                # Only a witnessed, clean non-release may clear the reservation.
                # A crash after RESERVED still requires reconciliation.
                uncertain = owner.in_preflight is not True
                event=dict(action="HOLD_RECONCILE" if uncertain else "HOLD_PREPARATION",
                           complete=False,reserved=uncertain,missing=result.get("reason") or result["state"])
                return dict(save(event),native=result)
            if len(rows)==1 and unreleased(owner,rows[0]):
                return dict(save(dict(action="HOLD_PREPARATION",complete=False,reserved=True,
                                      missing=rows[0].get("error"))),native=result)
            status = observe(owner,rows)
            verdict = dict(verdict=result["state"],improvement=result.get("correction"),verification=result.get("verification"),
                           report=str(owner.folder/"report.md"))
            if status and not (status=="EXPIRED_UNMET" and result["state"]==status):
                verdict = {"verdict":status}
            event = decide(rows[0],rows[1:],verdict,time.time_ns(),doc=wf.read(owner.task))
            return dict(save(dict(event,reserved=True)),native=result)
        except Exception as exc:
            save(dict(action="HOLD_RECONCILE",missing=str(exc),complete=False,
                      reserved=done.get(name,{}).get("reserved",False)))
            raise



def prepare(selection, expected):
    """Compile the host-reviewed ordered selection without submitting or enrolling."""
    require(sha(direct(selection))==expected,"selection digest")
    spec=wf.read(selection)
    parent=Path(spec["root"])
    file=parent/"fyp.json"
    cases={}
    for item in spec["selected"]:
        name=item["directory"]
        require(name not in cases and Path(name).name==name and name not in (".",".."),"duplicate directory")
        task=direct(parent/name/item["task"])
        require(task.parent==parent/name and sha(task)==item["task_sha256"],"changed task")
        cases[name]={k:v for k,v in item.items() if k!="directory"}
    frozen={k:v for k,v in spec.items() if k!="selected"}
    frozen.update(cases=cases,selection_sha256=expected)
    validate(file,frozen)
    # Preserve the exact authorized order. wf.encode sorts mapping keys.
    with file.open("x",encoding="utf8") as stream:
        json.dump(frozen,stream,indent=2,allow_nan=False)
    return sha(file)


if __name__=="__main__":
    import argparse
    parser=argparse.ArgumentParser(description=prepare.__doc__)
    parser.add_argument("selection",type=Path)
    parser.add_argument("sha256")
    args=parser.parse_args()
    print(prepare(args.selection.absolute(),args.sha256))

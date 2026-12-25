"""Read copied receipts only. Never follow persisted absolute paths, launch or change a ledger."""
from pathlib import Path
import json,time,sys,re
from .clinic_approval import sha
from . import fluent_round as fr

def seal(row):
    if not row.get("folder") or not row.get("submissions"):return
    dest=Path(row["folder"])/"terminal-c2.json"
    try:
        if dest.exists():raise FileExistsError(str(dest))
        fr.publish(dest,row)
        row["terminal_sha256"]=sha(dest)
    except OSError as e:
        row.update(reconciliation="HOLD_WRITE",terminal_error=str(e),retry_authorized=False)
        if row["state"]=="CLOSED":row["state"]="HOLD_WRITE"

def preparation(row,folder=None):
    """Observation only. Missing files do not prove that release never happened."""
    guard=row.get("guard") or {}
    token=guard.get("token")
    names=["ready.json","release.json","terminal-c2.json","returned.json","saved.json","readback.json"]
    if isinstance(token,str) and re.fullmatch("[a-f0-9]{32}",token):
        names.extend(["guard-"+token+".json","guard-"+token+"-empty.json"])
    present=[]
    if folder is not None:
        for name in names:
            p=folder/name
            if p.resolve()!=p or p.is_symlink():
                raise ValueError("indirect preparation evidence")
            if p.exists():
                if not p.is_file() or p.stat().st_nlink!=1:
                    raise ValueError("invalid preparation evidence")
                present.append(name)
    conflict=bool(set(present)&set(names[1:6]) or any(k in row for k in
        ("release_published_ns","revision_submit_ns","returned","terminal_sha256","ready")))
    end=row.get("deadline_ns")
    missing=[n for n in names if n not in present]
    if len(names)==6:
        missing.append("bound_guard_identity")
    return dict(classification="HOLD_RECONCILE",ledger_state=row["state"],
                reason="RELEASE_LEDGER_CONFLICT" if conflict else "PREPARATION_UNCONFIRMED",
                first_submit_ns=row.get("first_submit_ns"),deadline_ns=end,
                deadline_elapsed=time.time_ns()>=end if type(end) is int else None,
                observed_files=present,absent_or_unavailable=missing,
                required_evidence=["original release disposition","verified Job closure or pre-create fence"],
                next_action="RECONCILE_ORIGINAL",execution_performed=False,retry_authorized=False)


def inspect(row,folder):
    return _inspect(row, folder, original_pair=False)


def inspect_pair_member(row, folder):
    # Only for the original on-disk dataset, never for moved/copy reconciliation.
    if folder.resolve(strict=True) != Path(row["folder"]).resolve(strict=True):
        raise ValueError("wrong original dataset")
    return _inspect(row, folder, original_pair=True)


def _inspect(row,folder,*,original_pair):
    folder=folder.resolve(strict=True)
    out=dict(ledger_state=row.get("state"),execution_performed=False,retry_authorized=False,
        deadline_elapsed=None,classification="HOLD_RECONCILE")
    def need(v,why):
        if not v:raise ValueError(why)
    def file(name):
        p=folder/name
        need(p.resolve().parent==folder and not p.is_symlink(),"external asset")
        return p
    def read(name):return json.loads(file(name).read_bytes())
    try:
        end=row.get("deadline_ns")
        if type(end) is int:out["deadline_elapsed"]=time.time_ns()>=end
        if row.get("state")=="PREPARING" and row.get("submissions")==0:
            return preparation(row,folder)
        if row.get("submissions")==0 and not row.get("first_submit_ns") and not row.get("job_root_pid") and row.get("state")=="FAILED":
            out.update(classification="PRE_RELEASE_REVIEW",reason="no release recorded, verify preparation separately")
            return out
        need(row["submissions"]==1 and end-row["first_submit_ns"]==14400*10**9,"clock or release count")
        guard=row["guard"]
        need(re.fullmatch("[a-f0-9]{32}",guard["token"]),"guard identity")
        gr=read("guard-"+guard["token"]+".json")
        need(gr["deadline_ns"]==end and all(gr[k]==guard[k] for k in ("pid","token","end_tick")),"guard mismatch")
        out["guard_reason"]=gr["reason"]
        if gr["reason"] in ("OWNER_LOST","DEADLINE"):
            out.update(classification="STOP_REQUEST_ONLY",termination_return=gr["terminated"])
            name="guard-"+guard["token"]+"-empty.json"
            if gr["reason"]=="OWNER_LOST" and gr["terminated"] is True and file(name).exists():
                proof=read(name)
                need(all(proof[k]==gr[k] for k in ("reason","token","pid","deadline_ns","end_tick"))
                     and proof["workflow_owner"]==row["workflow_owner"] and bool(row["workflow_owner"])
                     and proof["job_root_pid"]==guard["job_root_pid"]==row["job_root_pid"]
                     and type(proof["active_at_close"]) is int and proof["active_at_close"]==0
                     and proof["empty_observed_ns"]>=gr["returned_ns"],"unbound empty observation")
                out.update(classification="OWNER_LOST_JOB_EMPTY",active_at_close=0)
            return out
        need(gr["reason"]=="DISARMED","guard error")
        r=read("terminal-c2.json")
        for k in ("paper","case_id","operation_id","solver","input_sha256","plan_sha256","job_root_pid",
                  "job_created","first_submit_ns","deadline_ns","submissions","authorization_sha256","revision_of"):
            need(r.get(k)==row.get(k),"changed "+k)
        need(r["guard"]["receipt"]==gr and r["guard"]["job_root_pid"]==r["job_root_pid"] and
             r["guard"]["deadline_ns"]==end and r["guard"]["state"]=="DISARMED","unbound guard")
        need(r["state"]=="CLOSED" and r["exit_code"]==r["active_at_close"]==0 and
             r["first_submit_ns"]<=r["finished_ns"]<=end,"terminal status")
        if row.get("terminal_sha256"):
            need(sha(file("terminal-c2.json"))==row["terminal_sha256"],"terminal digest")
        need(read("release.json")==dict(operation_id=r["operation_id"],deadline_ns=end),"release")
        need(read("ready.json")==r["ready"] and read("returned.json")==r["returned"],"worker receipts")
        if r["solver"]=="comsol":
            from .comsol_java import read_results
            relative=Path(r["ready"]["folder"]).relative_to(Path(r["folder"]))
            java=(folder/relative).resolve(strict=True)
            need(java.is_relative_to(folder) and sha(file("NativeRecipe.java"))==r["input_sha256"],"Java input")
            verified=read_results(java)
            need(dict(verified,folder=r["ready"]["folder"])==r["readback"],"Java readback")
            out.update(classification="JAVA_PAIR_REVIEW",independent_process="NOT_VERIFIED")
            return out
        need(r["solver"]=="fluent","unsupported solver")
        need(sha(file("current.cas.h5"))==r["input_sha256"],"changed input")
        need(r["saved"]==read("saved.json")=={n:sha(file(n)) for n in ("result.cas.h5","result.dat.h5")},"changed pair")
        rb=r["readback"]
        raw=read("readback.json")
        need(raw and all(rb[k]==v for k,v in raw.items()) and raw["raw"] and
             raw["pid"]==read("observed.json")["pid"] and raw["pid"] not in (r["ready"]["pid"],r["job_root_pid"]) and
             rb["created_at"]>=r["job_created"],"independent reopen")
        need(raw["iterations_before"]==raw["iterations_after"] and type(raw["iterations_before"]) is int
             and raw["additional_iterations"]==0 and rb["iteration_evidence"]=="MEASURED_ZERO","unknown reopen count")
        need(read("returned.json")==r["returned"] and read("ready.json")==r["ready"],"changed telemetry")
        from .round_events import converged
        if r["returned"].get("iteration_source")=="session-v1":
            from .fluent_trace import verified
            need(original_pair, "requires stream-specific audit")
            count, done = verified(dict(r, folder=str(folder))) or (None, False)
            need(done and row["stream_binding"] == r["stream_binding"], "unverified iteration stream")
            after = count
        else:
            need(converged(dict(r,folder=str(folder))),"no converged native evidence")
            count=r["returned"]["iteration_delta"]
            after=read("iteration-output.json")["after"]
        need(type(count) is int and count>0 and raw["iterations_before"]==after,"native count")
        out.update(classification="MATCHED_RECEIPTS" if row.get("terminal_sha256") and row["state"]=="CLOSED"
                   else "RECOVERABLE_EVIDENCE_REVIEW",actual_iterations=count)
    except (ValueError,KeyError,OSError,TypeError,AttributeError) as exc:
        out.update(reason=str(exc))
    return out


def snapshot(dbfile,paper,case,revision=None,*,operation=None):
    """Read exactly one selected record from a self-contained copied database."""
    from contextlib import closing
    import sqlite3
    p=dbfile.resolve(strict=True)
    if any(Path(str(p)+suffix).exists() for suffix in ("-wal","-journal","-shm")):
        raise ValueError("need consistent standalone ledger export")
    key=(paper.strip().casefold(),case.strip().casefold())
    before=sha(p)
    with closing(sqlite3.connect(p.as_uri()+"?mode=ro&immutable=1",uri=True)) as db:
        db.execute("PRAGMA trusted_schema=OFF")
        db.execute("PRAGMA query_only=ON")
        if operation is not None:
            op=operation.strip().casefold()
            parent=db.execute("SELECT op,data FROM cases WHERE paper=? AND (id=? OR op=?)",
                              (*key,op)).fetchall()
            if not op or len(parent)!=1 or parent[0][0]!=op:
                raise ValueError("ambiguous or different operation")
            base=json.loads(parent[0][1])
        if revision:
            rows=db.execute("SELECT data FROM case_revisions WHERE paper=? AND case_id=? AND input_sha256=?",(*key,revision)).fetchall()
        else:
            rows=db.execute("SELECT data FROM cases WHERE paper=? AND id=?",key).fetchall()
    if len(rows)!=1 or sha(p)!=before:raise ValueError("ambiguous or changed snapshot")
    r=json.loads(rows[0][0])
    if (r["paper"].strip().casefold(),r["case_id"].strip().casefold())!=key or (revision and revision!=r["input_sha256"]):
        raise ValueError("ledger identity mismatch")
    if operation is not None:
        from .local_cases import identity, FOUR_HOURS_NS
        if (identity(base)!=(*key,op) or identity(r)!=identity(base)
                or r["solver"]!=base["solver"] or base.get("submissions")!=1
                or type(base.get("first_submit_ns")) is not int or base["first_submit_ns"]<=0
                or base.get("deadline_ns")!=base["first_submit_ns"]+FOUR_HOURS_NS
                or any(base[k]!=r[k] for k in ("first_submit_ns","deadline_ns"))
                or (revision and r.get("revision_of")!=base["input_sha256"])):
            raise ValueError("operation, parent or original deadline mismatch")
        if r.get("state")=="PREPARING" and r.get("submissions")==0:
            return r  # identity-checked observation only, never a release permit
        if "guard" not in r and r.get("state")=="SUBMITTED":
            raise ValueError("missing guard; copies cannot establish non-overlap. "
                             "Use case_flow.py compare on the original host for a registered sibling")
        if (not r.get("job_created") or not r.get("job_root_pid")
                or r["guard"]["job_root_pid"]!=r["job_root_pid"]
                or r["guard"]["deadline_ns"]!=base["deadline_ns"]):
            raise ValueError("unbound guard or missing original Job")
    return r

if __name__=="__main__":
    import argparse,sqlite3
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source",type=Path)
    parser.add_argument("folder",type=Path)
    parser.add_argument("--identity",nargs=2,metavar=("PAPER","CASE"))
    parser.add_argument("--revision")
    parser.add_argument("--operation",help="check unique ledger operation, parent Job scope and original deadline")
    args=parser.parse_args()
    try:
        if (args.revision or args.operation is not None) and not args.identity:
            raise ValueError("operation and revision require ledger identity")
        row=snapshot(args.source,*args.identity,args.revision,operation=args.operation) if args.identity else json.loads(args.source.read_bytes())
        result=inspect(row,args.folder)
        if args.operation is not None:
            result.update({k:row.get(k) for k in ("operation_id","job_root_pid","job_created",
                                              "first_submit_ns","deadline_ns")})
    except (ValueError,KeyError,OSError,TypeError,AttributeError,sqlite3.Error) as exc:
        result=dict(classification="HOLD_RECONCILE",reason=str(exc),execution_performed=False,retry_authorized=False)
    print(json.dumps(result,indent=2))
    sys.exit(0 if result["classification"]=="MATCHED_RECEIPTS" else 2)

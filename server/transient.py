"""Time integration contracts and read-only telemetry. All durations in seconds."""
import json
import math
import time
from pathlib import Path

from .fluent_round import _hash

AXES = {
    "steady_flow": ["residuals", "pressure datum", "mass flow"],
    "transient_flow": ["CFL", "time discretization", "local mesh quality"],
    "phase_change": ["latent heat smoothing", "mushy resistance", "front resolution"],
    "natural_convection": ["buoyancy reference", "hydrostatic pressure", "initial fields"],
    "two_phase": ["interface resolution", "phase fraction", "phase coupling"],
    "cht": ["interface heat balance", "temperature continuity"],
}


def positive(x):
    return type(x) in (float,int) and math.isfinite(x) and x>0


def contract(plan):
    c=plan["transient"]
    paper=c["paper"]
    if (plan["solver"]!="comsol" or c["method"]!="bdf" or c["mode"] not in ("manual","maximum","auto")
            or not all(positive(c[k]) for k in ("target_s","output_s","checkpoint_s"))
            or (c["internal_s"] is not None if c["mode"]=="auto" else not positive(c["internal_s"]))
            or not isinstance(c["physics"],list) or not c["physics"]
            or not set(c["physics"])<=AXES.keys()
            or not all(isinstance(c[k],str) and c[k].strip() for k in ("mapping","context"))
            or not isinstance(paper["source"],str) or not paper["source"].strip()
            or not all(k in paper for k in ("initial_s","maximum_s","chosen_s","tested_s","output_s",
                       "method","coupling","nonlinear","tolerances","mesh"))):
        raise ValueError("incomplete transient contract or unsupported native route")
    for k in ("initial_s","maximum_s","chosen_s","output_s"):
        if paper[k] is not None and not positive(paper[k]):
            raise ValueError("invalid paper time")
    if not isinstance(paper["tested_s"],list) or not all(map(positive,paper["tested_s"])):
        raise ValueError("invalid sensitivity study")
    reference=paper["chosen_s"] or paper["maximum_s"]
    if (reference and c["internal_s"]!=reference and not str(c.get("deviation") or "").strip()):
        raise ValueError("explain deviation from paper time step")
    if paper["maximum_s"] and (c["internal_s"] is None or c["internal_s"]>paper["maximum_s"]):
        raise ValueError("paper upper bound exceeded")
    if type(c.get("resume_from_point",False)) is not bool:
        raise ValueError("invalid restore mode")
    if "wall_checkpoint_s" in c and not positive(c["wall_checkpoint_s"]):
        raise ValueError("invalid save cadence")
    if "phase" not in c and any(not math.isclose(c[k]/c["output_s"],round(c[k]/c["output_s"]),rel_tol=0,abs_tol=1e-8)
           or c[k]<c["output_s"] for k in ("target_s","checkpoint_s")):
        raise ValueError("segment and target must align with output grid")
    if c["mode"]=="manual" and any(v<c["internal_s"] or not math.isclose(v/c["internal_s"],round(v/c["internal_s"]),
            rel_tol=0,abs_tol=1e-8) for v in (c["target_s"],c["output_s"],c["checkpoint_s"])):
        raise ValueError("manual steps must align with requested times")
    from .numerical import validate
    validate(plan)
    if "in_segment" in c:
        from .phase_restart import validate_trial
        validate_trial(c,c["in_segment"])
    if "phase" in c:
        from .phase_restart import validate as validate_phase
        validate_phase(c)
    return c


def history(root,plan):
    """Only verified local evidence. Never transplant a field or override the paper."""
    from .local_cases import identity
    from .science_workflow import digest
    c=contract(plan)
    from .numerical import settings
    matches=[]
    import sqlite3
    from contextlib import closing
    dbpath=root/".paper2simu-local"/"cases.sqlite3"
    if not dbpath.is_file() or dbpath.resolve()!=dbpath:
        return []
    with closing(sqlite3.connect(dbpath.as_uri()+"?mode=ro",uri=True)) as db:
        tables={r[0] for r in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        sealed={json.loads(r[0]).get("terminal_sha256") for table in ("cases","case_revisions")
                if table in tables for r in db.execute("SELECT data FROM "+table)}
    for path in (root/".paper2simu-local").glob("*/terminal-c2.json"):
        try:
            if path.resolve()!=path or _hash(path) not in sealed:
                continue
            row=json.loads(path.read_bytes())
            previous=json.loads((path.parent/"plan.json").read_bytes())
            prior=contract(previous)
            rb=row["readback"]
            if (identity(plan)[0]!=identity(row)[0] or identity(previous)!=identity(row) or row["state"]!="CLOSED" or row["exit_code"]!=0
                    or row["active_at_close"]!=0 or not row["submissions"]
                    or row["input_sha256"]!=previous["case_sha256"]
                    or row["transient"]["contract"]!=digest(prior)
                    or row["transient"]["reopened_s"]!=prior["target_s"]
                    or prior["context"]!=c["context"] or prior["physics"]!=c["physics"]
                    or not plan.get("version") or previous.get("version")!=plan.get("version") or prior["method"]!=c["method"]):
                continue
            model=Path(rb["folder"])/"model.mph"
            if model.resolve()!=model or model.parent.parent!=path.parent or _hash(model)!=rb["mph_sha256"]:
                continue
            matches.append(dict(receipt=_hash(path),achieved_s=prior["target_s"],
                                internal_s=prior["internal_s"],mode=prior["mode"],
                                output_s=prior["output_s"],source="local_reopened",
                                mph=rb["mph_sha256"],settings=settings(prior)))
        except (OSError,KeyError,TypeError,ValueError):
            continue
    return sorted(matches,key=lambda x:x["achieved_s"],reverse=True)


def diagnose(c,previous,current,remaining_s):
    # (physical seconds, monotonic wall seconds, accepted count, rejected count or None)
    t,w,a,r=current
    start,wall,accepted,rejected=previous
    if not all(math.isfinite(n) for n in (t,w,start,wall,remaining_s)) or t<start or w<=wall:
        raise ValueError("discontinuous progress window")
    da=a-accepted
    dr=None if None in (r,rejected) else r-rejected
    if da<0 or (dr is not None and dr<0):
        raise ValueError("discontinuous solver counters")
    speed=(t-start)/(w-wall)
    eta=max(0,c["target_s"]-t)/speed if speed else None
    risk=t<c["target_s"] and (not speed or eta>remaining_s)
    return dict(physical_s=t,wall_delta_s=w-wall,physical_delta_s=t-start,
                rate=speed,eta_s=eta,remaining_s=remaining_s,
                reject_rate=dr/(da+dr) if dr is not None and da+dr else None,
                mean_step_s=(t-start)/da if da else None,
                action="EXPIRED" if remaining_s<=0 else "SAVE_AND_DIAGNOSE" if risk else "CONTINUE",
                axes=[axis for topic in c["physics"] for axis in AXES[topic]] if risk else [])


class Monitor:
    """Tail only complete COMSOL solver-table records. Tfail/NLfail are not rejection counts."""
    def __init__(self,folder,c,deadline):
        self.folder=folder
        self.c=c
        self.deadline=deadline
        self.offset=0
        self.header=False
        self.samples=[]
        self.last_step=None
        self.shrinking=0
        self.risk=False

    def emit(self,item):
        with (self.folder/"transient.jsonl").open("a",encoding="utf8") as f:
            f.write(json.dumps(item,allow_nan=False)+"\n")

    def poll(self):
        path=self.folder/"progress.log"
        if not path.is_file():
            return
        with path.open("rb") as f:
            if path.stat().st_size<self.offset:
                self.offset=0
                self.header=False
                self.samples.clear()
            f.seek(self.offset)
            last=None
            for line in f:
                if not line.endswith(b"\n"):
                    break
                self.offset+=len(line)
                row=line.lower().split()
                if row[:3]==[b"step",b"time",b"stepsize"]:
                    self.header=True
                    self.columns=row
                    self.samples.clear()
                    self.shrinking=0
                    self.last_step=None
                    self.risk=False
                    continue
                if not self.header or len(row)<3 or not row[0].isdigit():
                    continue
                try:
                    step,t,h=int(row[0]),float(row[1]),float(row[2])
                except ValueError:
                    continue
                if not positive(h) or not math.isfinite(t) or t<0:
                    continue
                # COMSOL can insert "out" after Stepsize. These are counters, not rejection rates.
                fields=[x for x in row if x!=b"out"]
                def count(name):
                    if name not in self.columns:
                        return None
                    i=self.columns.index(name)
                    return int(fields[i]) if len(fields)>i and fields[i].isdigit() else None
                tfail,nlfail=count(b"tfail"),count(b"nlfail")
                self.shrinking=self.shrinking+1 if self.last_step and h<self.last_step else 0
                self.last_step=h
                last=t,time.perf_counter(),step,None
            if last is None:
                return
            if self.samples and (last[0]<self.samples[-1][0] or last[2]<self.samples[-1][2]):
                self.samples.clear()
            self.samples.append(last)
            if len(self.samples)<2:
                return
            result=diagnose(self.c,self.samples[0],last,(self.deadline-time.time_ns())/1e9)
            result.update(tfail=tfail,nlfail=nlfail)
            result.update(step_s=self.last_step,shrinking_steps=self.shrinking)
            result["step_exceeds_bound"]=self.c["internal_s"] is not None and self.last_step>self.c["internal_s"]*(1+1e-9)
            if (self.shrinking>=2 or result["step_exceeds_bound"]) and result["action"]=="CONTINUE" and last[0]<self.c["target_s"]:
                result["action"]="SAVE_AND_DIAGNOSE"
                result["axes"]=[x for k in self.c["physics"] for x in AXES[k]]
            self.risk=result["action"]=="SAVE_AND_DIAGNOSE"
            self.emit(result)
            if len(self.samples)>2:
                self.samples.pop(0)

    def watch(self,done):
        while not done.wait(1):
            try:
                self.poll()
            except (OSError,ValueError) as error:
                self.emit(dict(action="TELEMETRY_UNAVAILABLE",reason=str(error)))
                return


def next_end(c,current,rate,remaining,risk=False):
    if remaining<=0:
        raise TimeoutError("original deadline elapsed")
    span=c["checkpoint_s"]
    if rate and "wall_checkpoint_s" in c:
        span=min(span,rate*c["wall_checkpoint_s"])
    if risk or rate and rate*remaining<c["target_s"]-current:
        span=c["output_s"]
    interval=c["output_s"]
    count=round(current/interval)+max(1,math.floor(span/interval))
    return min(c["target_s"],count*interval)


def advance(worker,plan,deadline):
    """One release in the parent Job. Only the live Java sequence may continue."""
    import threading
    from .science_workflow import digest
    from .fluent_round import publish
    c=contract(plan)
    from .numerical import Controller
    controller=Controller(c)
    monitor=Monitor(worker.folder,c,deadline)
    done=threading.Event()
    watcher=threading.Thread(target=monitor.watch,args=(done,),daemon=True)
    watcher.start()
    current=c.get("phase",{}).get("start_s",0)
    rate=None
    index=0
    try:
        worker.recheck()
        worker.send("SOLVE")
        while current<c["target_s"]:
            worker.recheck()
            remaining=(deadline-time.time_ns())/1e9
            if "phase" in c:
                end=next(t for t in [*c["phase"].get("breaks_s",[]),c["target_s"]] if t>current)
            else:
                end=next_end(c,current,rate,remaining,monitor.risk)
            if not current<end<=c["target_s"]:
                raise ValueError("nonadvancing time grid")
            index+=1
            start=time.perf_counter()
            worker.process.stdin.write(f"ADVANCE {worker.key} {end} {controller.cap or 0}\n".encode("ascii"))
            worker.process.stdin.flush()
            worker.receive("POINT "+str(index))
            worker.recheck()
            file=worker.folder/f"point-{index}.mph"
            if file.resolve(strict=True)!=file or not file.stat().st_size or file.stat().st_nlink!=1:
                raise ValueError("invalid transient checkpoint")
            stamp=_hash(file)
            now=time.perf_counter()
            rate=(end-current)/(now-start)
            receipt=dict(index=index,reopened_s=end,prior_s=current,checkpoint=file.name,
                         sha256=stamp,operation=plan["operation_id"],recipe=plan["case_sha256"],
                         contract=digest(c),deadline_ns=deadline,segment_wall_s=now-start,
                         remaining_s=(deadline-time.time_ns())/1e9,eta_s=(c["target_s"]-end)/rate,
                         source="verified_copy" if index>1 and c.get("resume_from_point") else "live")
            if "phase" in c:
                receipt.update(source="verified_copy",parent_sha256=c["phase"]["sha256"],
                               study="recipe" if index==1 else f"p2sPhase{index}")
            receipt["next_action"]=("FINAL_READBACK" if end==c["target_s"] else
                "SAVE_AND_DIAGNOSE" if monitor.risk or receipt["eta_s"]>receipt["remaining_s"] else "CONTINUE")
            if receipt["next_action"]=="SAVE_AND_DIAGNOSE":
                receipt["axes"]=[x for k in c["physics"] for x in AXES[k]]
            obs=controller.observe(worker.folder/"progress.log")
            receipt["numerical"]=controller.decide(obs,receipt)
            if "phase" in c or "in_segment" in c:
                trial=worker.folder/f"correction-{index}.log"
                if trial.exists():
                    evidence=trial.read_text(encoding="ascii").splitlines()
                    if len(evidence)!=2 or evidence[1]!="REACHED_TARGET":
                        raise ValueError("incomplete recovery")
                    receipt["in_segment"]=dict(decision="REACHED_TARGET",trial=evidence[0],
                                                 sha256=_hash(trial))
            if receipt["numerical"]["decision"]=="REDUCE_BDF_CAP":
                receipt["prediction"]="Lower Tfail per physical second on the next segment, else revert"
            publish(worker.folder/f"point-{index}.json",receipt)
            current=end
        worker.receive("RETURNED")
        worker.phase="returned"
        return receipt
    finally:
        done.set()
        watcher.join()


def check_final(row,folder):
    from .science_workflow import digest
    plan=json.loads((folder/"plan.json").read_bytes())
    if "transient" not in plan or row.get("time_contract")!=digest(plan["transient"]):
        raise ValueError("time contract changed")
    c=contract(plan)
    item=row["returned"]["transient"]
    native=Path(row["ready"]["folder"])
    index=item["index"]
    if (native.parent!=folder or native.resolve()!=native or type(index)!=int or index<1
            or item["reopened_s"]!=c["target_s"] or item["deadline_ns"]!=row["deadline_ns"]
            or item["operation"]!=row["operation_id"] or item["recipe"]!=row["input_sha256"]
            or item["contract"]!=digest(c) or item["checkpoint"]!=f"point-{index}.mph"
            or json.loads((native/f"point-{index}.json").read_bytes())!=item
            or _hash(native/item["checkpoint"])!=item["sha256"]):
        raise ValueError("unverified transient result")
    row["transient"]=item


def latest_point(row,c):
    """Partial results are diagnostic only, never a restart token or a paper score."""
    from .science_workflow import digest
    try:
        root=Path(row["folder"])
        native=Path(row["ready"]["folder"])
        if native.resolve()!=native or native.parent!=root or row["time_contract"]!=digest(c):
            return None
        last=None
        for path in native.glob("point-*.json"):
            try:
                if path.resolve()!=path:
                    continue
                item=json.loads(path.read_bytes())
                n=item["index"]
                if (type(n)!=int or n<1 or path.name!=f"point-{n}.json"
                        or item["checkpoint"]!=f"point-{n}.mph"
                        or item["operation"]!=row["operation_id"] or item["contract"]!=digest(c)
                        or item["recipe"]!=row["input_sha256"] or item["deadline_ns"]!=row["deadline_ns"]
                        or not 0<item["reopened_s"]<=c["target_s"]
                        or last and n<=last["index"]):
                    continue
                file=native/item["checkpoint"]
                if file.resolve()==file and file.stat().st_nlink==1 and _hash(file)==item["sha256"]:
                    last=dict(item,status="DIAGNOSTIC_ONLY",file=str(file))
            except (OSError,ValueError,TypeError,KeyError):
                continue
        return last
    except (OSError,ValueError,TypeError,KeyError):
        return None

"""Numerical decisions only. No physical inputs, score, process, clock or launch authority."""
from hashlib import sha256
import json
import math
import re


def require(ok,message):
    if not ok:
        raise ValueError(message)


def positive(x):
    return type(x) in (float,int) and math.isfinite(x) and x>0


def settings(c):
    return {k:c.get(k) for k in ("method","mode","internal_s","initial_s","order","strict","output_s")}


def digest(data):
    return sha256(json.dumps(data,sort_keys=True,separators=(",",":"),allow_nan=False).encode()).hexdigest()


def export(plan,match):
    """Convert a local history match to a path-free numerical precedent."""
    require(match.get("source")=="local_reopened" and match.get("settings"),"local verified record required")
    c=plan["transient"]
    body=dict(schema="numerical-v1",paper_sha256=digest(plan["paper"].strip().casefold()),solver=plan["solver"],version=plan["version"],
              context=c["context"],physics=sorted(c["physics"]),settings=match["settings"],
              achieved_s=match["achieved_s"],receipt=match["receipt"],mph=match["mph"])
    return dict(body=body,sha256=digest(body))


def imported(plan):
    c=plan["transient"]
    if "experience" not in c:
        return None
    packet=c["experience"]
    b=packet["body"]
    require(set(packet)=={"body","sha256"} and set(b)=={"schema","solver","version","context","paper_sha256",
            "physics","settings","achieved_s","receipt","mph"} and b["schema"]=="numerical-v1"
            and digest(b)==packet["sha256"]==c.get("source_packet_sha256")
            and all(re.fullmatch("[a-f0-9]{64}",b[k]) for k in ("receipt","mph"))
            and b["paper_sha256"]==digest(plan["paper"].strip().casefold())
            and b["context"]==c["context"] and sorted(c["physics"])==b["physics"]
            and b["solver"]==plan["solver"] and b["version"]==plan.get("version")
            and positive(b["achieved_s"]) and settings(c)==b["settings"],
            "foreign or changed numerical precedent")
    return dict(source="portable_hint",achieved_s=b["achieved_s"],receipt=b["receipt"],
                settings=b["settings"],packet=packet["sha256"])


def reuse(plan,packet,expected):
    """Produce a candidate before selection. Paper or target settings are never overwritten."""
    from copy import deepcopy
    from .transient import contract
    require(expected==digest(packet["body"])==packet["sha256"],"packet digest mismatch")
    draft=deepcopy(plan)
    c=draft["transient"]
    require("experience" not in c and "source_packet_sha256" not in c,"existing history binding")
    for k,v in packet["body"]["settings"].items():
        require(k in settings(c),"unexpected numerical property")
        if k not in c and (v is not None or k=="internal_s"):
            c[k]=v
    c.update(experience=deepcopy(packet),source_packet_sha256=expected)
    contract(draft)
    return draft


def validate(plan):
    c=plan["transient"]
    require(type(c.get("strict",False)) is bool and (not c.get("strict") or c["mode"] in ("maximum","auto")),
            "strict output landing needs adaptive BDF")
    require(type(c.get("order",1)) is int and 1<=c.get("order",1)<=5,"invalid BDF order")
    if "initial_s" in c:
        require(c["mode"]!="manual" and positive(c["initial_s"]) and (c["internal_s"] is None or c["initial_s"]<=c["internal_s"]),
                "invalid initial step")
    if "restart_consistent" in c:
        require(c["restart_consistent"] in ("on","off","bweuler") and
                isinstance(c.get("restart_basis"),str) and c["restart_basis"].strip(),
                "justify restart initialization for this physics")
    if "correction" in c:
        p=c["correction"]
        require(c["mode"]=="maximum" and set(p)=={"min_s","tfail","basis"}
                and positive(p["min_s"]) and c.get("initial_s",0)<=p["min_s"]<c["internal_s"]
                and type(p["tfail"]) is int and p["tfail"]>0
                and isinstance(p["basis"],str) and p["basis"].strip(),
                "invalid numerical correction scope")
    imported(plan)


def wire(c):
    return " ".join(map(str,(c["mode"],c["internal_s"] or 0,c["output_s"],c["target_s"],
        "restore" if c.get("resume_from_point") else "live",c.get("restart_consistent","default"),
        c.get("order",0),c.get("initial_s",0),int(c.get("strict",False)),
        c.get("correction",{}).get("min_s",c["internal_s"] or 0))))


class Controller:
    def __init__(self,c):
        self.c=c
        self.cap=c["internal_s"]
        self.trial=None
        self.rejected=set()
        self.offset=0

    def observe(self,path):
        """Read new complete native rows only. No interpolation of sparse counters."""
        rows=[]
        if not path.is_file():
            return None
        with path.open("rb") as f:
            f.seek(self.offset)
            header=None
            for line in f:
                if not line.endswith(b"\n"):
                    break
                self.offset+=len(line)
                parts=line.lower().split()
                if parts[:3]==[b"step",b"time",b"stepsize"]:
                    header=parts
                    rows=[]
                if not header or b"tfail" not in header or not parts or not parts[0].isdigit():
                    continue
                if b"out" in parts:
                    parts.remove(b"out")
                try:
                    h=float(parts[2])
                    n=int(parts[header.index(b"tfail")])
                    count=int(parts[0])
                    if positive(h) and count>0 and n>=0:
                        rows.append((count,n,h))
                except (IndexError,ValueError):
                    continue
        if not rows:
            return None
        return dict(steps=rows[-1][0],tfail=rows[-1][1],observed_max_s=max(r[2] for r in rows))

    def decide(self,obs,point):
        used=self.cap
        reason="HOLD"
        policy=self.c.get("correction")
        span=point["reopened_s"]-point["prior_s"]
        if self.trial:
            prior,baseline=self.trial
            # Normalized solver failures are diagnostic and are not a rejected-step fraction.
            if obs and obs["tfail"]/span<baseline and point["eta_s"]<=point["remaining_s"]:
                reason="KEEP_NUMERICAL"
            else:
                self.rejected.add(used)
                self.cap=prior
                reason="REVERT_NUMERICAL"
            self.trial=None
        elif policy and obs and obs["tfail"]>=policy["tfail"] and point["eta_s"]>0:
            proposal=max(policy["min_s"],used/2)
            if proposal<used and proposal not in self.rejected:
                if point["remaining_s"]>point["eta_s"]*(used/proposal):
                    self.trial=used,obs["tfail"]/span
                    self.cap=proposal
                    reason="REDUCE_BDF_CAP"
                else:
                    reason="INSUFFICIENT_FORECAST_MARGIN"
        return dict(applied_s=used,next_s=self.cap,decision=reason,observed=obs,
                    basis=policy["basis"] if policy else None)

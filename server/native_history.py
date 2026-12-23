"""Evidence-only continuation of direct Java runs. No grant, solver or ledger writes."""
import csv
from decimal import Decimal
import hashlib
import io
import json
import math
from pathlib import Path
import socket
import time

from .fyp_legacy import direct, require, sha


def rows(text):
    return list(csv.DictReader(io.StringIO(text)))


def close(x,y):
    require(math.isfinite(x) and math.isclose(x,float(y),rel_tol=1e-7,abs_tol=1e-12),
            f"readback mismatch: {x} vs {y}")


def score(actual,ref):
    require(math.isfinite(ref) and ref>0 and math.isfinite(actual),"positive frozen reference required")
    return dict(actual=actual,reference=ref,error=abs(actual-ref)/ref,
                distance_to_15pct_band=max(0.,abs(actual-ref)-.15*ref))


def thermal(raw,row,ref):
    ports={}
    cuts={}
    for line in raw.splitlines():
        if line.startswith(("INT inlet ","INT outlet ")) and "[J/(kg*K)]" in line:
            _,port,expr,value=line.split()
            require(port not in ports and "(u*nx+v*ny+w*nz)" in expr,"invalid outer port")
            ports[port]=float(value)
        if line.startswith("CUT,"):
            _,name,section,index,flow,heat=line.split(",")
            require(name==row["id"],"wrong section identity")
            cells=cuts.setdefault(section,{})
            require(index not in cells,"duplicate section")
            cells[index]=(float(flow),float(heat))
    q=ports["outlet"]+ports["inlet"]
    close(q,row["Q"])
    close(ref,row["ref"])
    sections={}
    for key,values in cuts.items():
        flow,heat=zip(*values.values())
        sections[key]=dict(flow_ml_min=sum(flow),heat_W=sum(heat))
    diagnosis=dict(sections=sections)
    if set(sections)=={"0","1"}:
        rise=sections["1"]["heat_W"]-sections["0"]["heat_W"]
        diagnosis.update(internal_rise_W=rise,outside_sections_W=q-rise)
    return {"net_W":score(q,ref)},diagnosis


def common_loss(attempts):
    """Intersect open tolerances, without applying a correction or picking a fit."""
    require(len(attempts)>=2 and all(not a["failed_solve"] for a in attempts),
            "need comparable successful runs")
    limits={}
    for attempt in attempts:
        m=attempt["scores"]["net_W"]
        q,r=Decimal(str(m["actual"])),Decimal(str(m["reference"]))
        limits[attempt["id"]]=(q-Decimal("1.15")*r,q-Decimal("0.85")*r)
    def interval(bounds):
        lower=max(bounds,key=lambda k:bounds[k][0])
        upper=min(bounds,key=lambda k:bounds[k][1])
        lo,hi=bounds[lower][0],bounds[upper][1]
        return dict(lower_open=float(lo),upper_open=float(hi),lower_case=lower,upper_case=upper,
                    ruled_out=max(lo,0)>=hi)
    test=dict(ids=list(limits),uniform_loss_W=interval(limits))
    outside={a["id"]:a["diagnosis"].get("outside_sections_W") for a in attempts}
    if all(v is not None and v>0 for v in outside.values()):
        relative={k:tuple(x/Decimal(str(outside[k])) for x in pair) for k,pair in limits.items()}
        test["uniform_outside_fraction"]=interval(relative)
        if test["uniform_outside_fraction"]["lower_open"]>=1:
            test["uniform_outside_fraction"]["ruled_out"]=True
    return test


def channel(raw,row,params):
    data={}
    for line in raw.splitlines():
        key,sep,value=line.partition("=")
        if sep and key in ("height","length","qin","qout","pin","pout","wall","tu","volu",
                            "Tw","Tb","dp","Nu","f","Re","pu3","pu7",
                            "MaxLine3","MinLine3","MaxLine7","MinLine7"):
            if key in data:
                close(data[key],value)
            data[key]=float(value)
    h,L=data["height"],data["length"]
    close(h,params["height_m"])
    close(L,params["length_m"])
    u=data["qin"]/h
    dp=(data["pin"]-data["pout"])/h
    tw,tb=data["wall"]/L,data["tu"]/data["volu"]
    reynolds=params["rho"]*u*2*h/params["mu"]
    f=dp*4*h/(L*params["rho"]*u*u)
    nu=params["flux"]*2*h/(params["k"]*(tw-tb))
    for key,value in dict(Tw=tw,Tb=tb,dp=dp,Re=reynolds,f=f,Nu=nu).items():
        close(value,data[key])
    for key,value in dict(Darcy=f,Nu=nu,dp=dp,Re=reynolds).items():
        close(value,row[key])
    alt=data["pu3"]/data["qin"]-data["pu7"]/data["qout"]
    target=params["Darcy"]*L*params["rho"]*u*u/(4*h)
    diag=dict(Re=reynolds,mean_dp_Pa=dp,flow_weighted_dp_diagnostic_Pa=alt,
              required_mean_dp_Pa=target,wall_K=tw,bulk_K=tb)
    if all(k in data for k in ("MaxLine3","MinLine3","MaxLine7","MinLine7")):
        for index,key in (("3","pin"),("7","pout")):
            require(data["MinLine"+index]<=data[key]/h<=data["MaxLine"+index],
                    "mean outside observed pressure range")
        low=data["MinLine3"]-data["MaxLine7"]
        high=data["MaxLine3"]-data["MinLine7"]
        diag["same_section_nonnegative_weights"]=dict(observed_bounds_Pa=[low,high],
            required_open_band_Pa=[.85*target,1.15*target],
            ruled_out=high<=.85*target or low>=1.15*target)
    return dict(Darcy=score(f,params["Darcy"]),Nu=score(nu,params["Nu"])),diag


def ns(value):
    require(type(value) in (Decimal,int) and value>0,"missing original timestamp")
    return int(value*10**9)


def events(lines,pid,model,now):
    seq=[json.loads(line,parse_float=Decimal) for line in lines.splitlines() if line.strip()]
    require(len(seq)>=4 and len(seq)%2==0,"incomplete journal")
    records=[]
    end=0
    for launch,exit_row in zip(seq[::2],seq[1::2]):
        start=ns(launch["time"])
        finish=ns(exit_row["time"])
        deadline=ns(launch["deadline"])
        require(end<=start<finish<=now and finish<=deadline and
                type(exit_row["active"]) is int and exit_row["active"]==0 and
                type(exit_row["exit"]) is int,"unverified terminal or residual")
        require(launch["mode"]==("read" if records else "solve") and
                type(launch["pid"]) is int and launch["pid"]>0 and
                launch["pid"] not in [r["pid"] for r in records],"wrong phase or PID")
        cmd=launch["cmd"]
        require(isinstance(cmd,list) and Path(cmd[0]).name.lower()=="java.exe","unexpected launcher")
        folder=Path(cmd[cmd.index("-cp")+1].split(";")[0])
        if not records:
            require(launch["pid"]==pid and folder==model.parent,"wrong solve binding")
        else:
            require(deadline==records[0]["deadline_ns"],"changed read deadline")
        records.append(dict(mode=launch["mode"],pid=launch["pid"],start_ns=start,end_ns=finish,
                            deadline_ns=deadline,exit=exit_row["exit"],active=exit_row["active"]))
        end=finish
    require(records[-1]["exit"]==0,"read failed")
    return records


def audit(profile,pin):
    require(sha(direct(profile))==pin,"changed history profile")
    cfg=json.loads(profile.read_bytes())
    require(cfg["schema"]=="direct-java-history-v1" and cfg["host"]==socket.gethostname()
            and cfg["paper"].strip() and cfg["cases"],"unbound source")
    root=Path(cfg["root"])
    require(root.is_absolute() and root.resolve(strict=True)==root,"wrong evidence root")
    used={}
    def read(name):
        path=direct(root/name)
        require(path.parent==root and path.name==name,"indirect evidence")
        raw=path.read_bytes()
        stamp=hashlib.sha256(raw).hexdigest()
        require(stamp==cfg["sources"][name],f"changed evidence: {name}")
        used[name]=stamp
        return raw.decode("utf-8-sig",errors="replace")
    table=rows(read(cfg["index"]))
    require(table and len(table)==len({r["id"] for r in table}),"empty or duplicate rows")
    require(set(cfg["cases"])=={r["id"] for r in table},"partial selection")
    source=read(cfg["reference"])
    for filename in cfg.get("launch_sources",[]):
        read(filename)  # pin the host wrapper as evidence, never execute it
    clocks=cfg["clocks"]
    require(set(clocks)=={s["case_id"] for s in cfg["cases"].values()},"missing original clocks")
    thermal_mode=cfg["kind"]=="outer-port"
    require(thermal_mode or cfg["kind"]=="parallel-plate","unknown diagnostic")
    now=time.time_ns()
    groups={}
    assets=set()
    for row in table:
        name=row["id"]
        spec=cfg["cases"][name]
        case=spec["case_id"]
        require(case.strip() and name==Path(name).name,"invalid identity")
        model=direct(Path(row["path" if thermal_mode else "model"]))
        require(model.suffix.lower()==".mph" and model not in assets and sha(model)==row["sha256"],
                f"changed or duplicate model: {name}")
        assets.add(model)
        raw=read(spec["readback"])
        journal="\n".join(read(n) for n in spec["journals"])
        log=events(journal,int(row["pid"]),model,now)
        if thermal_mode:
            require(name.startswith(case+"-") and model.stem==name and
                    int(row["read_pid"])==log[-1]["pid"],"wrong thermal case")
            starts=[json.loads(line) for line in journal.splitlines() if line.strip()][::2]
            require(all(e["cmd"][-2:]==[name,e["mode"]] for e in starts),"wrong model command")
            ref=json.loads(source)[case]
            scores,diagnosis=thermal(raw,row,ref)
            if "solve_log" in spec:
                previous=spec.get("failed_readbacks",[])
                require(len(previous)==len(log)-2 and all(e["exit"]!=0 for e in log[1:-1]),
                        "unbound read retries")
                for failed in previous:
                    require(failed!=spec["readback"] and "DONE" not in read(failed),"ambiguous prior read")
                native=read(spec["solve_log"])
                require("SAVED" in native and "DONE" in native and "DONE" in raw,"missing save/read marker")
                original,_=thermal(native,row,ref)
                close(original["net_W"]["actual"],scores["net_W"]["actual"])
                diagnosis["solve_read_delta_W"]=scores["net_W"]["actual"]-original["net_W"]["actual"]
            header=raw.splitlines()[0].split()
            if "PID" in header:
                diagnosis["reader_log_pid"]=int(header[header.index("PID")+1])
                diagnosis["same_as_job_pid"]=diagnosis["reader_log_pid"]==log[-1]["pid"]
        else:
            require(int(row["exit"])==log[0]["exit"] and
                    model.as_posix() in read(spec["reader_source"]),"wrong channel binding")
            require(all(q and q in source for q in cfg["reference_quotes"]) and cfg["reference_quotes"],
                    "frozen source changed")
            scores,diagnosis=channel(raw,row,cfg["parameters"])
            alternate=diagnosis["flow_weighted_dp_diagnostic_Pa"]
            diagnosis["weighted_shift_Pa"]=alternate-diagnosis["mean_dp_Pa"]
            diagnosis["required_shift_Pa"]=diagnosis["required_mean_dp_Pa"]-diagnosis["mean_dp_Pa"]
        deadline=log[0]["deadline_ns"]
        clock=clocks[case]
        path=direct(Path(clock["path"]))
        require(path.parent==model.parent.parent and path.suffix==".clock","unbound clock file")
        stamp=path.read_bytes()
        require(hashlib.sha256(stamp).hexdigest()==clock["sha256"],"changed clock file")
        original=ns(Decimal(stamp.decode("ascii").strip()))
        require(original+14400*10**9==deadline and original<=log[0]["start_ns"],
                "journal and original clock disagree")
        group=groups.setdefault(case,dict(original_clock_ns=original,clock_sha256=clock["sha256"],
                                          deadline_ns=deadline,attempts=[]))
        require(group["deadline_ns"]==deadline,"changed original clock")
        group["attempts"].append(dict(id=name,model_sha256=row["sha256"],events=log,
            failed_solve=log[0]["exit"]!=0,scores=scores,diagnosis=diagnosis))
    for group in groups.values():
        attempts=group["attempts"]
        attempts.sort(key=lambda a:a["events"][0]["start_ns"])
        end=group["deadline_ns"]
        start=attempts[0]["events"][0]["start_ns"]
        require(0<end-start<=14400*10**9 and all(a["events"][-1]["end_ns"]<=b["events"][0]["start_ns"]
                for a,b in zip(attempts,attempts[1:])),"overlap or invalid clock")
        group.update(first_observed_launch_ns=start,clock_state="EXPIRED" if now>=end else "HOLD_RECONCILE")
        group["response"]=[dict(previous=a["id"],current=b["id"],
            delta={k:b["scores"][k]["actual"]-v["actual"] for k,v in a["scores"].items()},
            includes_failed_solve=a["failed_solve"] or b["failed_solve"]) for a,b in zip(attempts,attempts[1:])]
        if thermal_mode:
            for attempt in attempts:
                d=attempt["diagnosis"]
                if "outside_sections_W" in d:
                    m=attempt["scores"]["net_W"]
                    d["excess_W"]=m["actual"]-m["reference"]
                    d["outside_heat_fraction_needed"]=d["excess_W"]/d["outside_sections_W"] if d["outside_sections_W"] else None
            group["next_check"]="Check port contact lengths, thermal boundaries and integration planes against the source. Keep outer-port scoring."
        else:
            group["next_check"]="Compare frozen line pressure with the original pressure extraction and length. Never substitute extrema."
    tests=[]
    for ids in cfg.get("comparable_heat_sets",[]):
        require(thermal_mode and len({cfg["cases"][i]["case_id"] for i in ids})==len(ids),
                "one exact trial per distinct case required")
        selected=[a for g in groups.values() for a in g["attempts"] if a["id"] in ids]
        require(len(selected)==len(ids),"incomplete comparison")
        tests.append(common_loss(selected))
    require(set(used)==set(cfg["sources"]) and sha(profile)==pin,"unconsumed or changed evidence")
    return dict(state="HISTORY_ANALYZED",paper=cfg["paper"],host=cfg["host"],profile_sha256=pin,
                sources=used,cases=groups,heat_hypotheses=tests,new_submissions=0,release_authorized=False,
                diagnostic_only=True,owner_verified=False,
                scientific_pass=False,case_complete=False,step="REVIEW_FROZEN_RESPONSE")


def archive(profile,pin,output,*,observe=False):
    require(output.suffix==".json" and output.parent==profile.parent and output!=profile,
            "receipt must be a separate JSON next to the history profile")
    result=audit(profile,pin)
    require(not profile.parent.is_relative_to(Path(json.loads(profile.read_bytes())["root"])),
            "keep history profiles outside source evidence")
    raw=json.dumps(result,ensure_ascii=False,allow_nan=False,indent=2).encode()
    if observe or output.exists():
        require(direct(output).read_bytes()==raw,"different history receipt")
    else:
        with output.open("xb") as stream:
            stream.write(raw)
    return result

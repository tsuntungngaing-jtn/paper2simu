"""Fresh Fluent setup only. No solve, no implicit method changes or TUI fallback."""
import math

PROFILES={"23.1":("23.1.0","0.37.0"),"23.1.0":("23.1.0","0.37.0"),"24.2":("24.2","0.43.0"),"25.2":("25.2","0.40.1")}
ALIASES={"23.1.0":{"23.1","23.1.0","2023 R1","2023R1"},"24.2":{"24.2","24.2.0","2024 R2","2024R2"},"25.2":{"25.2","25.2.0","2025 R2","2025R2"}}

def release(observed):
    label=str(observed)
    exact={"Ansys Fluent 2023 R1":"23.1.0","Ansys Fluent 2024 R2":"24.2.0","Ansys Fluent 2025 R2":"25.2.0"}.get(label)
    if exact and getattr(observed,"value",None)==exact:
        return exact
    return label


def require(ok,reason):
    if not ok: raise ValueError("HOLD_URF "+reason)

def validate(cfg):
    spec=cfg["urf"]
    require(cfg["solver"]=="fluent" and cfg["solve"] is False and "compare" not in cfg,"build only")
    require(cfg["version"] in PROFILES and set(spec)=={"node","values","basis"},"profile")
    require(spec["node"] in ("under_relaxation","relaxation_factor") and
            isinstance(spec["basis"],str) and spec["basis"].strip(),"explicit node and basis")
    values=spec["values"]
    require(isinstance(values,dict) and values and all(isinstance(k,str) and k.strip() and
            type(v) in (int,float) and math.isfinite(v) and 0<v<=1 for k,v in values.items()),"values")
    return spec

def zero(session):
    n=session.rp_vars("iteration")
    require(type(n) is int and n==0,"missing or nonzero iteration counter")
    return n

def apply(session,cfg,api,update):
    log=dict(state="HOLD_URF",writes=[],requested=cfg["urf"],api=api)
    try:
        spec=validate(cfg)
        version,pin=PROFILES[cfg["version"]]
        log["observed"]=release(session.get_fluent_version())
        require(api==pin and log["observed"] in ALIASES[version],"API or solver mismatch")
        log["before"]=zero(session)
        controls=session.settings.solution.controls
        log["active"]=list(controls.get_active_child_names())
        require(spec["node"] in log["active"],"inactive node")
        group=getattr(controls,spec["node"])
        log["available"]=list(group.get_object_names())
        require(set(spec["values"])<=set(log["available"]),"inactive equation")
        nodes={k:group[k] for k in spec["values"]}
        require(all(n.is_active() is True for n in nodes.values()),"inactive child")
        log["original"]={k:n.get_state() for k,n in nodes.items()}
        for k,n in nodes.items():
            log["attempt"]=k
            n.set_state(spec["values"][k])
            log["writes"].append(k)
        log["readback"]={k:n.get_state() for k,n in nodes.items()}
        log["after"]=zero(session)
        check(cfg,log)
        log["state"]="MEASURED_ZERO"
        update("URF_VERIFIED",urf=log)
    except Exception as exc:
        log.update(state="HOLD_URF",error=str(exc),discard_session=True)
        update("HOLD_URF",urf=log)
        raise

def check(cfg,log):
    spec=validate(cfg)
    ver,pin=PROFILES[cfg["version"]]
    require(log["requested"]==spec and log["api"]==pin and log["observed"] in ALIASES[ver],"binding")
    require(all(type(log[k]) is int and log[k]==0 for k in ("before","after")),"counter")
    require(spec["node"] in log["active"] and set(spec["values"])<=set(log["available"]) and
        len(log["writes"])==len(spec["values"]) and set(log["readback"])==set(spec["values"])==set(log["writes"]) and
        all(type(log["readback"][k]) in (int,float) and math.isclose(log["readback"][k],v,rel_tol=1e-8)
            for k,v in spec["values"].items()),"readback mismatch")

def verify_loaded(session,plan,api):
    """Fresh solve worker, before initialization and release. Never repair on read."""
    if "urf" not in plan:return {}
    cfg=dict(version=plan["version"],solver="fluent",solve=False,urf=plan["urf"])
    spec=validate(cfg)
    ver,pin=PROFILES[cfg["version"]]
    require(api==pin and release(session.get_fluent_version()) in ALIASES[ver],"loaded version")
    before=zero(session)
    controls=session.settings.solution.controls
    require(spec["node"] in controls.get_active_child_names(),"loaded node inactive")
    group=getattr(controls,spec["node"])
    require(set(spec["values"])<=set(group.get_object_names()),"loaded equation inactive")
    states={}
    for name,value in spec["values"].items():
        n=group[name]
        require(n.is_active() is True,"loaded child inactive")
        states[name]=n.get_state()
        require(type(states[name]) in (float,int) and math.isclose(states[name],value,rel_tol=1e-8),"saved URF mismatch")
    return dict(urf_loaded=dict(api=api,node=spec["node"],values=states,before=before,after=zero(session)))

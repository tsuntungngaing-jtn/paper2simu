"""Typed late-bound physical experiments. Never evaluate researcher code or expression text."""
import hashlib
import math
import re

from . import channel_revision, revision_assets, science_workflow as wf

VERSION = "physics-discovery-v1"
# No mesh, geometry, operating point, solver, postprocessing or selection slots.
FLUENT = {"water.cp":"J/(kg K)", "water.k":"W/(m K)", "water.rho":"kg/m3",
          "water.mu":"Pa s", "silicon.cp":"J/(kg K)", "silicon.k":"W/(m K)",
          "silicon.rho":"kg/m3", "bottom_w_m2":"W/m2"}
MATERIAL = {"thermalconductivity":"W/(m*K)", "heatcapacity":"J/(kg*K)",
            "density":"kg/m^3", "dynamicviscosity":"Pa*s"}
NUMBER = r"[+-]?(?:\d+\.?\d*|\.\d+)(?:[Ee][+-]?\d+)?"
# Only whole direct literal setters. No interpolation of names from an answer.
SETTER = re.compile(
    r'(?m)^[ \t]*model\.component\("(?P<component>\w+)"\)\.'
    r'(?P<node>material\("\w+"\)\.propertyGroup\("def"\)|physics\("\w+"\)\.feature\("\w+"\))'
    r'\.set\("(?P<prop>\w+)",\s*"(?P<literal>(?P<number>'+NUMBER+r')\[(?P<unit>[^"\]\r\n]+)\])"\);[ \t]*\r?$')


def inventory(root, doc, report, plan, base, locked):
    """Read the submitted asset, not a new template supplied by the agent."""
    slots = {}
    if plan["solver"]=="comsol":
        raw = (root/plan["recipe"]).read_bytes()
        if hashlib.sha256(raw).hexdigest()!=base["input_sha256"]:
            raise ValueError("changed original recipe")
        text=raw.decode("utf8")
        if '"""' in text:
            return {}
        for m in SETTER.finditer(text):
            if text.rfind("/*",0,m.start())>text.rfind("*/",0,m.start()):
                continue
            node=m["node"]
            prop=m["prop"]
            boundary=node.startswith("physics")
            expected={"q0_input":"W/m^2"}.get(prop) if boundary else MATERIAL.get(prop)
            if expected!=m["unit"] or not math.isfinite(float(m["number"])):
                continue
            group=".".join([m["component"],*re.findall(r'"(\w+)"',node)])
            name=group+"."+prop
            if name in slots:
                raise ValueError("ambiguous native setter")
            slots[name]=dict(group=group,unit=expected,value=float(m["number"]),
                domain="thermal" if boundary else "material", span=list(m.span("literal")),
                native=m[0].strip())
    elif doc.get("template_type")=="channel" and "construction" not in doc:
        folder=(root/plan["case"]).parent
        model=wf.read(folder/"input.json")["model"]
        template=wf.read(root/doc["template"])
        for name,unit in FLUENT.items():
            value,original=model,template
            for key in name.split("."):
                value,original=value[key],original[key]
            if type(original) not in (int,float) or original!=value:
                continue
            slots[name]=dict(group=name.split(".")[0],unit=unit,value=value,
                domain="material" if "." in name else "thermal")
    fixed=set(doc["improvement"].get("fixed_fields",[])) | set(locked)
    fixed.update(doc.get("physics",{}))
    declared=set(doc.get("inputs",{}))
    def blocked(name,group,excluded):
        return bool({name,group,name.split(".")[-1]} & excluded)
    slots={k:v for k,v in slots.items() if not blocked(k,v["group"],fixed|declared)}
    for name,spec in report["binding"]["adjustable"].items():
        group=name.split(".")[0]
        if spec["unit"]=="category" or blocked(name,group,fixed):
            continue
        if plan["solver"]=="fluent" and name not in FLUENT and name not in channel_revision.UNITS:
            continue
        domain=doc["inputs"][name].get("domain","thermal" if name=="bottom_w_m2" else "material")
        if domain not in ("flow","material","thermal","geometry"):
            continue
        slots[name]=dict(group=group,domain=domain,registered=True,
                         unit=spec["unit"],value=spec["value"],bounds=spec["bounds"])
    return slots


def positive(x):
    return type(x) in (float,int) and math.isfinite(x) and x>0


def law(kind, literal, terms):
    """Closed templates, COMSOL SI expressions. Preserve imposed supply and original surface."""
    if kind=="convection":
        return f'({literal})-({terms["h"]}[W/(m^2*K)])*(T-{terms["ambient"]}[K])'
    if kind=="radiation":
        return f'({literal})-({terms["emissivity"]})*sigma_const*(T^4-({terms["ambient"]}[K])^4)'
    if kind=="arrhenius":
        return f'({literal})*exp({terms["beta"]}[K]*(1/T-1/({terms["reference"]}[K])))'
    raise ValueError("unsupported constitutive law")


def validate_change(trial, slots, anchor):
    kind=trial["kind"]
    edits=trial["changes"]
    keys=[e["field"] for e in edits]
    if (not keys or len(keys)!=len(set(keys)) or not set(keys)<=slots.keys()
            or any(set(e)!={"field","unit","value"} or not positive(e["value"]) for e in edits)):
        raise ValueError("unbound or duplicate physical variable")
    params=trial["parameters"]
    if any(set(t)!={"name","value"} or not positive(t["value"]) for t in params):
        raise ValueError("invalid law parameter")
    terms={t["name"]:t["value"] for t in params}
    required={"convection":{"h","ambient"},"radiation":{"emissivity","ambient"},
              "arrhenius":{"beta","reference"},"profile":set(),"boundary":set(),"scalar":set()}
    if kind not in required or len(terms)!=len(params) or set(terms)!=required[kind]:
        raise ValueError("invalid typed mechanism")
    if terms.get("emissivity",1)>1:
        raise ValueError("invalid emissivity")
    if kind=="profile":
        if len(keys)<2 or len({slots[k]["group"] for k in keys})!=1:
            raise ValueError("one material record required")
    elif len(keys)!=1:
        raise ValueError("one physical mechanism per experiment")
    state=dict(anchor)
    for e in edits:
        k=e["field"]
        slot=slots[k]
        if "bounds" in slot and not slot["bounds"][0]<=e["value"]<=slot["bounds"][1]:
            raise ValueError("outside original range")
        if kind=="profile" and slot["domain"]!="material":
            raise ValueError("non-material field in profile")
        if slot["unit"]!=e["unit"]:
            raise ValueError("unit mismatch")
        if (kind in ("boundary","convection","radiation")) != (slot["domain"]=="thermal"):
            raise ValueError("mechanism and slot differ")
        if terms:
            if ("span" not in slot or e["value"]!=slot["value"] or k in anchor
                    or kind=="arrhenius" and not k.endswith(".dynamicviscosity")):
                raise ValueError("unsupported, overlapping or changed law anchor")
            state[k]=dict(kind=kind,terms=terms)
        else:
            if isinstance(anchor.get(k),dict):
                raise ValueError("cannot silently remove a law")
            if e["value"]==slot["value"]:
                state.pop(k,None)
            else:
                state[k]=e["value"]
    if state==anchor:
        raise ValueError("unchanged experiment")
    return state


def retained_mesh(root,doc,plan,base,best):
    from . import channel, local_cases
    stamp=best.get("trial_plan",{}).get("mesh_asset",best["asset"])
    if stamp==base["input_sha256"]:
        return None
    seed,=[s for s in doc["improvement"]["corrections"] if s["sha256"]==stamp]
    if plan["solver"]!="fluent" or doc.get("template_type")!="channel" or seed["domain"]!="numerics":
        raise ValueError("unsupported retained seed")
    case=root/seed["case"]
    folder=case.parent
    manifest=wf.read(folder/"manifest.json")
    original=wf.read((root/plan["case"]).parent/"input.json")
    candidate=wf.read(folder/"input.json")
    status=wf.read(folder/"status.json")
    cells=candidate["model"]["cells"]
    expected=dict(original,model=dict(original["model"],cells=cells))
    if (case.name!="prepared.cas.h5" or manifest["exit_code"]!=0 or manifest["active_at_close"]!=0
            or manifest["sha256"][case.name]!=stamp or local_cases.fr._hash(case)!=stamp
            or any(local_cases.fr._hash(folder/k)!=manifest["sha256"][k] for k in ("input.json","status.json"))
            or candidate!=expected or status["phase"]!="COMPLETE" or status["solve_requested"] is not False
            or status["derived"]!=channel.compile_case(expected["model"])):
        raise ValueError("unverified retained mesh")
    return cells


def rebuild(root,folder,doc,report,plan,base,point,contract,note,build):
    slots=inventory(root,doc,report,plan,base,note["locked"])
    if wf.digest(slots)!=note["slots_sha256"]:
        raise ValueError("changed physical bindings")
    experiment=note["trial_plan"]
    state=validate_change(experiment,slots,note["parent_state"])
    if state!=experiment["state"] or point!=note["point"]:
        raise ValueError("changed experiment")
    original={k:v["value"] for k,v in report["binding"]["adjustable"].items()}
    if plan["solver"]=="comsol" and doc.get("controls"):
        from .implementation_controls import initial
        controls=initial(doc)
        if controls.keys() & slots.keys() or any(point[k]!=note["anchor"][k] for k in controls):
            raise ValueError("discovery cannot alter implementation controls")
        original.update(controls)
    if point!={**note["anchor"],**{k:state.get(k,s["value"]) for k,s in slots.items()}}:
        raise ValueError("unrelated candidate change")
    fixed={k:point[k] for k in original}
    state={k:v for k,v in state.items() if not slots[k].get("registered")}
    item=dict(origin="NEW_FROM_PAPER",parent_sha256=base["input_sha256"],
              domain=slots[note["field"]]["domain"],source="discovery "+wf.digest(note))
    if plan["solver"]=="comsol":
        raw=(root/plan["recipe"]).read_bytes()
        if hashlib.sha256(raw).hexdigest()!=base["input_sha256"]:
            raise ValueError("recipe changed")
        text=raw.decode("utf8")
        for name in sorted(state,key=lambda k:slots[k]["span"],reverse=True):
            slot=slots[name]
            a,b=slot["span"]
            value=state[name]
            expr=(law(value["kind"],text[a:b],value["terms"]) if isinstance(value,dict)
                  else f'{value}[{slot["unit"]}]')
            text=text[:a]+expr+text[b:]
        data=revision_assets.java_recipe(text.encode(),original,fixed)
        stamp=hashlib.sha256(data).hexdigest()
        path=folder/("repair-"+stamp+".java")
        if build:
            revision_assets.immutable(path,data)
        return dict(item,recipe=str(path),sha256=stamp)
    cfg=channel_revision.candidate(root,doc,report,plan,fixed,physical=state)
    if "mesh_asset" in experiment:
        cells=retained_mesh(root,doc,plan,base,dict(asset=experiment["mesh_asset"]))
        if cells!=experiment["mesh_cells"]:
            raise ValueError("retained mesh changed")
        if cells is not None:
            cfg["model"]["cells"]=cells
    if build:
        result=channel_revision.prepare(root,folder,doc,plan,base,point,cfg,contract)
    else:
        result=channel_revision.recorded(folder,contract,point,base,cfg)
    return dict(item,case=result["case"],sha256=result["sha256"])

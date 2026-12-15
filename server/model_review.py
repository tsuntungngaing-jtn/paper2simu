"""Offline review of declarative model snapshots. Never mutates a solver."""
import argparse
import hashlib
import json
import math
from pathlib import Path

from .scientific_readback import diagnose, number

# A conservative dependency graph, not a plan to execute any of these stages.
NEXT = {
    "geometry": ("selections", "mesh"),
    "selections": ("boundaries", "mesh", "materials", "reports"),
    "materials": ("physics",),
    "physics": ("boundaries", "study"),
    "boundaries": ("solve",),
    "mesh": ("solve",),
    "study": ("solve",),
    "solve": ("reports",),
    "reports": ("comparison",),
    "comparison": (),
}
FAULTS = {
    "NEGATIVE_VOLUME": ("mesh", "Inspect failing cells, interfaces and scale before solver tuning."),
    "BACKFLOW": ("boundaries", "Check outlet placement and physical backflow temperature and phase."),
    "DIVERGENCE": ("solve", "Review mesh, units, properties, pressure convention and initialization."),
    "CFL": ("study", "Check velocity scales, cell lengths and time-step units."),
    "LICENSE": ("session", "Inspect actual license error and owned sessions. Avoid repeated launches."),
    "TUI_ERROR": ("setup", "Locate first failed command, build and interactive prompt before continuing."),
    "UNDEFINED_EXPRESSION": ("reports", "Reopen the saved solution and check dataset, scope and units."),
}


def digest(value):
    raw = json.dumps(value, sort_keys=True, allow_nan=False, separators=(",",":"))
    return hashlib.sha256(raw.encode()).hexdigest()


def snapshot(spec):
    if not isinstance(spec,dict) or spec.get("solver") not in ("fluent","comsol"):
        raise ValueError("expected solver fluent or comsol")
    if type(spec.get("dimension")) is not int or spec["dimension"] not in (2,3):
        raise ValueError("dimension must be 2 or 3")
    allowed = (set(NEXT)-{"solve"}) | {"solver","dimension","parent_revision","diagnostics","fault"}
    unknown = set(spec)-allowed
    if unknown:
        raise ValueError("unrecognized model fields: "+str(sorted(unknown)))
    for k in set(NEXT)-{"solve","boundaries"}:
        if k in spec and not isinstance(spec[k],dict):
            raise ValueError(k+" must be an object")
    if not isinstance(spec.get("boundaries",[]),list):
        raise ValueError("expected boundary list")
    return {k:spec[k] for k in sorted(allowed-{"fault","diagnostics","parent_revision"}) if k in spec}


def fingerprints(model):
    return {k:digest(v) for k,v in model.items()}


def diff(model, previous, parent):
    old = {}
    if previous is not None:
        if isinstance(previous,dict) and "section_hashes" in previous:
            old = previous["section_hashes"]
            if (not isinstance(old,dict) or not {"dimension","solver"}<=old.keys()
                    or set(old)-((set(NEXT)-{"solve"})|{"dimension","solver"})
                    or digest(old)!=previous.get("revision")):
                raise ValueError("invalid previous receipt")
        else:
            old = fingerprints(snapshot(previous))
        if parent != digest(old):
            raise ValueError("REVISION_CONFLICT: re-read the original model snapshot")
    elif parent is not None:
        raise ValueError("previous snapshot required for parent_revision")
    current = fingerprints(model)
    changed = {k for k in set(current)|set(old) if current.get(k)!=old.get(k)}
    affected = set(NEXT) if changed & {"dimension","solver"} else changed.copy()
    pending = list(affected)
    while pending:
        for stage in NEXT[pending.pop()]:
            if stage not in affected:
                affected.add(stage)
                pending.append(stage)
    return sorted(changed), [k for k in NEXT if k in affected]


def label(value):
    return isinstance(value,str) and bool(value.strip()) and value==value.strip()


def check_boundaries(model, issues, loads):
    def error(code, path, **detail):
        issues.append(dict(code=code,path=path,**detail))

    selections = model.get("selections",{})
    occupied, ids = {}, set()
    for i,bc in enumerate(model.get("boundaries",[])):
        path = f"boundaries[{i}]"
        if not isinstance(bc,dict) or not all(label(bc.get(k)) for k in ("id","selection","kind","physics")):
            error("INVALID_BOUNDARY",path)
            continue
        if bc["id"] in ids:
            error("DUPLICATE_ID",path)
            continue
        ids.add(bc["id"])
        name = bc["selection"]
        selected = selections.get(name)
        if not isinstance(selected,dict):
            error("MISSING_SELECTION",path,selection=name)
            continue
        if type(selected.get("dimension")) is not int or selected["dimension"]!=model["dimension"]-1:
            error("BOUNDARY_DIMENSION",path,selection=name)
            continue
        faces = selected.get("entities")
        if not isinstance(faces,list) or not faces or not all(type(x) is int and x>0 for x in faces):
            error("INVALID_ENTITIES",path,selection=name)
            continue
        if len(set(faces))!=len(faces):
            error("DUPLICATE_ENTITY",path)
            continue
        # For uniform 3D heating use actual selected face areas, never a bounding box.
        if bc["kind"]=="heat_flux" and model["dimension"]==3:
            try:
                areas = selected["area_by_entity_m2"]
                if not isinstance(areas,dict):
                    raise ValueError("per-face areas required")
                area = math.fsum(number(areas[str(f)],True) for f in faces)
                applied = number(area*number(bc["flux_w_m2"]))
                loads[bc["id"]] = dict(area_m2=area,applied_w=applied)
                if "specified_power_w" in bc:
                    target = number(bc["specified_power_w"])
                    delta = number(applied-target)
                    loads[bc["id"]]["difference_w"] = delta
                    if not math.isclose(applied,target,rel_tol=1e-12):
                        error("POWER_DELTA",path,difference_w=delta)
            except (TypeError,KeyError,ValueError,OverflowError):
                error("NEEDS_EVIDENCE",path,field="surface area or uniform load")
        conflicts = {}
        for face in set(faces):
            owners = occupied.setdefault((bc["physics"].casefold(),face),[])
            for prior in owners:
                conflicts.setdefault(prior,[]).append(face)
            owners.append(i)
        for prior,overlap in conflicts.items():
            error("REVIEW_OVERLAP",path,other=prior,entities=sorted(overlap))


def review(spec, previous=None):
    model = snapshot(spec)
    changed,affected = diff(model,previous,spec.get("parent_revision"))
    issues = []
    loads = {}
    check_boundaries(model,issues,loads)
    diagnostics = diagnose(spec.get("diagnostics",{}))["diagnostics"]
    for key,item in diagnostics.items():
        code = item.get("status")
        if not code and key=="heat" and item["difference_w"]!=0:
            code = "POWER_DELTA"
        if not code and key=="inlet" and item["relative_error"]!=0:
            code = "RE_DELTA"
        if not code and key in ("mass","energy") and item["residual"]!=0:
            code = "BALANCE_RESIDUAL"
        if not code and key=="metric" and item["unresolved_or_different"]:
            code = "METRIC_DEFINITION"
        if code:
            issues.append(dict(code=code,path="diagnostics."+key))
    fault = spec.get("fault")
    advice = None
    if fault is not None:
        if not label(fault):
            raise ValueError("expected one fault code")
        stage,action = FAULTS.get(fault,("unknown","Inspect the first native error and its inputs."))
        advice = dict(stage=stage,action=action)
    return dict(revision=digest(fingerprints(model)),section_hashes=fingerprints(model),changed=changed,affected=affected,issues=issues,
                heat_loads=loads,diagnostics=diagnostics,recovery=advice,acceptance="NOT_EVALUATED",
                execution_performed=False)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("snapshot",type=Path)
    parser.add_argument("--previous",type=Path)
    args = parser.parse_args(argv)
    def load(path):
        def unique(pairs):
            obj = dict(pairs)
            if len(obj)!=len(pairs):
                raise ValueError("duplicate JSON key")
            return obj
        return json.loads(path.read_text(encoding="utf-8-sig"),object_pairs_hook=unique)
    try:
        previous = load(args.previous) if args.previous else None
        if args.previous and not isinstance(previous,dict):
            raise ValueError("previous snapshot must be a model object")
        result = review(load(args.snapshot),previous)
        print(json.dumps(result,allow_nan=False,indent=2))
    except (ValueError,OSError,OverflowError) as exc:
        parser.error(str(exc))
    return 0

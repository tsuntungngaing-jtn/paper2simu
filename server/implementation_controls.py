"""Evidence-directed implementation corrections, separate from fitting physical inputs."""
import math
import re
from . import revision_assets


def initial(doc):
    return {c["key"]: c["initial"] for c in doc.get("controls", [])}


def validate(doc, root, plan):
    controls = doc.get("controls", [])
    if not controls:
        return
    if plan["solver"] != "comsol" or len(initial(doc)) != len(controls):
        raise ValueError("implementation controls require distinct Java markers")
    recipe = (root/plan["recipe"]).read_bytes()
    for c in controls:
        k = c["key"]
        if k in doc.get("inputs", {}) or not c.get("source") or not re.fullmatch(r"[A-Za-z_]\w*", k):
            raise ValueError("control overlaps physical input or lacks source")
        v = c["initial"]
        if type(v) not in (int,float) or not math.isfinite(v):
            raise ValueError("invalid control")
        if c["role"] == "inlet_form":
            if v != 0 or c["alternate"] != 1 or not c["checks"]:
                raise ValueError("expected velocity / integrated flow alternatives")
            for x in c["checks"]:
                target = float(x["target"])
                if not math.isfinite(target) or target <= 0 or not 0 < x["relative"] < 1:
                    raise ValueError("invalid diagnostic")
                spec = dict(key=x["quantity"], domain="flow", reference=target, definition="signed inlet mean", source=c["source"],
                            abs_tol=target*x["relative"], unit=x.get("unit","m/s"))
                reads = doc.setdefault("diagnostic_readbacks", {})
                if reads.setdefault(x["quantity"], spec) != spec:
                    raise ValueError("conflicting diagnostic")
        elif c["role"] != "resolution" or not (1 <= v < c["upper"] and int(v)==v and int(c["upper"])==c["upper"]):
            raise ValueError("unknown or invalid resolution control")
    revision_assets.java_recipe(recipe,initial(doc),initial(doc))


def choose(doc, out, note, *, physical_trial=False):
    """Do not score a boundary violation or infer a correction from a missing measurement."""
    from .science_inputs import lookup
    latest = out["history"][-1]
    controls = doc["controls"]
    if note["unresolved"] or not note["text_pages"]:
        return None,"SOURCE_REVIEW"
    findings = latest.get("diagnosis",[])
    if findings:
        names = {x.get("observation",{}).get("name") for x in findings}
        if any(x["domain"]!="flow" or "actual" not in x.get("observation",{}) for x in findings):
            return None,"DIAGNOSE"
        for c in controls:
            if c["role"]=="inlet_form" and names <= {x["quantity"] for x in c["checks"]}:
                return option(out,note,c,latest["point"],c["alternate"],"flow","INLET_INTEGRAL")
        return None,"DIAGNOSE"
    if "residuals" not in latest:
        return None,"DIAGNOSE"
    if physical_trial:
        # The physical branch already exhausted or retired resolution trials.
        # REVERT can restore a coarser incumbent. Do not replay its rejected
        # refinement from the original recipe and lose the physical changes.
        return None,"NO_FURTHER_SUPPORTED_CONTROL"
    from .trial_policy import enabled, control_plateau
    if enabled(doc) and control_plateau(out["history"], controls):
        note["response_policy"] = dict(route="review_definition",
            next_check="Recheck geometry, pressure taps, reference length and friction convention")
        return None,"DIAGNOSE"
    for c in controls:
        if c["role"]=="resolution" and latest["point"][c["key"]]<c["upper"]:
            v=min(c["upper"],2*latest["point"][c["key"]])
            return option(out,note,c,latest["point"],v,"numerics","RESOLUTION_CHECK")
    return None,"NO_FURTHER_SUPPORTED_CONTROL"


def option(out,note,c,center,value,domain,method):
    k=c["key"]
    point=dict(center,**{k:value})
    if any(t["point"]==point for t in out["history"]):
        return None,"CONTROL_ALREADY_TRIED"
    evidence=note["knowledge"][domain]
    if not evidence["hits"] and not evidence.get("page_leads") and not evidence.get("methods"):
        return None,"NO_RELEVANT_REFERENCE"
    note["field"]=k
    note["implementation"]=dict(key=k,domain=domain,source=c["source"],method=method,
        input=center[k],output=value,query=evidence["query"],basis="observed mismatch" if domain=="flow" else "numerical sensitivity only")
    return point,method


def enrich(root,doc,note):
    from .science_inputs import lookup
    from .adaptive_repair import pages
    path=root/doc["paper_file"]
    texts=pages(path.read_bytes(),path.suffix.lower()==".pdf")
    for domain,query in (("flow","inlet normal velocity area mass flow rate continuity"),
                          ("numerics","finite volume grid convergence mesh discretization convection heat transfer")):
        note["knowledge"][domain]=lookup(root,doc,query,domain,4)
    note["paper_clues"]=[dict(page=i,excerpt=line[:240]) for i,page in enumerate(texts,1)
        for line in page.splitlines() if re.search("inlet|velocity|grid sensitivity|mesh|thermal resistance|入口|网格",line,re.I)][:30]

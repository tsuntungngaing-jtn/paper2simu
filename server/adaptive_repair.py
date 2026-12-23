"""Post-result evidence → typed input delta. Never execute text from a paper or a pack."""
from decimal import Decimal
import hashlib
import re

from . import assumption_search, channel_revision, revision_assets, science_inputs
from . import science_workflow as wf, source_recovery as source

LENGTH = {"m": "1", "mm": ".001", "cm": ".01", "um": ".000001",
          "µm": ".000001", "μm": ".000001"}
LABELS = {"geometry.diameter_m":["pin diameter","针翅直径"],
          "geometry.header_m":["header length","集流腔长度"],
          "geometry.rib_m":["rib thickness","肋厚"],"base_m": ["base thickness", "bottom plate thickness", "底板厚度"],
          "height_m": ["channel height", "通道高度"], "width_m": ["channel width", "通道宽度"],
          "length_m": ["channel length", "通道长度"], "r": ["radius", "半径"]}
TOPICS = {"geometry": "hydraulic diameter wetted perimeter", "flow": "mass flow conservation",
          "thermal": "Nusselt number energy balance", "material": "heat transfer energy balance",
          "metric": "control volume fluxes", "numerics": "finite volume conservativeness"}


def scope(root, doc):
    paper = root / doc["paper_file"]
    fields = ("inputs", "target_figure", "source_role", "template_type", "template",
              "case_id", "paper", "packs", "paper_file", "ocr_language")
    if doc.get("controls"):
        fields += ("controls",)
    if "construction" in doc:
        fields += ("construction",)
        if doc.get("study"):
            fields += ("study",)
    return {"paper_sha256": hashlib.sha256(paper.read_bytes()).hexdigest(),
            "scope": wf.digest({k: doc.get(k) for k in fields})}


def pages(raw, pdf):
    if not pdf:
        return raw.decode("utf-8-sig").split("\f")
    import pymupdf
    with pymupdf.open(stream=raw, filetype="pdf") as article:
        return [page.get_text() for page in article]


def evidence(texts, doc, name, spec):
    """Only standalone dimensioned labels. OCR, narrative and other figures stay leads."""
    labels = spec.get("labels") or [name.replace("_", " ")]
    labels = ([labels] if isinstance(labels, str) else list(labels)) + LABELS.get(name, [])
    unit = spec["unit"]
    scales = LENGTH if unit in LENGTH else {unit: "1"}
    target = spec.get("target_figure", doc.get("target_figure"))
    validation = False
    target_id = figure_id(str(target or ""))
    for page, text in enumerate(texts, 1):
        active = None
        scoped_page = page in spec.get("source_pages",[])
        for line in text.splitlines():
            field = line.strip()
            if source._SECTION.search(field):
                validation = True
            elif re.match(r"^(?:\d+(?:\.\d+)*\s+)?(?:results|discussion|experimental setup|结果|讨论)",field,re.I):
                validation = False
            if source._FIG.search(field):
                active = figure_id(field)
            elif (re.search(r"[\(（]\s*[a-zA-Z]\s*[\)）]",field)
                  or re.match(r"^(?:[a-zA-Z][).：:]|panel\s+[a-z]|table\s+\d|表\s*\d|case\s+\w)",field,re.I)):
                active = None
            if not any(c.isdigit() for c in field):
                continue
            for u, scale in scales.items():
                for value, label, index in source._labels(field, {"unit":u,"labels":labels},name):
                    outside = None
                    if spec.get("source_pages") and not scoped_page:
                        outside = "other_page"
                    elif validation and doc.get("source_role")!="validation":
                        outside = "validation"
                    elif target:
                        if not target_id or not active:
                            outside = "scope_unclear"
                        elif active[0]!=target_id[0]:
                            outside = "other_figure"
                        elif active[1]!=target_id[1]:
                            outside = "subfigure_review"
                    elif not scoped_page:
                        outside = "scope_unclear"
                    reason = outside or ("not_a_field" if label != field else None)
                    yield dict(page=page, label=label, excluded=reason, unit=unit,
                               **({"excerpt":field[:240]} if reason=="not_a_field" else {}),
                               value=float(Decimal(str(value))*Decimal(scale)/Decimal(scales[unit])))


def figure_id(text):
    """Require an unambiguous caption or an explicit figure identifier."""
    m = re.fullmatch(r"(?:(?:fig(?:ure)?\.?|图)\s*)?(\d+)(?:\s*(?:\(([a-z])\)|([a-z])))?"
                     r"(?:[.:：]\s+[^()]*|[.:：])?",text.strip(),re.I)
    if m and len(source._FIG.findall(text))<=1:
        return m[1],(m[2] or m[3] or "").lower()
    return None


def inspect_result(root, doc, report, trial):
    pin = report["binding"]["repair_source"]
    if scope(root, doc) != pin:
        raise ValueError("paper or input scope changed")
    path = root/doc["paper_file"]
    raw = path.read_bytes()
    if hashlib.sha256(raw).hexdigest() != pin["paper_sha256"]:
        raise ValueError("paper changed while reading")
    texts = pages(raw, path.suffix.lower()==".pdf")
    domains = [f["domain"] for f in trial.get("diagnosis", [])]
    if trial["events"]["termination"]=="LIMIT_UNCONFIRMED":
        domains.insert(0,"numerics")
    if not domains and trial.get("reason"):
        domains.append("metric")
    worst = sorted(trial.get("residuals",{}),key=lambda k:-abs(Decimal(trial["residuals"][k])))
    names = worst or list(doc["metrics"])
    if not domains:
        domains.append("flow" if re.search("pressure|flow|friction|压降",names[0],re.I) else "thermal")
    result = dict(pin, text_pages=sum(bool(t.strip()) for t in texts), asset=trial["asset"], submission_ns=trial["submission_ns"],
                  failures=trial.get("reason"), scores=trial["scores"], domains=domains,
                  findings=trial.get("diagnosis",[]), fields={}, knowledge={})
    for key, var in report["binding"]["adjustable"].items():
        item = report["inputs"][key]
        if item.get("variable") != var or item["selected"]["kind"]!="assumption":
            raise ValueError("adjustable slot changed")
        spec = doc["inputs"][key]
        domain = spec.get("domain") or ("geometry" if var["unit"] in LENGTH else "material")
        if domain not in TOPICS:
            domain = "metric"
        leads = list(evidence(texts,doc,key,spec))
        values = {x["value"] for x in leads if not x["excluded"]}
        trace = item.get("source_trace",{})
        ambiguous = ((bool(leads) and not values) or len(values)>1 or any(x["excluded"] in ("not_a_field","scope_unclear","subfigure_review") for x in leads)
                     or trace.get("review")=="STALE_OR_INCOMPLETE"
                     or any(x["method"]=="ocr" and not x.get("outside_target")
                            and x["value"] not in values for x in trace.get("leads",[])))
        v = next(iter(values)) if len(values)==1 else None
        if v is not None and not var["bounds"][0]<=v<=var["bounds"][1]:
            ambiguous = True
        result["fields"][key] = dict(domain=domain, leads=leads, bounds=var["bounds"],
              action="REVIEW" if ambiguous else "SOURCE" if v is not None else "ASSUMPTION",
              value=v, basis=var["basis"])
    result["paper_matches"] = []
    terms = [w.lower() for w in re.split(r"[_\W]+"," ".join(names)) if len(w)>2]
    terms += {"flow":["inlet","mass flow","pressure","流量"],"thermal":["heat","temperature","温差"],
              "metric":["nusselt","average","definition","定义"],
              "numerics":["mesh","convergence","网格"]}.get(domains[0],[])
    for page,text in enumerate(texts,1):
        for line in text.splitlines():
            matches = sum(word in line.lower() for word in terms)
            if matches:
                result["paper_matches"].append(dict(page=page, excerpt=line[:240], matches=matches))
    result["paper_matches"] = sorted(result["paper_matches"],key=lambda row:-row["matches"])[:10]
    for d in dict.fromkeys(domains+[x["domain"] for x in result["fields"].values()]):
        query = " ".join(names + [trial["events"]["termination"], TOPICS.get(d,d)]
                         + [k for k,v in result["fields"].items() if v["domain"]==d])
        result["knowledge"][d] = science_inputs.lookup(root,doc,query,d,4)
    result["unresolved"] = [k for k,f in result["fields"].items() if f["action"]=="REVIEW"]
    result["locked"] = {k:v["value"] for k,v in result["fields"].items() if v["action"]=="SOURCE"}
    return result


def propose(doc, report, out, note, policy=None):
    history = out["history"]
    latest = history[-1]
    fields = note["fields"]
    def priority(k):
        domain = fields[k]["domain"]
        refs = note["knowledge"][domain]["hits"]
        return (domain not in note["domains"], not any(h["relation"]=="direct" for h in refs), k)
    if not note["text_pages"]:
        return note,None,"PAPER_REVIEW"
    if any(f["action"]=="REVIEW" for f in fields.values()):
        unclear = any(x["excluded"] in ("subfigure_review","scope_unclear")
                      for f in fields.values() for x in f["leads"])
        return note,None,"DIAGNOSE" if unclear else "SOURCE_CONFLICT"
    fixed = note["locked"]
    changes = sorted((k for k,v in fixed.items() if latest["point"][k]!=v),key=priority)
    if changes:
        point = {**latest["point"],**fixed}
        if any(t["point"]==point for t in history):
            return note,None,"DIAGNOSE"
        note.update(field=changes[0],changed_fields=changes)
        return note,point,"SOURCE_CORRECTION"
    # Fit only comparable, valid results under the same recovered paper constants.
    valid = [t for t in history if "residuals" in t and
             all(t["point"][k]==v for k,v in fixed.items())]
    bounds = {k:v["bounds"] for k,v in fields.items() if k not in fixed}
    if not valid or not bounds or doc.get("diagnosis",{}).get("domain","calibration")!="calibration":
        return note, None, "DIAGNOSE"
    if len(valid)==1 and valid[0] is history[0] and (
        not report["queue"] or report["queue"][0]["domain"]!="calibration"
        or report["queue"][0].get("read_only")):
        return note, None, "DIAGNOSE"
    best = None
    for t in valid:
        if assumption_search.retain(best,t):
            best = t
    from .trial_policy import enabled, route
    if (enabled(doc) and "residuals" in latest and not note.get("numerical_redirect")
            and all(fields[k]["action"]=="ASSUMPTION" for k in bounds)):
        point, evidence = route(valid,best,bounds,history,doc["improvement"])
        note["response_policy"] = evidence
        if point:
            note.update(field=evidence["axis"], changed_fields=[evidence["axis"]])
            return note,point,evidence["route"]
        if evidence["route"]=="review_definition":
            return note,None,"DIAGNOSE"
    if (doc.get("improvement",{}).get("parameter_learning")=="study-v3" and
            ("residuals" in latest or note.get("numerical_redirect")) and
            all(fields[k]["action"]=="ASSUMPTION" for k in bounds)):
        from .pareto_study import choose
        selection=choose(valid,best,bounds,history,policy=policy)
        if selection:
            point,method,design=selection
            changed=sorted(k for k in bounds if point[k]!=best["point"][k])
            note.update(field=changed[0],changed_fields=changed,design=design)
            return note,point,method
        if "property_case" in bounds:
            return note,None,"EXHAUSTED"
    if (doc.get("improvement",{}).get("parameter_learning")=="study-v2" and
            "residuals" in latest and all(fields[k]["action"]=="ASSUMPTION" for k in bounds)):
        from .study_design import plan
        try:
            selection = plan(doc,valid,best,bounds,history)
            if selection:
                wf.encode(selection[2])
        except (ImportError, ArithmeticError, ValueError, TypeError, KeyError, RuntimeError) as exc:
            note["design_fallback"] = type(exc).__name__
            selection = None
        if selection:
            point,method,design = selection
            changed = sorted(k for k in bounds if point[k]!=best["point"][k])
            if changed:
                note.update(field=changed[0],changed_fields=changed,design=design)
                return note,point,method
    if (doc.get("improvement",{}).get("parameter_learning")=="paired-v1"
            and "residuals" in latest and len(valid)>=3):
        from .parameter_learning import select
        try:
            learned = select(valid,best,bounds,history)
        except (ArithmeticError,KeyError,TypeError,ValueError):
            learned = None
        if learned:
            key,point,method,summary = learned
            note.update(field=key,parameter_learning=summary)
            return note,point,method
    # Try highest-priority physical domain first, then fall through to other slots.
    def trials(k):
        return sum(t["point"][k]!=history[i-1]["point"][k]
                   for i,t in enumerate(history) if i)
    for key in sorted(bounds,key=lambda k:(trials(k),priority(k))):
        point,method = assumption_search.propose({key:bounds[key]},history,best)
        if point:
            note["field"] = key
            return note,point,method
    return note,None,"EXHAUSTED"


def materialize(root, folder, doc, report, plan, base, point, contract, note, build):
    if scope(root,doc)!=report["binding"]["repair_source"]:
        raise ValueError("changed paper")
    if any(point[k]!=v for k,v in note["locked"].items()):
        raise ValueError("incomplete paper correction")
    if note["method"]=="PHYSICAL_DISCOVERY":
        from .physical_models import rebuild
        return rebuild(root,folder,doc,report,plan,base,point,contract,note,build)
    if note["method"]=="RETAINED_RESOLUTION":
        from .implementation_controls import refine
        return refine(folder,doc,plan,base,point,note,build)
    numeric = note["method"]=="NUMERICAL_REBUILD"
    field = "iterations" if numeric else note["field"]
    item = dict(origin="NEW_FROM_PAPER", parent_sha256=base["input_sha256"],
                domain="numerics" if numeric else (note["implementation"]["domain"] if "implementation" in note else note["fields"][field]["domain"]),
                source=field+" "+note["method"]+" "+wf.digest(note))
    if plan["solver"]=="comsol":
        original = (root/plan["recipe"]).read_bytes()
        if hashlib.sha256(original).hexdigest()!=base["input_sha256"]:
            raise ValueError("changed recipe")
        initial = {k:v["value"] for k,v in report["binding"]["adjustable"].items()}
        from .implementation_controls import initial as control_values
        initial.update(control_values(doc))
        data = revision_assets.java_recipe(original,initial,point)
        stamp = hashlib.sha256(data).hexdigest()
        path = folder/("repair-"+stamp+".java")
        if build:
            revision_assets.immutable(path,data)
        return dict(item,recipe=str(path),sha256=stamp)
    if "construction" not in doc and doc.get("template_type") not in ("channel","pin_fin","manifold"):
        raise ValueError("unsupported Fluent topology, rebuild from the paper")
    study = doc.get("study") and "construction" in doc
    initial = {k:v["value"] for k,v in report["binding"]["adjustable"].items()}
    if study and numeric and point==initial:
        directory = (root/plan["case"]).parent
        model = wf.read(directory/"input.json")
        stamp = channel_revision.check(directory,model,wf.read(directory/"job.json"))
        if (stamp!=base["input_sha256"] or model["solve"] is not False or
                report["binding"]["artifact"]!="model-"+wf.digest(model["model"])[:24]+".json"):
            raise ValueError("changed baseline at numerical rebuild")
    else:
        model = channel_revision.candidate(root,doc,report,plan,point)
    if study:
        item["iterations"] = model["model"]["iterations"] = note["iteration_cap"]
        point = dict(physical=point, iterations=item["iterations"])
    if doc.get("template_type") in ("pin_fin","manifold") and (
            model["model"].get("geometry",{}).get("kind")!=doc["template_type"]):
        raise ValueError("template topology mismatch")
    result = (channel_revision.prepare(root,folder,doc,plan,base,point,model,contract)
              if build else channel_revision.recorded(folder,contract,point,base,model))
    return dict(item,case=result["case"],sha256=result["sha256"])

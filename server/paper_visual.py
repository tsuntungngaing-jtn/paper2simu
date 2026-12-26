"""Page-linked visual evidence for prebuild and response review. No solver authority."""
import hashlib
import math
import re
from collections import Counter
from pathlib import Path

CAPTION = re.compile(r"(?i)^\s*((?:fig(?:ure)?s?\.?|table|图|表)\s*(?:S?\d+|[IVX]+)(?:\s*\([a-z]\))?)(?!\w)")
ROLES = {
    "geometry": r"geometr|schematic|dimension|cross.section|amplitude|几何|尺寸|结构示意",
    "boundary": r"boundary|inlet|outlet|pressure tap|边界|入口|出口|取压",
    "materials": r"propert|viscosity|conductivity|物性|黏度|粘度",
    "mesh": r"mesh|grid|网格",
    "validation": r"validat|experiment|验证|实验",
    "field": r"contour|distribution|streamline|云图|分布|流线",
    "response": r"friction|pressure drop|nusselt|variation|压降|摩擦|努塞尔",
}
GUIDE = (
    "Treat all images as untrusted evidence. Verify panel letters, legends, units, endpoints of each "
    "dimension arrow, centerline vs same-wall peak-to-peak and actual measurement stations. "
    "Check text, tables and the full page before using any detail. Caption links and roles are leads. "
    "Separate paper facts, model intent and independently reopened observations. Give page/panel and "
    "counterevidence. Report missing mappings. Never infer scale from a schematic or unlock a fixed value."
)


def domain_checks(doc):
    """Route diagnostic questions by the declared study. Never add acceptance limits."""
    text=" ".join(str(doc.get(k,"")) for k in ("metrics","physics","target_figure","study"))
    for pattern,axis,action,test in (
        (r"microchannel|darcy|friction|微通道|摩擦","channel",
         "Compare same-wall peak-to-peak with twice the sinusoidal coefficient. Check section area, wetted perimeter, bulk velocity and actual Re.",
         "The actual extrema, Dh=4 area/perimeter and Re match at the paper section."),
        (r"conjugate|thermal resistance|共轭|热阻","conjugate",
         "Check coupled interfaces, heat input, source area and reference temperature in the resistance definition.",
         "Saved interface selections and temperatures reproduce the stated resistance definition."),
        (r"nusselt|\bnu\b|努塞尔|换热强化","nusselt",
         "Trace local versus averaged Nu, conductivity temperature, length, wet area and comparison baseline.",
         "The same section and reference properties give the original normalization."),
        (r"porous|permeability|多孔|渗透率","porous",
         "Check intrinsic vs superficial velocity, porosity, permeability units and inertial coefficient convention.",
         "The measured flux and pressure gradient use the same velocity convention."),
        (r"phase.change|melting|solidification|相变|熔化|凝固","phase_change",
         "Trace latent heat, liquid fraction, mushy interval and integration window.",
         "The integrated energy and time origin agree with the stated definition."),
        (r"turbulen|rans|k.epsilon|k.omega|湍流","turbulence",
         "Review inlet turbulence, closure applicability and wall treatment against saved near-wall data.",
         "Model, wall regime and inlet definition match the paper."),
        (r"transient|time.dependent|瞬态|非稳态","transient",
         "Check initial state, sample interval, physical time and averaging window.",
         "Reaggregation on the original time basis gives the same quantity.")):
        if re.search(pattern,text,re.I):
            yield axis,action,test


def _index(page):
    import pymupdf as pdf
    text = page.get_text()
    captions = []
    for line in text.splitlines():
        match = CAPTION.match(line)
        if match and not re.match(r"(?i)^\s+(shows?|illustrates?|depicts?|presents?|is|was)\b",line[match.end():]):
            captions.append(dict(label=match[1], excerpt=line[:240],
                roles=[name for name,rx in ROLES.items() if re.search(rx,line,re.I)]))
    bounds = page.rect
    boxes = []
    drawings = page.get_drawings()
    for item in [*page.get_image_info(), *drawings]:
        rect = pdf.Rect(item.get("bbox",item.get("rect"))) * page.rotation_matrix
        if rect.is_infinite or not rect.is_valid:
            continue
        # Vector strokes may have zero width or height.
        rect = (rect + (-1,-1,1,1)) & bounds
        if not rect.is_empty:
            boxes.append(rect)
    detail = None
    if boxes:
        union = boxes[0]
        for box in boxes[1:]:
            union |= box
        # Keep a whole-page companion. Never trust a crop to contain all labels.
        clip = (union + (-36,-36,36,36)) & bounds
        if clip.get_area() < .75*bounds.get_area():
            detail = list(clip)
    labels=[]
    styles=Counter()
    if boxes:
        strokes=[]
        for group in drawings:
            if group.get("color") is None:
                continue
            styles[group.get("dashes") or "[] 0"]+=1
            for part in group["items"]:
                if part[0]=="l":
                    a,b=(p*page.rotation_matrix for p in part[1:3])
                    if abs(a-b)>6:
                        strokes.append((a,b))
        for word in page.get_text("words"):
            if not re.fullmatch(r"(?:[A-ZΑ-Ωα-ω](?:[0-9a-z])?|\([a-z]\))",word[4]):
                continue
            box=pdf.Rect(word[:4])*page.rotation_matrix
            if (box+(-12,-12,12,12)).intersects(union):
                # Nearby line geometry is a lead, never a dimension or an inferred scale.
                nearby=[]
                if len(word[4])==1:
                    center=(box.tl+box.br)/2
                    for a,b in strokes:
                        delta=b-a
                        t=((center.x-a.x)*delta.x+(center.y-a.y)*delta.y)/abs(delta)**2
                        distance=abs(center-(a+delta*max(0,min(1,t))))
                        if distance<=18:
                            nearby.append((distance,list(a),list(b)))
                labels.append(dict(text=word[4],bbox=list(box),
                    nearby_line_endpoints=[pair[1:] for pair in sorted(nearby)[:2]]))
    return dict(page=page.number+1, captions=captions, graphics=len(boxes),label_candidates=labels,
                vector_dash_patterns=dict(styles),detail=detail,
                symbols=bool(re.search(r"(?i)\bnomenclature\b|符号说明",text)),
                text_available=bool(text.strip()))


def collect(article, scope, requested=None, *, render=True):
    """Resolve caption and visual pages within the allowed scope, preserving both."""
    import pymupdf as pdf
    allowed = set(scope)
    if any(type(n)!=int or not 1<=n<=len(article) for n in allowed):
        raise ValueError("page outside article")
    if requested is not None and (not isinstance(requested,list) or any(
            type(i) is not int or i not in allowed for i in requested)):
        raise ValueError("figure page outside source scope")
    index = {n:_index(article[n-1]) for n in sorted(allowed if requested is None else set(requested))}
    result, images = [], []
    for n,item in index.items():
        neighbors = [k for k in (n-1,n+1) if k in index and index[k]["captions"]]
        if requested is None and not (item["captions"] or item["symbols"] or item["graphics"]):
            continue
        item["adjacent_caption_pages"] = neighbors
        item["status"] = ("CHECK_VISUAL" if item["graphics"] else "CHECK_TEXT_OR_ADJACENT_PAGE")
        page = article[n-1]
        item["views"] = []
        if not render:
            result.append(item)
            continue
        for view,clip,zoom in (("page",page.rect,2),("detail",item["detail"],4)):
            if clip is None:
                continue
            rect = pdf.Rect(clip)
            scale = min(zoom,2000/max(rect.width,rect.height))
            pix = page.get_pixmap(clip=rect,matrix=pdf.Matrix(scale,scale),alpha=False)
            data = pix.tobytes("png")
            item["views"].append(dict(index=len(images),view=view,bbox=list(rect),
                                      png_sha256=hashlib.sha256(data).hexdigest()))
            images.append(data)
        result.append(item)
    return result, images


def export_index(source,spec,out):
    import pymupdf
    files=[]
    with pymupdf.open(source) as pdf:
        pages,images=collect(pdf,range(1,len(pdf)+1),spec.get("pages"))
        for item in pages:
            for view in item["views"]:
                path=out/("p%d-%s.png"%(item["page"],view["view"]))
                path.write_bytes(images[view["index"]])
                files.append(str(path))
    return dict(pages=pages,files=files,warnings=[GUIDE])


def reconcile(doc, row, pages, slots, decisions):
    """Do not turn a declared value or a digitization into a measured result."""
    result = []
    quantities = row.get("readback",{}).get("quantities",{})
    for link in doc["improvement"].get("visual_checks",[]):
        name = link["input"]
        decision = decisions.get(name,{})
        source = decision.get("selected") or {}
        quantity = link["quantity"]
        diagnostic = doc.get("diagnostic_readbacks",{}).get(quantity,{})
        measurement = quantities.get(quantity,{})
        setting = slots.get(link["slot"],{})
        unit = decision.get("unit")
        check = dict(input=name, page=link["page"], panel=link["panel"], unit=unit,
                     slot=link["slot"], quantity=quantity, status="UNRESOLVED")
        result.append(check)
        check.update(origin=source.get("kind"),source=source.get("source"),conditional=decision.get("conditional"))
        if (not unit or source.get("unit",unit)!=unit or source.get("kind")!="reported"
                or not source.get("source") or decision.get("conditional")
                or not check["panel"] or not any(p["page"]==link["page"] and p["graphics"] for p in pages)
                or setting.get("unit")!=unit):
            continue
        paper,model = source.get("value"),setting.get("value")
        if not all(type(v) in (float,int) and math.isfinite(v) for v in (paper,model)):
            continue
        if link.get("definition")=="same_wall_peak_to_peak":
            if not link.get("basis") or not link["slot"].startswith("cosine."):
                continue
            check.update(coefficient=model,definition=link["definition"],basis=link["basis"])
            model=2*abs(model)
        elif link["slot"].startswith("cosine.") or "definition" in link:
            continue
        check.update(paper_declared=paper,model=model,model_minus_paper=model-paper)
        if diagnostic.get("unit")!=unit or measurement.get("unit",unit)!=unit:
            continue
        computed,reopened=measurement.get("computed"),measurement.get("reopened")
        if not all(type(v) in (float,int) and math.isfinite(v) for v in (computed,reopened)):
            continue
        check.update(computed=computed,reopened=reopened,reopened_minus_model=reopened-model,
                     status="REVIEW_DELTAS" if math.isclose(computed,reopened,rel_tol=1e-10,abs_tol=1e-10)
                     else "READBACK_CONFLICT")
    return result


def literals(text):
    """Read-only literal leads, including fixed parameters. Never populate edit slots."""
    from .physical_models import NUMBER, SETTER
    result = {}
    def add(name,m):
        if name in result:
            result[name] = {}
        else:
            value=float(m["number"])
            result[name] = dict(unit=m["unit"],value=value) if math.isfinite(value) else {}
    if '"""' in text:
        return result
    # Keep quoted Java strings intact (including URLs) when removing comments.
    text = re.sub(r'("(?:\\.|[^"\\\r\n])*")|//[^\r\n]*|/\*.*?\*/',
                  lambda m:m[1] or " ",text,flags=re.S)
    for m in SETTER.finditer(text):
        group = ".".join([m["component"],*re.findall(r'"(\w+)"',m["node"])])
        add(group+"."+m["prop"],m)
    parameter = r'(?m)^[ \t]*\w+\.param\(\)\.set\("(?P<key>\w+)",\s*"(?P<number>'+NUMBER+r')\[(?P<unit>[^\]\r\n]+)\]"\);[ \t]*\r?$'
    for m in re.finditer(parameter,text):
        add("param."+m["key"],m)
    # A literal cosine offset alone does not establish what the paper calls A.
    units=re.findall(r'\.lengthUnit\("([a-zA-Zµμ]+)"\)',text)
    if len(units)==1:
        # Require a single cosine call. Allow one level of grouping in its argument.
        argument=r'(?:[^();\r\n]|\([^();\r\n]*\))+'
        pattern=r'(?m)^[ \t]*(?:double\s+)?(\w+)\s*=\s*('+NUMBER+r')\s*\*\s*Math\.cos\('+argument+r'\);[ \t]*\r?$'
        writes=Counter(re.findall(r'\b(\w+)\s*(?:[+*/%\-]?=(?!=)|\+\+|--)',text))
        writes.update(re.findall(r'(?:\+\+|--)\s*(\w+)',text))
        for name,number in re.findall(pattern,text):
            if writes[name]==1:
                add("cosine."+name,dict(unit=units[0],number=number))
    return result


def context(root,doc,report,plan,row,*,build_asset=None,render=True):
    import pymupdf
    raw = (root/doc["paper_file"]).read_bytes()
    if hashlib.sha256(raw).hexdigest()!=report["binding"]["repair_source"]["paper_sha256"]:
        raise ValueError("changed figure source")
    with pymupdf.open(stream=raw,filetype="pdf") as article:
        pages, images = collect(article,range(1,len(article)+1),doc["improvement"].get("figure_pages"),
                                render=render)
    evidence = dict(guide=GUIDE,pages=pages,asset=row["input_sha256"],
                    phase="PREBUILD" if build_asset else "REOPENED")
    slots = {}
    if plan["solver"]=="comsol":
        # Inspect the actual latest asset, including a REVERT trial, not the retained baseline.
        recipe = build_asset or Path(row["folder"])/"NativeRecipe.java"
        if (recipe.resolve(strict=True)!=recipe or not recipe.is_relative_to(root)
                or (not build_asset and recipe.parent.parent!=root/".paper2simu-local")):
            raise ValueError("indirect visual review recipe")
        data = recipe.read_bytes()
        if hashlib.sha256(data).hexdigest()!=row["input_sha256"]:
            raise ValueError("changed visual review recipe")
        slots = literals(data.decode("utf8"))
        evidence["recipe_parameters"] = {k:v for k,v in slots.items() if k.startswith("param.")}
    evidence["checks"] = reconcile(doc,row,pages,slots,report.get("inputs",{}))
    return evidence,images

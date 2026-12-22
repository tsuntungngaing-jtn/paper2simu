"""Read-only checks for response analysis. No submission or scoring authority."""
import math
import re

from . import science_review, scientific_readback


def scalar(raw, key):
    rows = raw if isinstance(raw, list) else [raw]
    values = [r[key] for r in rows if isinstance(r, dict) and key in r]
    if len(values) != 1:
        raise ValueError("missing or duplicate report " + key)
    v = values[0]
    if isinstance(v, list):
        if len(v) != 1 and not (len(v) == 2 and type(v[1]) is int and v[1] == 0):
            raise ValueError("ambiguous report " + key)
        v = v[0]
    return float(science_review.number(v))


def paper_conditions(lines):
    # Only scoped lines with literal labels and SI units. Never infer from a target.
    result = {}
    for key, label, unit in (("inlet_k", "inlet temperature", "K"),
                             ("heater", "uniform heat flux", "W/m2")):
        pattern = rf"{label}\s*[=:]\s*([0-9]+(?:\.[0-9]+)?)\s*{unit}\.?"
        hits = []
        for row in lines:
            text = row["excerpt"]
            match = re.fullmatch(pattern, text)
            if match:
                hits.append(dict(value=float(match[1]), page=row["page"], text=text))
        if hits:
            result[key] = hits
    return result


def compare(conditions, metrics, native, reports, raw, scores, reopened):
    """Compare reported SI quantities, never substitute a diagnostic into scores."""
    checks, issues, calculated = {}, [], {}
    if not reopened:
        return dict(status="REVIEW",checks={},recalculated={},issues=["verify independent reopen"])
    if not native or not reports:
        issues.append("recover native settings and report bindings")
    if not raw:
        issues.append("recover saved scalar reports")
    if not conditions:
        issues.append("locate scoped paper conditions")
    if not metrics:
        issues.append("recover frozen metric definitions")
    for key, hits in conditions.items():
        try:
            if len(hits) != 1 or key not in ("inlet_k", "heater"):
                raise ValueError("ambiguous condition")
            paper = float(science_review.number(hits[0]["value"]))
            setting = float(science_review.number(native.get(key)))
            required = {"tin"} if key == "inlet_k" else {"qheater", "heatarea"}
            if not required.issubset(reports):
                raise ValueError("missing report binding")
            if key == "inlet_k":
                measured = scalar(raw, "tin")
            else:
                area = scalar(raw, "heatarea")
                if area <= 0:
                    raise ValueError("invalid heater area")
                mesh_area = native.get("mesh",{}).get("areas_mm2",{}).get("heater")
                if mesh_area is not None:
                    native_area = float(science_review.number(mesh_area))*1e-6
                    checks["heater_area_m2"] = dict(native=native_area,saved=area)
                    if not math.isclose(native_area,area,rel_tol=1e-7):
                        issues.append("heater area: native / saved")
                power = scalar(raw, "qheater")
                heat = scientific_readback.heat(area_m2=area, flux_w_m2=setting,
                                                specified_power_w=power)
                measured = power / area
                checks["heat_balance_W"] = heat["difference_w"]
            checks[key] = dict(source=hits[0], native=setting, saved=measured)
            # Numeric representation only. A difference prompts a read-only check.
            if not math.isclose(paper, setting, rel_tol=1e-7):
                issues.append(key + ": paper / native")
            if not math.isclose(setting, measured, rel_tol=1e-7):
                issues.append(key + ": native / saved")
        except (ValueError, KeyError, TypeError, ArithmeticError) as exc:
            issues.append(key + ": " + str(exc))
    for name, spec in metrics.items():
        try:
            science_review.validate_routes({name:spec}, reports)
            if not spec.get("formula"):
                raise ValueError("need explicit formula")
            value = float(science_review.study_value(raw, spec))
            calculated[name] = value
            if "actual" not in scores.get(name,{}):
                issues.append(name + ": no recorded score; diagnostic only")
                continue
            actual = float(science_review.number(scores[name]["actual"]))
            if not math.isclose(value, actual, rel_tol=1e-12):
                issues.append(name + ": saved / recorded")
        except (ValueError, KeyError, TypeError, ArithmeticError) as exc:
            issues.append(name + ": " + str(exc))
    return dict(status="REVIEW" if issues else "CONSISTENT_ON_CHECKED_VALUES",
                checks=checks, recalculated=calculated, issues=issues,
                scope="scalar reports only; selection, weighting and spatial fields not certified")


def prediction(residuals):
    target = max(sorted(residuals), key=lambda k:abs(float(residuals[k])))
    return dict(target=target, incumbent=dict(residuals),
                test="reduce absolute normalized target error without losing passing metrics")


def evaluate(test, observed):
    old, key = test["incumbent"], test["target"]
    if not observed or old.keys() != observed.keys():
        return dict(result="UNTESTED")
    before = {k:float(science_review.number(float(v))) for k,v in old.items()}
    after = {k:float(science_review.number(float(v))) for k,v in observed.items()}
    lost = sorted(k for k in old if abs(before[k]) < 1 <= abs(after[k]))
    gain = abs(before[key]) - abs(after[key])
    return dict(target=key, gain=gain, lost=lost,
                result="REFUTED_AT_POINT" if lost or gain <= 0 else "SUPPORTED_AT_POINT")


def review(root, folder, contract, doc, report, plan, base, last, row, lines, texts):
    from . import channel_revision, science_workflow as wf
    scope = doc.get("target_figure") or ""
    scoped = [dict(page=r["page"],excerpt=r["excerpt"][len(scope)+1:]) for r in lines]
    conditions = scoped_conditions(texts, doc.get("physics",{}).get("conditions",""),scoped)
    if (plan.get("solver") != "fluent" or doc.get("template_type") != "channel"
            or row["input_sha256"] != last["asset"] or last["asset"] == base["input_sha256"]):
        return dict(status="REVIEW", issues=["no matching rebuilt channel evidence"])
    cfg = channel_revision.candidate(root,doc,report,plan,last["point"])
    built = channel_revision.recorded(folder,contract,last["point"],base,cfg)
    if built["sha256"] != last["asset"]:
        raise ValueError("model and reopened asset differ")
    path = folder / ("build-"+wf.digest([contract,last["point"]])[:24])
    native = wf.read(path/"status.json")
    experiments = design(conditions, native, plan["reports"], doc["metrics"])
    raw = row["readback"]["raw"]
    result = compare(conditions,doc["metrics"],native,plan["reports"],raw,
                     last["scores"],last["events"]["reopen"]=="VERIFIED")
    result.update(experiments=experiments,asset=last["asset"],paper_sha256=report["binding"]["repair_source"]["paper_sha256"],
                  status_digest=wf.digest(native),reports_digest=wf.digest(raw))
    return result

def scoped_conditions(pages, citation, lines=()):
    """Read an explicitly cited conditions page, without pooling validation cases."""
    import unicodedata
    result = paper_conditions(lines)
    if not isinstance(citation,str):
        return result
    locator = re.match(r"(?i)^page\s+([1-9]\d*)\b(?!\s*[-–,])", citation or "")
    if not locator:
        return result
    page = int(locator[1])
    if page > len(pages):
        return result
    text = " ".join(unicodedata.normalize("NFKC", pages[page-1]).split())
    patterns = {
        "inlet_k": r"inlet temperature(?: and pressure)?\s+(?:is|are)(?: set| fixed| maintained)?(?: to| at)?\s+(\d+(?:\.\d+)?)\s*(K)\b",
        "heater": r"uniform heat (?:source|flux)\s+(?:of|is|=)\s*(\d+(?:\.\d+)?)\s*(W/(?:cm|m)2)\b",
    }
    for key, pattern in patterns.items():
        for match in re.finditer(pattern, text, re.I):
            if match[2] not in ("K","W/cm2","W/m2"):
                continue
            scale = 10000 if match[2]=="W/cm2" else 1
            result.setdefault(key,[]).append(dict(value=float(match[1])*scale,
                                                  page=page,text=match[0]))
    return result


def design(conditions, native, reports, metrics=None):
    """Predeclare inexpensive checks before looking at a saved report."""
    tests = []
    for key, binding in (("inlet_k",["tin"]),("heater",["qheater","heatarea"])):
        hits = conditions.get(key,[])
        if len(hits)!=1 or key not in native or not set(binding).issubset(reports):
            continue
        tests.append(dict(condition=key, reports=binding, prediction_SI=hits[0]["value"],
                          native_SI=native[key], action="RECOMPUTE_FROM_REOPENED_REPORTS"))
    for name, spec in sorted((metrics or {}).items()):
        inputs = spec.get("inputs", {})
        if inputs:
            bindings = [dict(role=role, report=item.get("report"), selection=item.get("selection"),
                             unit=item.get("unit")) for role,item in sorted(inputs.items())]
            bound = all(item["report"] in reports and item["selection"] and item["unit"]
                        for item in bindings)
            action = "RECHECK_SELECTION_AND_FORMULA" if bound else "REQUEST_REPORT_BINDING"
            tests.append(dict(action=action, metric=name, inputs=bindings,
                              formula=spec.get("formula"), source=spec.get("source")))
        elif not spec.get("formula"):
            tests.append(dict(action="TRACE_NATIVE_SCALAR_TO_DEFINITION",metric=name,
                              definition=spec.get("definition"),source=spec.get("source"),
                              component=spec.get("component"),unit=spec.get("unit")))
    if not conditions or not native or not reports:
        tests.append(dict(action="REQUEST_MISSING_SOURCE_OR_NATIVE_BINDING"))
    return tests

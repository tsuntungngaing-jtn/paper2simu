"""Local paper labels are leads until the agent checks page, case and units."""

import hashlib
import math
import re


def visual(page, text):
    return (
        not text.strip()
        or bool(page.get_image_info())
        or bool(re.search(r"(?im)^\s*(?:Fig(?:ure)?[.]?|图|Table|表)\s*\d", text))
        or len(page.get_drawings()) >= 3
    )


def _labels(body, spec, name):
    unit = spec.get("unit")
    if not unit or not isinstance(unit, str):
        return
    labels = spec.get("labels") or [name.replace("_", " ")]
    for label in [labels] if isinstance(labels, str) else labels:
        if not isinstance(label, str) or not label.strip():
            continue
        pattern = (
            r"(?<!\w)(?i:" + re.escape(label.strip()) + r")\s*[:=：]?\s*"
            r"([+−-]?(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][+-]?\d+)?)\s*"
            + re.escape(unit)
            + r"(?![\w/²³^·])"
        )
        for match in re.finditer(pattern, body):
            value = float(match[1].replace("−", "-"))
            if math.isfinite(value):
                yield value, match[0], match.start()


_FIG = re.compile(r"(?:fig(?:ure)?\.?|图)\s*(\d+)", re.I)
_SECTION = re.compile(r"\b(?:validation|verification|benchmark)\b|模型验证|验证算例", re.I)


def _scope(text, offset, doc, spec):
    """Attribute the label locally. An unrelated validation table stays a lead."""
    target = spec.get("target_figure", doc.get("target_figure"))
    match = _FIG.search(str(target or doc.get("case_id", "")))
    figure = match[1] if match else str(target or "")
    prefix = text[:offset]
    refs = list(_FIG.finditer(prefix))
    validation = list(_SECTION.finditer(prefix))
    if validation and (not refs or validation[-1].start() > refs[-1].start()):
        if doc.get("source_role") != "validation":
            return "validation"
    if figure and refs and refs[-1][1] != figure:
        return "other_figure"
    return None


def recover(root, doc):
    specs = {
        n: s
        for n, s in doc.get("inputs", {}).items()
        if s.get("unit")
        and (
            s.get("labels")
            or not any(
                item.get("kind") == "reported" and not item.get("exclude")
                for item in s.get("options", [])
            )
        )
    }
    if not specs or not doc.get("paper_file"):
        return {}
    path = root / doc["paper_file"]
    result = {n: {"leads": [], "warnings": []} for n in specs}

    def record(text, page, method):
        for n, spec in specs.items():
            if spec.get("source_pages") and page not in spec["source_pages"]:
                continue
            for value, label, offset in _labels(text, spec, n):
                lead = {
                    "paper_sha256": digest,
                    "page": page,
                    "method": method,
                    "label": label,
                    "value": value,
                    "unit": spec["unit"],
                    "input": n,
                    "case_id": doc.get("case_id") or doc.get("operation_id"),
                }
                blocked = _scope(text, offset, doc, spec)
                if blocked:
                    lead["outside_target"] = blocked
                if lead not in result[n]["leads"]:
                    result[n]["leads"].append(lead)

    def warn(message):
        for row in result.values():
            row["warnings"].append(message)

    try:
        raw = path.read_bytes()
        digest = hashlib.sha256(raw).hexdigest()
        if path.suffix.lower() != ".pdf":
            for page, body in enumerate(raw.decode("utf-8-sig").split("\f"), 1):
                record(body, page, "text")
            return result
        import pymupdf

        with pymupdf.open(stream=raw, filetype="pdf") as pdf:
            for page in pdf:
                number = page.number + 1
                if all(
                    s.get("source_pages") and number not in s["source_pages"]
                    for s in specs.values()
                ):
                    continue
                text = page.get_text()
                record(text, number, "text")
                if visual(page, text):
                    try:
                        tp = page.get_textpage_ocr(
                            dpi=200, full=True, language=doc.get("ocr_language", "eng")
                        )
                        record(page.get_text(textpage=tp), number, "ocr")
                    except (OSError, RuntimeError, ValueError, AttributeError) as exc:
                        warn(
                            f"p{number} OCR unavailable, inspect original figure: {exc}"
                        )
    except (ImportError, RuntimeError, OSError, ValueError) as exc:
        warn(str(exc))
    return result


def candidates(spec, trace):
    """Bind a visually reviewed label to this exact source, input and case."""
    items = list(spec.get("options", []))
    # A reviewed lead cannot be laundered through options with the same page.
    for lead in trace.get("leads", []):
        if lead.get("outside_target"):
            for idx, item in enumerate(items):
                if (item.get("page") == lead["page"] and item.get("value") == lead["value"]
                        and item.get("kind") == "reported"):
                    items[idx] = dict(item, exclude=lead["outside_target"])
    review = spec.get("label_review")
    if review:
        if (
            isinstance(review, dict)
            and isinstance(review.get("lead"), dict)
            and type(review["lead"].get("value")) is float
            and not review["lead"].get("outside_target")
            and review["lead"] in trace.get("leads", [])
            and str(review.get("basis") or "").strip()
            and review.get("verified") is True
        ):
            lead = review["lead"]
            items.append(
                {
                    "kind": "reported",
                    "value": lead["value"],
                    "unit": lead["unit"],
                    "source": f"p{lead['page']} {lead['label']}",
                    "basis": review["basis"],
                    "paper_sha256": lead["paper_sha256"],
                }
            )
            trace["review"] = "MATCHED"
        else:
            trace["review"] = "STALE_OR_INCOMPLETE"
    bounds = spec.get("assumed_range")
    if bounds is None:
        return items, None
    if not isinstance(bounds, dict):
        return items, "INVALID_RANGE"
    low, start, high = (bounds.get(k) for k in ("lower", "initial", "upper"))
    if (
        not all(
            type(x) in (float, int) and math.isfinite(x) for x in (low, start, high)
        )
        or not low <= start <= high
        or low == high
        or (spec.get("positive") and low <= 0)
        or not spec.get("unit")
        or bounds.get("unit") != spec["unit"]
        or not all(
            isinstance(bounds.get(k), str) and bounds[k].strip()
            for k in ("source", "basis")
        )
    ):
        return items, "INVALID_RANGE"
    items.append(
        {
            "kind": "assumption",
            "value": start,
            "unit": spec["unit"],
            "source": bounds["source"],
            "basis": bounds["basis"],
            "bounds": [low, high],
        }
    )
    return items, None


def variable(choice, items, spec, error):
    if (
        error
        or spec.get("assumed_range") is None
        or not choice
        or choice is not items[-1]
    ):
        return None
    return {key: choice[key] for key in ("bounds", "value", "unit", "source", "basis")}

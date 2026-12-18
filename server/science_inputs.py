"""Evidence routing and conditional reconstruction. Never import a past model."""

import json
import math
import re
from pathlib import Path

from .evidence_lookup import retrieve, tokens

ORDER = ("reported", "derived", "digitized", "reference", "history", "assumption")
DOMAINS = {
    "geometry": "geometry dimensions topology 孔径 尺寸 几何",
    "flow": "mass flow inlet friction Reynolds 流量 摩擦 入口",
    "thermal": "heat transfer boundary Nusselt 热阻 换热 热边界",
    "material": "properties density viscosity 物性 密度 黏度",
    "numerics": "mesh convergence 网格 收敛",
    "metric": "validation uncertainty 误差 指标",
    "solver": "Fluent COMSOL API",
    "calibration": "optimization sensitivity 优化 敏感性",
}


def lookup(root, doc, question, domain, depth):
    from .reference_use import page_leads

    query = question + " " + DOMAINS.get(domain, "")
    result = {
        "query": query,
        "domain": domain,
        "level": depth,
        "hits": [],
        "methods": [],
        "warnings": [],
    }
    if depth < 2:
        return result
    from .portable_cards import curated
    matches = curated(question)
    if matches is not None:
        result['hits'] = matches
        if not matches:
            result['fallback'] = '缺匹配版本或接口证据，请核对活动定义'
        return result
    if not tokens(question):
        return result
    paths = []
    for item in doc.get("packs", []):
        if isinstance(item, dict):
            if domain not in item.get("domains", [domain]):
                continue
            item = item["path"]
        paths.append(root / item)
    packs = Path(__file__).resolve().parents[1] / "agent-knowledge/packs"
    folders = {
        "solver": ["Solver-Knowledge"],
        "metric": ["simulation-validation"],
        "calibration": ["experiment-design", "multiobjective-optimization"],
        "numerics": ["simulation-validation", "Solver-Knowledge"],
    }
    for graph in sorted(packs.rglob("knowledge-graph.json")):
        if any(key in str(graph) for key in folders.get(domain, [])):
            paths.append(graph.parent)
    cfd = packs / "CFD-reference"
    if domain in ("geometry", "flow", "thermal", "material", "metric", "numerics", ""):
        paths.append(cfd)
    for pack in dict.fromkeys(paths):
        try:
            if pack == cfd:
                result["page_leads"] = page_leads(pack, question)
            hits = retrieve(pack, question if pack == cfd else query, 3 if depth == 2 else 6)
            for hit in hits:
                result["hits"].append(dict(hit, pack=pack.name))
        except (OSError, ValueError, KeyError, TypeError, AttributeError) as exc:
            result["warnings"].append(f"{pack.name}: {exc}")
    # Preserve contradictory passages even if a large pack dominates lexical matches.
    terms = tokens(question)

    def rank(hit):
        overlap = terms & tokens(
            str(hit.get("summary", "")) + str(hit.get("keywords", ""))
        )
        return -len(overlap)

    hits = sorted([h for h in result["hits"] if rank(h)<0 or terms & tokens(str(h.get("chapter","")))], key=rank)
    chosen = []
    for role in ("direct", "conflict", "condition"):
        item = next((h for h in hits if h["relation"] == role), None)
        if item:
            chosen.append(item)
    result["hits"] = (chosen + [h for h in hits if h not in chosen])[
        : 3 if depth == 2 else 8
    ]
    for row in doc.get("experience", []):
        if (
            row.get("status") in ("reviewed", "verified")
            and row.get("source")
            and row.get("method")
            and row.get("domain") == domain
            and terms & tokens(row["method"] + " " + row.get("keywords", ""))
        ):
            result["methods"].append(
                {k: row.get(k) for k in ("method", "source", "scope")}
            )
    if not result["hits"] and not result["methods"]:
        result["fallback"] = (
            "核查原图及补充材料，按任务范围检索厂商文档或论文，再判断可否作条件假设"
        )
    return result


def reconstruct(root, doc):
    from .reference_use import rank_options

    from .source_recovery import candidates, recover, variable

    recovered = recover(root, doc)
    decisions, searches, values = {}, {}, {}
    for name, spec in doc.get("inputs", {}).items():
        options, rejected = [], []
        trace = recovered.get(name, {})
        items, error = candidates(spec, trace)
        if error:
            rejected.append({"reason": error, "range": spec["assumed_range"]})
        for item in items:
            reason = None
            if (
                not str(item.get("source") or "").strip()
                or item.get("kind") not in ORDER
                or item.get("value") in (None, "")
            ):
                reason = "缺少值、来源或证据类型"
            elif item.get("exclude"):
                reason = item["exclude"]
            elif item.get("unit", spec.get("unit")) != spec.get("unit"):
                reason = "先换算至统一单位"
            elif type(item["value"]) is float and not math.isfinite(item["value"]):
                reason = "非有限数"
            elif spec.get("positive") and (
                type(item["value"]) not in (float, int) or item["value"] <= 0
            ):
                reason = "违反已声明的正值约束"
            elif item["kind"] != "reported" and not item.get("basis"):
                reason = "缺推导或适用依据"
            if reason:
                rejected.append(dict(item, reason=reason))
            else:
                options.append(item)
        options.sort(key=lambda v: ORDER.index(v["kind"]))
        conflict = len({str(v["value"]) for v in options}) > 1
        if spec.get("question") and not spec.get("domain"):
            spec = dict(spec, domain="metric")
        depth = (
            4
            if conflict
            else 3
            if rejected or not options
            else min(2, ORDER.index(options[0]["kind"]))
        )
        if depth >= 2:
            searches[name] = lookup(
                root, doc, spec.get("question") or name, spec.get("domain", ""), depth
            )
        review = rank_options(spec, options, searches.get(name, {}).get("hits", []))
        choice = options[0] if options else None
        decisions[name] = {
            "source_trace": trace,
            "variable": variable(choice, items, spec, error),
            "reference_use": review,
            "selected": choice,
            "alternatives": options[1:],
            "rejected": rejected,
            "unit": spec.get("unit"),
            "level": depth,
            "rationale": spec.get("rationale"),
            "conditional": bool(choice and (conflict or rejected or depth >= 2)),
        }
        if choice:
            values[name] = choice["value"]
    return decisions, searches, values


def scan(root, doc):
    """Page and caption candidates, never infer a dimension from a caption match."""
    if not doc.get("paper_file"):
        return {}
    graphics = set()
    path = root / doc["paper_file"]
    try:
        if path.suffix.lower() == ".pdf":
            import pymupdf

            with pymupdf.open(path) as pdf:
                from .source_recovery import visual

                pages = []
                for page in pdf:
                    pages.append(page.get_text())
                    if visual(page, pages[-1]):
                        graphics.add(page.number + 1)
        else:
            pages = path.read_text(encoding="utf-8-sig").split("\f")
    except (ImportError, RuntimeError, OSError, ValueError) as exc:
        return {"reader": [str(exc)]}
    result = {}
    for n, body in enumerate(pages, 1):
        label = f"p{n}"
        result.setdefault("pages", []).append(label)
        if not body.strip() or n in graphics:
            result.setdefault("visual", []).append(label)
        for kind, title in (
            ("figures", "Fig(?:ure)?[.]?|图"),
            ("tables", "Table|表"),
            ("appendices", "Appendix|附录"),
        ):
            for m in re.finditer(
                rf"(?im)^\s*(?:{title})\s*([A-Z]?\d+(?:[.-]\d+)*|[A-Z]\b)", body
            ):
                result.setdefault(kind, []).append(label + "/" + m[1])
    return result


def coverage(doc, found=None):
    gaps = []
    for section, entries in doc.get("inventory", {}).items():
        if not entries:
            gaps.append(section)
        for key, record in entries.items():
            if not record or not (record.get("evidence") or record.get("na_reason")):
                gaps.append(f"{section}/{key}")
    for section, keys in (found or {}).items():
        for key in keys:
            if key not in doc.get("inventory", {}).get(section, {}):
                gaps.append(f"{section}/{key}")
    if not doc.get("inventory"):
        gaps.append("建立正文、图表、附录清单")
    return gaps


def topology(model):
    required = model.get("required", [])
    missing = [n for n in required if not model.get("built", {}).get(n)]
    if not required:
        missing.append("列出本工况必要区域、物理设置与耦合")
    graph = {}
    for a, b in model.get("links", []):
        if model.get("built", {}).get(a) and model.get("built", {}).get(b):
            graph.setdefault(a, set()).add(b)
    for start, end in model.get("routes", []):
        queue, seen = [start], set()
        while queue:
            node = queue.pop()
            if node not in seen:
                seen.add(node)
                queue.extend(graph.get(node, ()))
        if end not in seen or not model.get("built", {}).get(start):
            missing.append(f"{start} → {end}")
    return missing


def render(root, doc, values):
    """Produce the actual JSON handoff, preserving numeric types. No eval or shell."""
    if not doc.get("template"):
        return values

    def bind(node):
        if isinstance(node, dict):
            if set(node) == {"$input"}:
                return values[node["$input"]]
            return {k: bind(v) for k, v in node.items()}
        if isinstance(node, list):
            return [bind(x) for x in node]
        return node

    return bind(json.loads((root / doc["template"]).read_text(encoding="utf-8-sig")))

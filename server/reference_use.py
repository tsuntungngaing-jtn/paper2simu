"""Reference pages inform conditional inputs. They never supply paper constants."""

import json
import re

ALIASES = {
    "水力直径": "hydraulic diameter",
    "湿周": "wetted perimeter",
    "热阻": "thermal resistance",
    "温度平均": "mean temperature",
    "平均温度": "mean temperature",
    "热流": "heat flux",
    "能量守恒": "energy balance",
    "质量守恒": "mass conservation",
    "流量": "mass flow",
    "入口段": "entrance region",
    "充分发展": "fully developed",
    "压降": "pressure drop",
    "控制体": "control volume",
    "边界条件": "boundary conditions",
    "换热系数": "heat transfer coefficient",
    "有限体积": "finite volume",
    "离散": "discretization",
    "通量": "fluxes",
}


def page_leads(pack, question):
    def read(name):
        return json.loads((pack / name).read_bytes())

    index = {s["id"]: s for s in read("source-index.json")["sources"]}
    valid = {
        s["id"]
        for s in read("knowledge-graph.json")["sources"]
        if re.fullmatch("[a-f0-9]{64}", s.get("sha256", ""))
        and index.get(s["id"], {}).get("sha256") == s["sha256"]
    }
    query = question.lower().replace("_", " ")
    terms = {term for alias, term in ALIASES.items() if alias in query}
    rows = []
    for source, page, method, topics in read("topics.json"):
        matched = [t for t in topics if t in terms or t in query]
        if source in valid and matched:
            rows.append(
                {
                    "book": index[source]["title"],
                    "source_sha256": index[source]["sha256"],
                    "pdf_page": page,
                    "method": method,
                    "topics": matched,
                    "use": "locator_only",
                }
            )
    rows.sort(key=lambda r: (-len(r["topics"]), r["method"] != "native", r["pdf_page"]))
    result = {}
    for row in rows:
        result.setdefault(row["source_sha256"], row)
    return list(result.values())[:4]


def rank_options(spec, options, hits):
    """Break ties only within the best evidence class using explicit page reviews."""
    if not options:
        return {"status": "MISSING"}
    top = options[0]["kind"]
    if (
        spec.get("prefer")
        and spec.get("rationale")
        and any(x["kind"] == top and x["source"] == spec["prefer"] for x in options)
    ):
        options.sort(
            key=lambda x: not (x["kind"] == top and x["source"] == spec["prefer"])
        )
        return {"status": "EXPLICIT_PREFERENCE", "source": options[0]["source"]}
    matched, unmatched = [], []
    for item in options:
        review = item.get("review")
        if not isinstance(review, dict):
            continue
        if (
            item["kind"] == top
            and top in ("reference", "assumption")
            and review.get("status") == "verified"
            and str(review.get("applicability") or "").strip()
            and review.get("locator")
            and type(review.get("value")) is type(item["value"])
            and review.get("value") == item["value"]
            and review.get("unit") == spec.get("unit")
            and any(
                h["relation"] == "direct"
                and review["locator"] == h.get("locator", h.get("page"))
                and all(
                    h.get(k) and h[k] == review.get(k)
                    for k in ("pack", "id", "source_sha256")
                )
                for h in hits
            )
        ):
            matched.append(item)
        else:
            unmatched.append(item["source"])
    if matched:
        options.remove(matched[0])
        options.insert(0, matched[0])
    return {
        "status": "REVIEW_APPLIED" if matched else "NO_REVIEW_APPLIED",
        "review": matched[0]["review"] if matched else None,
        "unused": unmatched,
    }

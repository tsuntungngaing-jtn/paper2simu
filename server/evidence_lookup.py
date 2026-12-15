"""Read-only textbook2skill lookup and scoped recall. No solver dependencies."""
import argparse
import json
import os
import re
from collections import Counter
from pathlib import Path

# Query expansion only. An alias never asserts physical equivalence.
TOPICS = {
    "inlet": ("入口", "雷诺", "湿周", "水力直径", "re", "hydraulic diameter", "reynolds number"),
    "balance": ("支路", "质量", "守恒", "流量", "控制体", "通量", "mass flow", "control volume", "fluxes"),
    "thermal": ("热覆盖", "热阻", "加热", "热流", "换热", "nu", "nusselt number", "heat flux"),
    "properties": ("黏度", "粘度", "温变", "viscosity"),
}


def tokens(text):
    text = text.casefold()
    words = re.findall(r"[a-z0-9_]+|[一-鿿]+", text)
    terms = set(words)
    for word in words:
        if word[0] >= "一":
            terms.update(word[i:i+2] for i in range(len(word)-1))
    for topic, aliases in TOPICS.items():
        if any(a in terms or (len(a)>2 and a in text) for a in aliases):
            terms.add("topic:"+topic)
    return terms


def retrieve(pack, query, limit=6):
    root = Path(pack)
    graph = json.loads((root/"knowledge-graph.json").read_text(encoding="utf-8-sig"))
    index = json.loads((root/"source-index.json").read_text(encoding="utf-8-sig"))
    sources = {s["id"]:s for s in index["sources"]}
    valid = {s["id"] for s in graph["sources"] if re.fullmatch("[0-9a-f]{64}", s.get("sha256") or "")
             and sources.get(s["id"], {}).get("sha256") == s["sha256"]}
    evidence = {e["id"]:e for e in graph["evidence"] if e["source_id"] in valid
                and e["status"] != "blocked"}
    terms = tokens(query)
    def score(obj, keys):
        common = terms & tokens(" ".join(str(obj.get(k,"")) for k in keys))
        return sum(1 if t.startswith("topic:") else 2 for t in common)
    direct = {i:score(e, ("summary","chapter","keywords")) for i,e in evidence.items()}
    nodes = {n["id"]:n for n in graph["nodes"] if n["status"] != "blocked"}
    weights = Counter()
    for i,n in nodes.items():
        weights[i] = score(n, ("id","title")) + max(
            (direct.get(j,0) for j in n["evidence_ids"]), default=0)
    for _ in range(2):
        prior = weights.copy()
        for edge in graph["edges"]:
            a,b = edge["from"],edge["to"]
            if edge["status"]=="blocked" or a not in nodes or b not in nodes:
                continue
            for x,y in ((a,b),(b,a)):
                weights[y] = max(weights[y], prior[x]/2)
    for i,n in nodes.items():
        for j in n["evidence_ids"]:
            if j in direct:
                direct[j] = max(direct[j],weights[i])
    hits = []
    for j in sorted(direct,key=lambda i:(-direct[i],i)):
        if direct[j]:
            e = evidence[j]
            hits.append(dict(e,book=sources[e["source_id"]]["title"],source_sha256=sources[e["source_id"]]["sha256"],use="verify_original_page"))
    return hits[:limit]


def recall(path, scope):
    """Only exact-context records. Supersession is local to this scope."""
    keys = ("paper_id","case_id","model_sha256","contract_sha256","solver_build","route")
    if not all(scope.get(k) for k in keys) or not all(
            re.fullmatch("[0-9a-f]{64}",scope[k]) for k in keys[2:4]):
        return []
    rows = {}
    retired = set()
    with Path(path).open(encoding="utf-8-sig") as stream:
        for line in stream:
            if not line.strip():
                continue
            row = json.loads(line)
            if all(scope[k] == row.get(k) for k in keys):
                if row["id"] in rows:
                    raise ValueError("duplicate memory id")
                rows[row["id"]] = row
                retired.update(row.get("supersedes",[]))
    return [row for i,row in rows.items() if i not in retired]


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("query")
    p.add_argument("--pack", action="append", default=[])
    p.add_argument("--memory")
    p.add_argument("--scope")
    args = p.parse_args()
    result = {"authority":"reference_only","hits":[],"memory":[],"warnings":[]}
    bundled = Path(__file__).resolve().parents[1]/"agent-knowledge"/"packs"/"Paper2Simu-Solver-Knowledge-r2"
    packs = list(args.pack)
    if os.getenv("P2S_TEXTBOOK_PACK"):
        packs.append(os.environ["P2S_TEXTBOOK_PACK"])
    if bundled.is_dir():
        packs.append(str(bundled))
    for pack in dict.fromkeys(packs):
        try:
            for hit in retrieve(pack,args.query):
                result["hits"].append(dict(hit,pack=Path(pack).name))
        except (OSError,ValueError,KeyError,TypeError,AttributeError) as exc:
            result["warnings"].append(f"{Path(pack).name}: {type(exc).__name__}")
    if args.memory and args.scope:
        try:
            scope = json.loads(Path(args.scope).read_text(encoding="utf-8-sig"))
            result["memory"] = recall(args.memory, scope)
        except (OSError,ValueError,KeyError,TypeError,AttributeError) as exc:
            result["warnings"].append(f"memory: {type(exc).__name__}")
    print(json.dumps(result,ensure_ascii=False,indent=2))


if __name__ == "__main__":
    main()

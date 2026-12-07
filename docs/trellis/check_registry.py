"""Validate development identifiers and compare them with a trusted previous revision."""
from __future__ import annotations

import argparse
import datetime
import json
from pathlib import Path
import re
import subprocess


HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
REGISTRY = "docs/trellis/registry.json"
NUMBERED = re.compile(r"(ST|RT|DT|AC|VIEW|SPEC|TR|TR-AC|TEST|ARC)-(?!000)\d{3}\Z")
DATED = re.compile(r"(ART|EV|INC|DEC)-(\d{8})-(?!000)\d{3}\Z")
AGENT = re.compile(r"A0[0-9]\Z")


def entries(registry):
    return [*registry["stations"], *registry["routes"], *registry.get("records", [])]


def bindings(registry):
    return {r["id"]: (r["name"], r.get("binding")) for r in entries(registry)}


def validate(registry, previous=None):
    rows = entries(registry)
    names = bindings(registry)
    if len(rows) != len(names):
        raise ValueError("duplicate identifier")
    for row in rows:
        identity = row["id"]
        dated = DATED.fullmatch(identity)
        if dated:
            datetime.datetime.strptime(dated[2], "%Y%m%d")
        elif not (AGENT.fullmatch(identity) or NUMBERED.fullmatch(identity)):
            raise ValueError(f"invalid identifier {identity}")
        if not row["name"].strip():
            raise ValueError(f"missing permanent meaning for {identity}")
        for key in ("refs", "depends_on", "common_entry", "common_exit", "via", "conditional"):
            for target in row.get(key, []):
                if target not in names:
                    raise ValueError(f"{identity}: unresolved {key} reference {target}")
                if key in ("common_entry", "common_exit", "via", "conditional") and not target.startswith("ST-"):
                    raise ValueError(f"{identity}: invalid route station {target}")
        if "role" in row and (row["role"] not in names or not AGENT.fullmatch(row["role"])):
            raise ValueError(f"{identity}: unregistered agent")
        if row.get("source") and not (ROOT / row["source"]).is_file():
            raise ValueError(f"{identity}: missing source {row['source']}")
        if row.get("binding") and not re.fullmatch(r"[0-9a-f]{64}",row["binding"]):
            raise ValueError(f"{identity}: invalid content commitment")
    graph = {r["id"]: r.get("depends_on", []) for r in rows}
    done = set()

    def visit(node, active):
        if node in active:
            raise ValueError(f"dependency cycle at {node}")
        if node in done:
            return
        for dependency in graph[node]:
            if node.partition("-")[0] != dependency.partition("-")[0]:
                raise ValueError(f"invalid dependency type for {node}: {dependency}")
            visit(dependency, active | {node})
        done.add(node)

    for identity in graph:
        visit(identity, set())
    if previous:
        for identity, binding in bindings(previous).items():
            if names.get(identity) != binding:
                raise ValueError(f"deleted or reassigned identifier {identity}")
    return len(rows)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--base", required=True, help="trusted previous commit or protected base ref")
    args = parser.parse_args()
    commit = subprocess.check_output(["git","rev-parse","--verify","--end-of-options",
                                      args.base+"^{commit}"],cwd=ROOT,text=True).strip()
    old = json.loads(subprocess.check_output(["git","show",commit+":"+REGISTRY],cwd=ROOT))
    current = json.loads((ROOT/REGISTRY).read_bytes())
    print(f"{validate(current, old)} unique identifiers validated against {commit}")


if __name__ == "__main__":
    main()

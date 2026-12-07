"""Offline rendering of reviewed metro observations and retained progress exports.

Inputs are explicit files. This development viewer has no solver/host imports.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import re
from pathlib import Path


def verified_json(source, digest):
    raw = Path(source).read_bytes()
    if hashlib.sha256(raw).hexdigest() != digest:
        raise ValueError("retained evidence digest mismatch")
    return json.loads(raw)


def bind_export(snapshot, binding):
    """Attach a narrowly selected, digest-pinned existing export to its reviewed scope."""
    data = verified_json(binding["file"], binding["sha256"])
    eid = binding["evidence"]
    if snapshot["evidence"][eid]["sha256"] != binding["sha256"]:
        raise ValueError("evidence index mismatch")
    kind = binding["kind"]
    if kind == "agent-progress":
        if (data.get("task_id") != binding["task_id"] or data.get("plan_sha256") != binding["plan_sha256"]
                or data.get("journal_sha256") != binding["journal_sha256"]
                or data.get("source_status") != "STRUCTURAL_RECORDS_ONLY"):
            raise ValueError("Agent Progress task, plan or journal mismatch")
        # The E1–E4 columns in the standalone exporter are explicitly UNKNOWN.
        columns = ("E1_actual_invocation", "E2_actual_execution", "E3_actual_contribution", "E4_independent_verification")
        rows = []
        for item in data["roles"]:
            if not re.fullmatch(r"A0[0-9]", item["role"]):
                raise ValueError("unknown agent role")
            counts = {}
            for key in ("planned", "dispatch_recorded", "outputs_recorded", "adoptions_recorded"):
                count = item[key]
                if type(count) is not int or count < 0:
                    raise ValueError("invalid structural role count")
                counts[key] = count
            rows.append({"role": item["role"], **counts, **{key: "UNKNOWN" for key in columns}})
        snapshot["agent_progress"] = {k: data[k] for k in ("plan_sha256", "journal_sha256", "source_status")}
        snapshot["agent_progress"]["roles"] = rows
    elif kind == "pc10-progress":
        if (data.get("schema") != "pc10-production-progress/1" or data.get("evidence_status") != "ORIGINAL_LEDGER_READBACK"
                or data["case_id"] != snapshot["case"] or snapshot["period"] != "historical"):
            raise ValueError("archived original-ledger case readback required")
        rows = [r for r in data["operations"] if r["operation_id"] == snapshot["operation"]]
        if len(rows) != 1:
            raise ValueError("operation absent or ambiguous")
        for key, station in [("native_terminal","ST-014"), ("comparable_result","ST-016")]:
            state = {"OBSERVED":"REPORTED_PASS","NOT_RUN":"NOT_RUN","UNVERIFIED":"UNKNOWN"}[rows[0][key]]
            if station in snapshot["stations"]:
                raise ValueError("conflicting observation; reconcile sources first")
            snapshot["stations"][station] = {"state":state,"note":"Archived PC10 Progress field " + key,
                                              "evidence":[eid]}
    elif kind == "trace":
        # Select a known original span without copying tool payloads or worker identity.
        events = data if isinstance(data,list) else [data]
        matches = [e for e in events if e.get("case_id") == snapshot["case"]
                   and e.get("operation_id") == snapshot["operation"] and e.get("event_id") == binding["event_id"]
                   and e.get("trace_id") == binding["trace_id"] and e.get("span_id") == binding["span_id"]]
        if len(matches) != 1:
            raise ValueError("exact TRACE span missing or ambiguous")
        snapshot["evidence"][eid]["locator"] = "TRACE event {} / span {}".format(binding["event_id"],binding["span_id"])
    else:
        raise ValueError("unsupported export type")


def task_board(directory):
    """Read canonical, generated Trellis task metadata and the PRD acceptance table."""
    result = []
    dimensions = dict(IMPLEMENTATION_STATUS="implementation", OFFLINE_TEST_STATUS="offline", DEPLOYMENT_STATUS="deployment",
                      FIELD_EXECUTION_STATUS="field", SCIENTIFIC_ACCEPTANCE_STATUS="scientific")
    for file in sorted(Path(directory).glob("*/task.json")):
        task = json.loads(file.read_bytes())
        tid = task["id"].upper()
        if not re.fullmatch(r"DT-\d{3}",tid):
            continue
        prd = file.with_name("prd.md")
        row = {"id":tid, "title":task["title"], "development":task.get("status","UNKNOWN")}
        if prd.is_file():
            for line in prd.read_text(encoding="utf-8").splitlines():
                cells = [v.strip() for v in line.strip("|").split("|")]
                if len(cells) == 2 and cells[0] in dimensions:
                    row[dimensions[cells[0]]] = cells[1]
            row["prd_sha256"] = hashlib.sha256(prd.read_bytes()).hexdigest()
        result.append(row)
    return result


def validate_bundle(bundle, registry):
    station_ids = {s["id"] for s in registry["stations"]}
    route_stations = {r["id"]:set(r["common_entry"]+r["via"]+r["common_exit"]+r["conditional"]) for r in registry["routes"]}
    ids, scopes = set(), set()
    for s in bundle["snapshots"]:
        scope = tuple(s[k] for k in ("deployment","route","case","profile","operation"))
        if (s.get("schema") != "p2s-metro-snapshot/2" or s["id"] in ids or scope in scopes
                or s["period"] not in ("current","historical") or not all(isinstance(x,str) and x for x in scope)):
            raise ValueError("invalid or duplicate snapshot identity")
        ids.add(s["id"])
        scopes.add(scope)
        allowed = route_stations[s["route"]]
        for eid, item in s["evidence"].items():
            if not re.fullmatch(r"EV-\d{8}-\d{3}", eid) or not item.get("title") or not item.get("locator"):
                raise ValueError("invalid evidence index")
            if item.get("sha256") is not None and not re.fullmatch(r"[0-9a-f]{64}",item["sha256"]):
                raise ValueError("invalid digest")
        for st,v in s["stations"].items():
            if st not in station_ids & allowed or v["state"] not in registry["states"] or not v["note"]:
                raise ValueError("invalid route station")
            if v["state"] not in ("UNKNOWN","NOT_RUN") and not v.get("evidence"):
                raise ValueError("unreferenced observation")
            if not set(v.get("evidence",[])) <= s["evidence"].keys() or not set(v.get("upstream",[])) <= allowed - {st}:
                raise ValueError("unresolved observation dependency or evidence")
            if v["state"] in ("PASS","RUNNING") and (s["period"]!="current" or not (v.get("observed_at") or s.get("observed_at"))
                    or not any(s["evidence"][e].get("sha256") for e in v["evidence"])):
                raise ValueError("current positive observation requires a timed and digest-pinned source")
        for key,expected in (("failed","FAIL"),("unmet","BLOCKED"),("not_reached","NOT_REACHED")):
            target = s.get("first",{}).get(key)
            if target is not None and s["stations"].get(target,{}).get("state") != expected:
                raise ValueError("unsupported first-condition claim")


def render(bundle, registry, template):
    validate_bundle(bundle,registry)
    for element, value in (("registry", registry), ("bundle",bundle)):
        encoded = json.dumps(value, ensure_ascii=True, separators=(",",":")).replace("<",r"\u003c")
        pattern = r'(<script type="application/json" id="'+element+r'">).*?(</script>)'
        template, count = re.subn(pattern, lambda m:m[1]+encoded+m[2], template, flags=re.S)
        if count != 1:
            raise ValueError("unexpected template")
    return template


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("input",type=Path,help="reviewed JSON bundle; optional local bindings per snapshot")
    parser.add_argument("output",type=Path,help="new standalone HTML file")
    args=parser.parse_args()
    here = Path(__file__).resolve().parent
    bundle = json.loads(args.input.read_bytes())
    if "tasks_root" in bundle:
        bundle["task_board"] = task_board(bundle.pop("tasks_root"))
    for s in bundle["snapshots"]:
        for b in s.pop("bindings",[]):
            bind_export(s,b)
    html = render(bundle,json.loads((here/"registry.json").read_bytes()),(here/"metro.html").read_text(encoding="utf-8"))
    with args.output.open("x",encoding="utf-8",newline="\n") as output:
        output.write(html)


if __name__ == "__main__":
    main()

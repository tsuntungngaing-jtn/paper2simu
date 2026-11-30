"""Read-only progress projection. Never dispatches, authenticates or admits work."""
from __future__ import annotations

import argparse
from collections import Counter
from datetime import datetime, timezone
import hashlib
from html import escape
import json
from pathlib import Path
import re
import time
from tempfile import NamedTemporaryFile

from server.journal_anchor import require_anchor
from server.readonly_dispatch import KINDS, _file_identity, _read, project, snapshot
from server.revision_transactions import active_segment
from server.review_authority import content_digest
from server.task_liveness import validate_nodes, verify_completion_receipt

ROLES = {
    "A00": "Orchestrator", "A01": "Paper reader", "A02": "Documentation expert",
    "A03": "Physics reviewer", "A04": "Native executor", "A05": "Supervisor",
    "A06": "Recovery agent", "A07": "Independent acceptance",
    "A08": "Recorder", "A09": "Experiment designer",
}
WORK = {"work_completed", "work_blocked", "work_unblocked"}
TRIAL = {"submission_started", "submitted", "job_observed", "evaluated"}
SAFE_ID = re.compile(r"[A-Za-z0-9_.:-]{1,200}\Z")


def _safe_id(value):
    return value if isinstance(value, str) and SAFE_ID.fullmatch(value) else "UNKNOWN"


def _timestamp(value):
    if not isinstance(value, str):
        return "UNKNOWN"
    try:
        stamp = datetime.fromisoformat(value.replace("Z", "+00:00"))
        return stamp.astimezone(timezone.utc).isoformat(timespec="seconds") if stamp.tzinfo else "UNKNOWN"
    except (ValueError, OverflowError):
        return "UNKNOWN"


def build_view(plan, events, journal_sha256):
    """Structural replay only; not trusted receipt replay or current liveness."""
    if not validate_nodes(plan):
        raise ValueError("strict reviewed plan shape required")
    if any(e.get("event") == "revision_activated" for e in events):
        raise ValueError("approved revision history required; standalone view refuses activation")
    digest = content_digest(plan)
    dispatch = project(plan, events, require_bindings=True)
    nodes = {n["id"]: n for n in plan["work_nodes"]}
    rows = {}
    for node_id, n in nodes.items():
        d = dispatch["dispatches"].get(node_id, {})
        rows[node_id] = {
            "node_id": _safe_id(node_id), "role": n["owner_role"],
            "scope": n["operation_scope"],
            "dependencies": [_safe_id(k) for k in n["depends_on"]],
            "dispatch_state": d.get("state", "NO_DISPATCH_RECORD"),
            "dispatch_id": _safe_id(d["identity"][0]) if d else "UNKNOWN",
            "thread_id": _safe_id(d["identity"][2]) if d else "UNKNOWN",
            "work_state": "NO_WORK_RECORD", "artifact_count": len(d.get("artifacts", {})),
            "recorded_adoptions": 0, "independent_verification": "UNKNOWN",
        }
    edges = []
    for producer, consumer, artifact in dispatch["handoffs"].values():
        origin = next((key for key, d in dispatch["dispatches"].items() if d["identity"][0] == producer), None)
        target = next((key for key, d in dispatch["dispatches"].items() if d["identity"][0] == consumer), None)
        if origin is not None and target is not None:
            rows[origin]["recorded_adoptions"] += 1
            edges.append({"producer": _safe_id(origin), "consumer": _safe_id(target), "artifact": _safe_id(artifact),
                          "status": "STRUCTURALLY_LINKED_NOT_AUTHENTICATED"})
    seen = {}
    timeline = []
    unmapped = Counter()
    for event in events:
        kind = event.get("event")
        if not isinstance(kind, str):
            raise ValueError("invalid event kind")
        event_id = event.get("event_id")
        if isinstance(event_id, str) and event_id:
            encoded = content_digest(event)
            if event_id in seen:
                if seen[event_id] != encoded:
                    raise ValueError("conflicting event identity")
                continue
            seen[event_id] = encoded
        node_id = event.get("node_id")
        if kind in WORK:
            n = nodes.get(node_id)
            if (n is None or event.get("revision_binding") != n["revision_binding"]
                    or event.get("task_id") != plan["task_id"]
                    or event.get("plan_sha256") != digest
                    or not event.get("evidence_refs")
                    or (kind == "work_completed" and not event.get("review_receipt"))):
                unmapped["unbound_work"] += 1
                continue
            rows[node_id]["work_state"] = {
                "work_completed": "COMPLETION_RECORDED_UNVERIFIED",
                "work_blocked": "BLOCKER_RECORDED",
                "work_unblocked": "UNBLOCK_RECORDED_UNVERIFIED",
            }[kind]
        if kind not in KINDS | WORK | TRIAL:
            unmapped["other_event"] += 1
            continue
        if kind in TRIAL and (event.get("task_id") != plan["task_id"]
                              or event.get("plan_sha256") != digest):
            unmapped["unbound_trial"] += 1
            continue
        bound = nodes.get(node_id) if kind in KINDS | WORK else None
        timeline.append({
            "event": kind, "event_id": _safe_id(event_id),
            "node_id": _safe_id(node_id) if bound else "UNKNOWN",
            "role": bound["owner_role"] if bound else "UNKNOWN",
            "timestamp": _timestamp(event.get("timestamp_utc")),
            "operation_id": _safe_id(event.get("operation_id")),
            "job_id": _safe_id(event.get("job_id")),
            "runtime_id": _safe_id(event.get("runtime_id")),
            "receipt_id": _safe_id(event.get("receipt_id")),
        })
    roles = []
    for role, label in ROLES.items():
        items = [n for n in rows.values() if n["role"] == role]
        roles.append({
            "role": role, "label": label, "planned": len(items),
            "dispatch_recorded": sum(n["dispatch_state"] != "NO_DISPATCH_RECORD" for n in items),
            "outputs_recorded": sum(n["dispatch_state"] == "OUTPUT_RECORDED" for n in items),
            "adoptions_recorded": sum(n["recorded_adoptions"] for n in items),
            "completion_recorded": sum(n["work_state"] == "COMPLETION_RECORDED_UNVERIFIED" for n in items),
            "applicability": "PLANNED" if items else "NOT_IN_THIS_PLAN",
            "E1_actual_invocation": "UNKNOWN",
            "E2_actual_execution": "UNKNOWN",
            "E3_actual_contribution": "UNKNOWN",
            "E4_independent_verification": "UNKNOWN",
        })
    return {
        "task_id": _safe_id(plan.get("task_id")),
        "plan_sha256": digest, "journal_sha256": journal_sha256,
        "nodes": list(rows.values()), "roles": roles, "timeline": timeline, "edges": edges,
        "unmapped": dict(unmapped), "input_event_count": len(events),
        "source_status": "STRUCTURAL_RECORDS_ONLY",
        "host_authenticity_verified": False, "scientific_acceptance": "NOT_ASSESSED",
        "native_execution_authorized": False,
        "snapshot_at_utc": datetime.now(timezone.utc).isoformat(timespec="seconds"),
    }


def read_view(plan_path, journal_path):
    plan_path = Path(plan_path)
    before = plan_path.read_bytes()
    plan = json.loads(before.decode("utf-8-sig"))
    digest, events = snapshot(Path(journal_path))
    if plan_path.read_bytes() != before:
        raise ValueError("plan changed during snapshot")
    return build_view(plan, events, digest)


def read_verified_revision_view(plan, journal, *, history, root, index, authority, anchor):
    """Replay with a trusted host context. Standalone CLI cannot issue authority."""
    path = Path(journal).resolve(strict=True)
    identity = _file_identity(path.stat())
    raw, events = _read(path)
    require_anchor(anchor, task_id=plan["task_id"], genesis_sha256=history.initial_plan_sha256,
                   raw=raw, events=events, identity=identity, authority=authority)
    state = active_segment(history, events, root, index, authority)
    if content_digest(plan) != state["active_plan_sha256"]:
        raise ValueError("inactive plan cannot be projected as current")
    for event in state["events"]:
        if event["event"] == "work_completed":
            if event.get("task_id") != plan["task_id"]:
                raise ValueError("completion task mismatch")
            verify_completion_receipt(plan, event, root, index, authority)
    if _file_identity(path.stat()) != identity or path.read_bytes() != raw:
        raise ValueError("journal changed during revision replay")
    view = build_view(plan, state["events"], anchor.journal_sha256)
    view["revision_replay"] = {
        "status": "APPROVED_REPLAY",
        "retired_plan_sha256": [item["plan_sha256"] for item in state["retired"]],
    }
    return view


def _table(headers, rows):
    def cell(v):
        return escape(str(v))
    return "<table><thead><tr>" + "".join("<th>"+cell(h)+"</th>" for h in headers) + "</tr></thead><tbody>" + "".join(
        "<tr>" + "".join("<td>"+cell(v)+"</td>" for v in row) + "</tr>" for row in rows
    ) + "</tbody></table>"



def _visual_roles(view):
    """Graphical record coverage, not measured agent completion."""
    html = '<section class="cards">'
    for r in view["roles"]:
        n = r["planned"]
        label = escape(r["role"] + " · " + r["label"])
        html += '<article class="role-card"><strong>'+label+'</strong>'
        if not n:
            html += '<p class="muted">Not in this plan</p></article>'
            continue
        for name, value in (("Dispatch recorded", r["dispatch_recorded"]),
                            ("Output recorded", r["outputs_recorded"]),
                            ("Completion recorded (unverified)", r["completion_recorded"])):
            width = 100 * min(value, n) / n
            html += '<div class="bar-label">'+name+' <b>'+str(value)+'/'+str(n)+'</b></div>'
            html += '<div class="meter"><span style="width:'+str(width)+'%"></span></div>'
        html += '<p class="muted">E1–E4: UNKNOWN · '+str(r["adoptions_recorded"])+' recorded adoption edge(s)</p></article>'
    return html + '</section>'


def _visual_timeline(view):
    """Plot actual recorded timestamps as dots; never estimate durations."""
    points = [e for e in view["timeline"][-200:] if e["timestamp"] != "UNKNOWN"]
    if not points:
        return '<p class="muted">No mapped offset-aware timestamps; time plot unavailable.</p>'
    stamps = [datetime.fromisoformat(e["timestamp"]).timestamp() for e in points]
    lo, hi = min(stamps), max(stamps)
    roles = list(ROLES) + ["UNKNOWN"]
    height = 30+len(roles)*25
    svg = ['<svg role="img" aria-label="Recorded event timestamps by role" viewBox="0 0 980 '+str(height)+'" xmlns="http://www.w3.org/2000/svg">']
    for i, role in enumerate(roles):
        y = 20+25*i
        svg.append(f'<text x="8" y="{y+4}" font-size="11" fill="#34475c">{role}</text>')
        svg.append(f'<line x1="115" x2="960" y1="{y}" y2="{y}" stroke="#dce3ea"/>')
    for e, stamp in zip(points, stamps):
        x = 115+845*(stamp-lo)/(hi-lo) if hi>lo else 115
        y = 20+25*roles.index(e["role"])
        colour = "#a66c25" if e["event"] in {"dispatch_unknown","work_blocked","dispatch_failed"} else "#4979a8"
        label = escape(e["timestamp"]+" · "+e["event"]+" · "+e["node_id"])
        svg.append(f'<circle cx="{x:.2f}" cy="{y}" r="4" fill="{colour}"><title>{label}</title></circle>')
    svg.append('</svg>')
    return '<div class="plot">'+''.join(svg)+'</div><p class="muted">'+escape(min(e["timestamp"] for e in points))+' — '+escape(max(e["timestamp"] for e in points))+' · Points represent recorded events only; overlapping events may coincide. Missing timestamps are omitted; no execution durations or liveness inferred.</p>'


def render_html(view, interval=None):
    refresh = f'<meta http-equiv="refresh" content="{interval}">' if interval else ""
    head = """<!doctype html><html lang="en"><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; style-src 'unsafe-inline'">
<title>Paper2Simu Agent Progress</title><style>
body{font:15px system-ui,sans-serif;max-width:1180px;margin:24px auto;padding:0 20px;color:#203044;background:#f5f7fa}
h1{font-size:28px}h2{font-size:19px;margin-top:28px}
.notice{padding:16px;border-left:4px solid #a66c25;background:#fff3df}
table{width:100%;border-collapse:collapse;background:white;margin-bottom:16px;font-size:13px}
th,td{text-align:left;padding:10px;border-bottom:1px solid #dce3ea;overflow-wrap:anywhere}th{background:#e6edf5}
.meter{height:7px;background:#dce3ea;margin-top:4px}.meter span{display:block;height:7px;background:#4979a8}
small{overflow-wrap:anywhere} .scroll{overflow-x:auto}
.cards{display:grid;grid-template-columns:repeat(auto-fit,minmax(220px,1fr));gap:12px;margin:16px 0}
.role-card{background:white;border:1px solid #dce3ea;border-radius:8px;padding:12px}
.bar-label{display:flex;justify-content:space-between;gap:8px;font-size:12px;margin-top:9px}
.muted{color:#607082;font-size:12px}.plot{background:white;border:1px solid #dce3ea;border-radius:8px;padding:8px}
.plot svg{width:100%;height:auto}
</style>"""
    mode = escape(view.get("monitor_state", "SNAPSHOT"))
    notice = '<p>Monitor: '+mode+' · Check snapshot time for freshness.</p>'
    if "error" in view:
        return head + refresh + '<body><h1>Paper2Simu — snapshot unavailable</h1><p class="notice">Source invalid, unavailable or changed. No progress inferred. ' + escape(view["error"]) + '</p>' + notice + '</body></html>'
    esc = lambda v: escape(str(v))
    html = head + refresh + "<body><h1>Paper2Simu — Agent progress</h1>"
    html += '<p class="notice"><strong>STRUCTURAL RECORDS ONLY</strong> · No live host authentication, native execution authority or scientific PASS. This page refreshes records, not agents. E1–E4 remain UNKNOWN until independently verified.</p>'
    html += notice
    if "revision_replay" in view:
        html += "<p>Approved revision replay · Retired plan count: "+str(len(view["revision_replay"]["retired_plan_sha256"]))+"</p>"
    html += "<p>Task: "+esc(view["task_id"])+" · Snapshot: "+esc(view["snapshot_at_utc"])+" · Events: "+esc(view["input_event_count"])+"</p>"
    html += "<small>Plan SHA-256: "+esc(view["plan_sha256"])+"<br>Journal SHA-256: "+esc(view["journal_sha256"])+"</small>"
    html += "<h2>Roles — A00 orchestrator + nine specialists</h2>"+_visual_roles(view)+"<div class='scroll'>"
    html += _table(["Role","Planned nodes","Dispatch records","Outputs","Adoptions","Completion records","Applicability","E1 / E2 / E3 / E4"],[
        (r["role"]+" "+r["label"],r["planned"],r["dispatch_recorded"],r["outputs_recorded"],r["adoptions_recorded"],
         r["completion_recorded"],r["applicability"],"UNKNOWN / UNKNOWN / UNKNOWN / UNKNOWN") for r in view["roles"]
    ])+"</div>"
    html += "<h2>Planned work and recorded state</h2><div class='scroll'>"+_table(
        ["Node","Role","Scope","Dependencies","Dispatch state","Work record","Artifacts","Adoptions","Thread","Dispatch"],[
        (n["node_id"],n["role"],n["scope"],", ".join(n["dependencies"]),n["dispatch_state"],n["work_state"],
         n["artifact_count"],n["recorded_adoptions"],n["thread_id"],n["dispatch_id"]) for n in view["nodes"]])+"</div>"
    html += "<h2>Recorded downstream adoption (structural only)</h2>"+_table(["Producer","Consumer","Artifact","Status"],
        [(e["producer"],e["consumer"],e["artifact"],e["status"]) for e in view["edges"]])
    html += "<h2>Recorded event time plot</h2>"+_visual_timeline(view)
    html += "<h2>Event timeline — original journal order, latest 200 displayed</h2><div class='scroll'>"+_table(
        ["UTC (if recorded)","Event","Role","Node","Operation","Job","Runtime","Receipt"],[
        (e["timestamp"],e["event"],e["role"],e["node_id"],e["operation_id"],e["job_id"],e["runtime_id"],e["receipt_id"])
        for e in view["timeline"][-200:]])+"</div>"
    html += "<h2>Evidence gaps</h2><p>Unmapped records: "+esc(view["unmapped"])+". Native ownership, solver readback, independent review, clock and deadline evidence are not authenticated by this view. Missing events do not establish that work did not happen. No recorded progress may not mean idle.</p></body></html>"
    return html


def _write_owned(directory, name, data):
    # Only write derived outputs to the newly created operator-selected directory.
    with NamedTemporaryFile(mode="w", encoding="utf-8", dir=directory, delete=False) as tmp:
        path = Path(tmp.name)
        tmp.write(data)
    try:
        path.replace(directory / name)
    finally:
        path.unlink(missing_ok=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("plan", type=Path)
    parser.add_argument("journal", type=Path)
    parser.add_argument("output_dir", type=Path, help="new private output directory; must not already exist")
    parser.add_argument("--watch", action="store_true", help="refresh while this process is running")
    parser.add_argument("--interval", type=int, default=5)
    args = parser.parse_args()
    if not 2 <= args.interval <= 300:
        parser.error("interval must be 2–300 seconds")
    # Refuse to create output below source file paths, and refuse existing dirs.
    plan, journal = args.plan.resolve(strict=True), args.journal.resolve(strict=True)
    directory = args.output_dir.resolve()
    directory.mkdir(mode=0o700, exist_ok=False)
    print(directory / "index.html", flush=True)
    while True:
        failed = False
        try:
            view = read_view(plan, journal)
        except (OSError, ValueError, TypeError, KeyError, AttributeError, OverflowError):
            view = {"error": "Check source availability, strict plan, revision and journal integrity.",
                    "native_execution_authorized": False, "scientific_acceptance": "NOT_ASSESSED"}
            failed = True
        view["monitor_state"] = "WATCH_SNAPSHOT" if args.watch else "SNAPSHOT"
        try:
            _publish(directory, view, args.interval if args.watch else None)
            if not args.watch:
                return 2 if failed else 0
            time.sleep(args.interval)
        except KeyboardInterrupt:
            if not args.watch:
                raise
            view["monitor_state"] = "STOPPED"
            _publish(directory, view)
            return 0


def _publish(directory, view, interval=None):
    _write_owned(directory, "progress.json", json.dumps(view, indent=2, ensure_ascii=False, allow_nan=False))
    _write_owned(directory, "index.html", render_html(view, interval))



if __name__ == "__main__":
    raise SystemExit(main())

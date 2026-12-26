"""Explicit case intent over the original ledger. No model imported from another round."""

import argparse
import zipfile
import json
import sqlite3
import time
from contextlib import closing
from pathlib import Path

from . import case_revision as revision
from . import local_cases as local
from . import science_workflow as science
from .round_events import describe, record
from .science_review import checked_scores


def live(row):
    from .windows_job import process_identity

    for role, birth in (
        ("supervisor_pid", "supervisor_birth"),
        ("job_root_pid", "job_created"),
    ):
        if (
            not row.get(role)
            or not row.get(birth)
            or process_identity(row[role]) != row[birth]
        ):
            return False
    return True


def source(root, doc, plan):
    from .score_binding import preflight, verify_compiled
    verify_compiled(doc, plan, root)
    preflight(doc.get("metrics"), plan)
    rnd = doc["round_evidence"]
    if not all(
        str(rnd.get(k) or "").strip()
        for k in ("round_id", "authorization_ref", "case_source", "metrics_source")
    ):
        raise ValueError("missing selected round evidence")
    paper = local.fr._hash(root / doc["paper_file"])
    if paper != rnd["paper_sha256"]:
        raise ValueError("paper digest mismatch")
    if science.undefined_metrics(doc["metrics"]):
        raise ValueError("incomplete reference definitions")
    selected = science.read(root / rnd["selection"])
    if (
        rnd["round_id"] != selected["round_id"]
        or selected.get("authorized") is not True
        or selected.get("paper_sha256") != paper
        or not any(local.identity(x) == local.identity(plan) for x in selected["cases"])
    ):
        raise ValueError("case outside original selected round")
    asset = local.fr._hash(
        root / plan["recipe" if plan["solver"] == "comsol" else "case"]
    )
    if (
        plan.get("origin") != "NEW_FROM_PAPER"
        or asset != rnd["built_sha256"]
        or asset in plan.get("historical_case_hashes", [])
        or any(
            i.get("selected", {}).get("kind") == "history"
            for i in science.reconstruct(root, doc)[0].values()
            if i["selected"]
        )
    ):
        raise ValueError("expected a newly reconstructed native input")
    return {
        "round_evidence": rnd,
        "operation": local.identity(plan)[2],
        "paper_sha256": paper,
        "metrics": doc["metrics"],
        "asset_sha256": asset,
        "plan_sha256": science.digest(plan),
        "selection_sha256": science.digest(selected),
    }


def run(mode, path, execute=False, observations=None):
    if observations is not None and mode != "diagnose":
        raise ValueError("observations are for read-only diagnosis only")
    path = Path(path).resolve(strict=True)
    from .score_binding import compile_scores, prepare_task
    path = prepare_task(path) if mode == "new" else compile_scores(path)
    root = path.parent
    doc = science.read(path)
    plan_path = (root / doc["plan"]).resolve(strict=True)
    if plan_path.parent != root:
        raise ValueError("keep the original task directory")
    (plan,) = local.selected(plan_path)
    identity = local.identity(plan)
    if identity != local.identity(doc):
        raise ValueError("task identity mismatch")
    if mode == "compare":
        from .version_comparison import compare
        result = compare(path, doc, plan, execute)
        # The comparison mutex has been released. Never resubmit a replay.
        if execute and result.get("new_submissions"):
            follow = science.continue_authorized(path, dict(
                verdict=result["verdict"], native_state=result["native_state"],
                submitted=result["new_submissions"]), True)
            if follow:
                result["improvement"] = follow
        return result
    if mode == "new" and ("experiment_id" in plan or root.parent.name.casefold() == ".paper2simu-comparisons"):
        raise ValueError("independent version trials require compare")
    if mode == "revise":
        return revision.run(plan_path, execute, path)
    if execute and mode != "new":
        raise ValueError("read-only mode")
    if mode == "new":
        (prior,) = local.run(plan_path, status=True)
        if prior.get("first_submit_ns") or prior["state"] not in (
            "NOT_STARTED",
            "FAILED",
        ):
            raise ValueError("existing job: use resume, audit or revise")
        snapshot = source(root, doc, plan)
        folder = root / ".paper2simu-science" / science.digest(list(identity[:2]))[:24]
        if execute:
            folder.mkdir(parents=True, exist_ok=True)
            pin = folder / ("round-" + science.digest(snapshot) + ".json")
            if not pin.exists():
                with pin.open("x", encoding="utf8") as f:
                    f.write(science.encode(snapshot))
            elif science.read(pin) != snapshot:
                raise ValueError("changed evidence snapshot")
        report, folder = science.run(path, execute, execute)
        path=Path(report.get("effective_task",path))
        if execute and report["native_state"] in ("CLOSED", "FAILED", "TIMEOUT"):
            record(root, report["native_events"])
        follow=science.continue_authorized(path,report,execute)
        from .c3_research import supplement
        supplement(path,folder,report,follow,execute)
        effective = science.read(path)
        return {
            "mode": mode,
            "effective_task": str(path),
            "score_routes": list(report.get("metrics", {})),
            "revision_authorized": effective.get("revision", {}).get("authorized") is True,
            "trial_policy": effective.get("improvement", {}).get("trial_policy"),
            "verdict": report["verdict"],
            "improvement": follow,
            "native_state": report["native_state"],
            "submissions": report["submitted"],
            "events": report["native_events"],
            "next": report["next"],
            "report": str(folder / "report.md"),
        }
    ledger = root / ".paper2simu-local/cases.sqlite3"
    if not ledger.is_file():
        raise ValueError("original ledger not found")
    with closing(sqlite3.connect(ledger.as_uri() + "?mode=ro", uri=True)) as db:
        row = local.snapshot(db, plan)
    if not row:
        raise ValueError("no matching operation")
    if row["plan_sha256"] != local.fr.content_digest(plan):
        raise ValueError("use original plan for resume or audit")
    if mode == "diagnose":
        from .failed_diagnosis import diagnose
        return diagnose(root, row, observations)
    info = describe(row)
    result = {
        "mode": mode,
        "state": row["state"],
        "operation_id": identity[2],
        "new_submissions": 0,
        "first_submit_ns": row.get("first_submit_ns"),
        "deadline_ns": row.get("deadline_ns"),
        "events": info,
    }
    if mode == "resume":
        if row["state"] in ("CLOSED", "TIMEOUT", "FAILED"):
            result["monitor"] = "TERMINAL"
        elif row.get("deadline_ns", 0) <= time.time_ns() or not live(row):
            result["monitor"] = "OWNERSHIP_OR_DEADLINE_UNCERTAIN"
        else:
            result["monitor"] = "ATTACHED_READ_ONLY"
        return result
    if row["state"] != "CLOSED":
        raise ValueError("not closed, inspect original job")
    replay = local.replay_receipt(root, plan, row)
    if replay["state"] != "CLOSED":
        raise ValueError("original input changed")
    folder = root / ".paper2simu-science" / science.digest(list(identity[:2]))[:24]
    pin = folder / "submitted.json"
    if row.get("science_snapshot_sha256") and (
        not pin.exists() or local.fr._hash(pin) != row["science_snapshot_sha256"]
    ):
        raise ValueError("original science snapshot changed")
    bound = pin.exists()
    if bound:
        frozen = science.read(pin)
        if (
            frozen["asset_sha256"] != row["input_sha256"]
            or frozen["metrics"] != doc["metrics"]
        ):
            raise ValueError("audit metrics or asset differ from original binding")
        doc["diagnostic_readbacks"] = {**doc.get("diagnostic_readbacks", {}),
                                       **frozen.get("diagnostic_readbacks", {})}
    scores, findings = checked_scores(doc, row, info)
    if not bound:
        from .science_review import posthoc_comparisons
        scores, result["diagnostic_comparisons"] = posthoc_comparisons(scores)
    result.update(
        verdict="AUDIT_ONLY" if bound else "POSTHOC",
        scores=scores, diagnosis=findings,
    )
    return result


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mode", choices=["new", "resume", "audit", "revise", "compare", "diagnose"])
    parser.add_argument("--observations", type=Path, help="optional Job-bound control volume JSON for diagnose")
    parser.add_argument("task", type=Path)
    parser.add_argument("--execute", action="store_true")
    args = parser.parse_args(argv)
    try:
        from .fyp import dispatch
        result = dispatch(run, args.mode, args.task, args.execute, args.observations)
        print(json.dumps(result, ensure_ascii=False, allow_nan=False, indent=2))
        if "workflow_complete" in result:
            return 0 if result["scientific_pass"] else 124 if result["case"]["action"]=="EXPIRED_UNMET" else 3
        if result.get("state", result.get("native_state")) in ("EXPIRED", "TIMEOUT"):
            return 124
        if args.execute:
            if args.mode == "compare":
                return int(result["state"] not in ("CLOSED", "REPLAY")
                           and (result.get("improvement") or {}).get("state") != "CONDITIONAL_PASS")
            if args.mode == "new":
                return int(result["verdict"] != "PASS"
                           and (result.get("improvement") or {}).get("state") != "CONDITIONAL_PASS")
            return int(
                result.get("state") != "CLOSED"
                or result.get("scientific_pass") is not True
            )
        return 0
    except (
        ValueError,
        KeyError,
        TypeError,
        OverflowError,
        OSError,
        RuntimeError,
        sqlite3.Error,
        zipfile.BadZipFile,
    ) as exc:
        print(json.dumps({"error": str(exc), "auto_retry": False}))
        return 2

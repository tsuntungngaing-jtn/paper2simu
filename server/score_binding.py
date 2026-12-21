"""Compile an explicitly pinned Fluent score file before approval and release."""
from hashlib import sha256
from pathlib import Path
from . import local_cases as local, science_workflow as wf
from .revision_assets import immutable
from .science_review import validate_routes


def preflight(metrics, plan):
    if plan["solver"] != "fluent" or not metrics:
        return
    from .material_study import frozen_water
    frozen_water(plan)
    reports = plan.get("reports")
    if reports is None and plan.get("profile"):
        from . import duct231
        if plan["profile"] == duct231.PROFILE:
            reports = duct231.REPORTS
    if (not isinstance(reports, list) or not all(isinstance(k, str) and k.strip() for k in reports)
            or len(set(reports)) != len(reports)):
        raise ValueError("missing or duplicate Fluent reports")
    validate_routes(metrics, reports)
    if "report_map" in plan:
        from .native_reports import validate
        routes=plan["report_map"]
        validate(routes,reports)
        for name,spec in metrics.items():
            for slot,v in spec.get("inputs",{}).items():
                route=routes[v["report"]]
                expected={"wall":"temperature","fluid":"fluid_temperature",
                          "inlet":"temperature" if spec["formula"]=="area_resistance" else "pressure",
                          "outlet":"pressure"}
                if route["unit"]!=v["unit"] or route["kind"]!=expected[slot]:
                    raise ValueError("wrong native selection type "+name)
            if not spec.get("formula") and routes[spec.get("key",name)]["unit"]!=spec["unit"]:
                raise ValueError("wrong native report unit "+name)
            if spec.get("formula")=="delta_p" and any(routes[k]["kind"]!="pressure" for k in ("pin","pout")):
                raise ValueError("pressure reports required")


def _mapped(plan):
    return {k:plan[k] for k in ("report_map","viscous","water_table","void_wall") if k in plan}


def context(plan):
    from .clinic_urf import PROFILES
    if plan.get("version") not in PROFILES:
        raise ValueError("expected explicit supported Fluent version")
    return dict(identity=list(local.identity(plan)), asset=plan["case_sha256"],
                version=plan["version"], reports=plan["reports"],
                **_mapped(plan))


def matches(ctx, row):
    """Check existing owned-worker evidence. Never use a revision as a baseline."""
    from .clinic_urf import ALIASES, PROFILES
    try:
        rb = row["readback"]
        if (row["solver"] != "fluent" or list(local.identity(row)) != ctx["identity"]
                or rb["version"] not in ALIASES[PROFILES[ctx["version"]][0]]
                or type(rb["pid"]) is not int or type(row["job_root_pid"]) is not int
                or min(rb["pid"],row["job_root_pid"]) <= 0 or rb["pid"] == row["job_root_pid"]):
            return False
        if "revision_of" not in row:
            return row["input_sha256"] == ctx["asset"]
        return (row["revision_of"] == ctx["asset"] != row["input_sha256"]
                and row["score_context"] == ctx
                and row["evidence"]["approved_input_sha256"] == row["input_sha256"]
                and bool(row["evidence"]["parent_job"]))
    except (KeyError, TypeError, ValueError):
        return False


def verify_compiled(doc, plan, root):
    if "score_binding_sha256" not in doc:
        return
    stamp = doc["score_binding_sha256"]
    scope = dict(identity=local.identity(plan), reports=plan["reports"],
                 asset=plan["case_sha256"], metrics=doc["metrics"], source=stamp,**_mapped(plan))
    if (doc.get("score_context") != context(plan) or wf.digest(scope) != doc.get("score_scope_sha256")
            or local.fr._hash(root/plan["case"]) != scope["asset"]):
        raise ValueError("changed compiled score scope")


def compile_scores(path):
    path = Path(path).resolve(strict=True)
    doc = wf.read(path)
    if "score_binding" not in doc:
        return path
    root = path.parent
    ref = doc["score_binding"]
    if not isinstance(ref, dict) or set(ref) != {"file", "sha256"} or "paired_nu" in doc:
        raise ValueError("expected single-case score binding with file and sha256")
    def sibling(name):
        p = root / name
        if Path(name).name != name or p.is_symlink() or p.resolve(strict=True).parent != root:
            raise ValueError("expected local score inputs")
        return p
    data = sibling(ref["file"]).read_bytes()
    if sha256(data).hexdigest() != ref["sha256"]:
        raise ValueError("changed score binding")
    source = wf.decode(data.decode("utf-8-sig"))
    plan, = local.selected(sibling(doc["plan"]))
    asset=root/plan["case"]
    if (Path(plan["case"]).is_absolute() or asset.resolve(strict=True)!=asset
            or not asset.is_relative_to(root) or not asset.is_file()):
        raise ValueError("expected local score inputs")
    if (not all(k in source for k in ("paper", "case_id", "operation_id"))
            or plan["solver"] != "fluent" or local.identity(doc) != local.identity(plan)
            or local.identity(source) != local.identity(plan)
            or source["case_sha256"] != plan["case_sha256"]
            or local.fr._hash(asset) != source["case_sha256"]
            or source.get("report_map")!=plan.get("report_map")
            or source["reports"] != plan["reports"]):
        raise ValueError("wrong score identity, case or reports")
    metrics = source["metrics"]
    if not isinstance(metrics, dict) or wf.undefined_metrics(metrics):
        raise ValueError("invalid bound metrics")
    if doc.get("metrics") and wf.digest(doc["metrics"]) != wf.digest(metrics):
        raise ValueError("conflicting inline metrics")
    preflight(metrics, plan)
    evidence = doc.get("round_evidence")
    if evidence is not None and evidence.get("metrics_source") != ref["file"]:
        raise ValueError("round metrics_source must identify the selected score file")
    doc["metrics"] = metrics
    doc["score_binding_sha256"] = doc.pop("score_binding")["sha256"]
    doc["score_context"] = context(plan)
    doc["score_scope_sha256"] = wf.digest(dict(identity=local.identity(plan),
        reports=plan["reports"],asset=plan["case_sha256"],metrics=metrics,source=ref["sha256"],**_mapped(plan)))
    target = root / ("scored-" + wf.digest(doc) + ".json")
    if target.is_symlink():
        raise ValueError("unsafe compiled task")
    if not target.exists():
        from .campaign import ledger_rows
        if ledger_rows(path) or any((root/".paper2simu-science").glob("*/submitted.json")):
            raise ValueError("cannot retrofit score binding after submission")
    immutable(target, wf.encode(doc).encode())
    return target


def prepare_task(path):
    """Expose the same authorized policy in preflight and execution."""
    path = compile_scores(path)
    doc = wf.read(path)
    from .trial_policy import requested
    if "score_binding_sha256" in doc and requested(doc):
        from .campaign import compile_task
        return compile_task(path)
    return path


def bind_round(task, selection, scores, authorization_ref, case_source, expected_sha256):
    """Build a separate preflight task. The selected round and grant already exist."""
    from . import case_flow
    from .campaign import ledger_rows
    task=Path(task).resolve(strict=True)
    root=task.parent
    doc=wf.read(task)
    if any(k in doc for k in ("score_context","score_binding_sha256","score_binding","round_evidence")):
        raise ValueError("use existing round binding")
    for name in (selection,scores,doc["plan"],doc["paper_file"]):
        if Path(name).name!=name or (root/name).resolve(strict=True)!=root/name:
            raise ValueError("expected local round inputs")
    if not authorization_ref.strip() or not case_source.strip():
        raise ValueError("missing original authorization or construction source")
    if ledger_rows(task) or any((root/".paper2simu-science").glob("*/submitted.json")):
        raise ValueError("cannot retrofit a submitted task")
    selected=wf.read(root/selection)
    plan,=local.selected(root/doc["plan"])
    if (selected.get("authorized") is not True or selected["paper_sha256"]!=local.fr._hash(root/doc["paper_file"])
            or not any(local.identity(p)==local.identity(plan) for p in selected["cases"])
            or plan.get("origin")!="NEW_FROM_PAPER"):
        raise ValueError("invalid original selection or build")
    if wf.read(root/scores).get("provenance",{}).get("status")=="REVIEW_ONLY":
        raise ValueError("diagnostic score draft is not a formal binding")
    if local.fr._hash(root/scores)!=expected_sha256:
        raise ValueError("changed score binding")
    doc.update(score_binding=dict(file=scores,sha256=expected_sha256),
               round_evidence=dict(round_id=selected["round_id"],selection=selection,
                   paper_sha256=selected["paper_sha256"],built_sha256=plan["case_sha256"],
                   metrics_source=scores,authorization_ref=authorization_ref,case_source=case_source))
    target=root/("bound-"+wf.digest(doc)+".json")
    if target.is_symlink():
        raise ValueError("unsafe task path")
    immutable(target,wf.encode(doc).encode())
    return case_flow.run("new",target,False)


if __name__ == "__main__":
    import argparse
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("task", type=Path)
    cli.add_argument("--bind-round",nargs=5,metavar=("SELECTION","SCORES","AUTH_REF","CASE_SOURCE","SCORES_SHA256"))
    args=cli.parse_args()
    if args.bind_round:
        print(wf.encode(bind_round(args.task,*args.bind_round)))
    else:
        print(prepare_task(args.task))

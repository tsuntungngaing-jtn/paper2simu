"""One scientific pass per selected case. Native ownership remains in local_cases."""

import argparse
import hashlib
import json
import time
from pathlib import Path

from . import managed_job
from . import local_cases
from .science_inputs import coverage, lookup, reconstruct, render, scan, topology
from .science_report import publish
from .science_review import evaluate, number, remediation


def encode(obj):
    return json.dumps(
        obj, ensure_ascii=False, indent=2, sort_keys=True, allow_nan=False
    )


def digest(obj):
    return hashlib.sha256(encode(obj).encode()).hexdigest()


def read(path):
    return decode(path.read_text(encoding="utf-8-sig"))


def decode(text):
    def unique(items):
        result = {}
        for k, v in items:
            if k in result:
                raise ValueError("duplicate field " + k)
            result[k] = v
        return result

    return json.loads(text, object_pairs_hook=unique)


def undefined_metrics(metrics):
    issues = []
    for key, val in metrics.items():
        try:
            if not all(val.get(k) for k in ("unit", "definition", "source")):
                raise ValueError("缺单位、定义或出处")
            if val.get("native_unit", val["unit"]) != val["unit"]:
                raise ValueError("先统一单位")
            if (not number(val["reference"]) or val.get("near_zero")) and number(
                val["abs_tol"]
            ) <= 0:
                raise ValueError("需正绝对容差")
        except (ValueError, TypeError, KeyError) as exc:
            issues.append(f"{key} {exc}")
    return issues if metrics else ["缺对标项"]


def run(path, execute=False, built=False, *, supplement=None):
    path = path.resolve(strict=True)
    if execute:
        from .fyp_managed import protect
        protect(path.parent)
    from .managed_job import binding as managed_binding
    owner = managed_binding.get()
    if owner and owner.task != path:
        raise ValueError("different task requires new host review")
    root = path.parent
    doc = read(path)
    if "score_binding" in doc:
        if owner or supplement is not None:
            raise ValueError("use the reviewed compiled score task")
        from .score_binding import compile_scores
        compiled = compile_scores(path)
        result, location = run(compiled, execute, built)
        result.setdefault("effective_task", str(compiled))
        return result, location
    paper, case, op = local_cases.identity(doc)
    folder = root / ".paper2simu-science" / digest([paper, case])[:24]
    folder.mkdir(parents=True, exist_ok=True)
    from .trial_policy import requested
    if ((execute or built) and not owner and supplement is None and requested(doc)
            and not doc.get("improvement") and not (folder/"submitted.json").exists()
            and not (root/".paper2simu-local"/"cases.sqlite3").exists()):
        from .campaign import compile_task
        prepared=compile_task(path)
        if prepared!=path:
            result,location=run(prepared,execute,built)
            result.setdefault("effective_task",str(prepared))
            return result,location
    if (execute or built) and supplement is None and doc.get("paper_file"):
        from .uncertainty_plan import enabled
        if enabled() and not (root/doc["paper_file"]).resolve().is_relative_to(root):
            raise ValueError("paper outside task")
    found = scan(root, doc)
    gaps = coverage(doc, found)
    decisions, searches, values = reconstruct(root, doc)
    missing = [name for name, item in decisions.items() if not item["selected"]]
    conditional = [name for name, item in decisions.items() if item["conditional"]]
    incomplete = topology(doc.get("model", {}))
    metrics = doc.get("metrics", {})
    if (metrics and doc.get("plan") and "paired_nu" not in doc
            and not (folder/"submitted.json").exists() and (root/doc["plan"]).is_file()):
        from .score_binding import preflight
        plan_file = (root/doc["plan"]).resolve(strict=True)
        if plan_file.parent != root:
            raise ValueError("keep the selected plan in the original task directory")
        initial, = local_cases.selected(plan_file)
        preflight(metrics, initial)
    from . import uncertainty_plan as r4
    planning=None
    if r4.enabled() and (execute or built) and supplement is None:
        planning=r4.analyze(root,doc,folder,decisions,gaps,incomplete,undefined_metrics(metrics))
        if read(path)!=doc:
            raise ValueError("R4 task changed during consultation")
        from . import c3_research as research
        if any(research.blocked(row) for row in planning["rows"]):
            step=research.prepare(path,planning)
            if step["state"]!="REVIEW_READY":
                raise research.Pending("R4 REVIEW: "+step["record"])
            revised=Path(step["task"])
            if revised==path:raise research.Pending("R4 REVIEW: no progress")
            result,location=run(revised,execute,built)
            result["effective_task"]=str(revised)
            result["research_record"]=step["record"]
            return result,location
        from . import clinic_approval as approvals
        from . import c4_loop as loop
        packet=None
        if not (folder/("review-"+planning["key"]+".json")).exists() and planning.get("paper_sha256"):
            packet=loop.send(path,folder,planning)
        review_sha=loop.wait_for(lambda:r4.review_gate(root,folder,doc,planning),folder)
        receipt=read(folder/("review-"+planning["key"]+".json"))
        if receipt.get("request_sha256"):
            packet=folder/("c4q-"+receipt["request_sha256"]+".json")
            if (packet.parent!=folder or not packet.is_file() or approvals.sha(packet)!=receipt["request_sha256"]
                    or loop.packet(path,folder,planning)!=read(packet)):raise ValueError("changed review inputs")
        build_auth=loop.wait_for(lambda:approvals.authorize(path,folder,planning,"BUILD"),folder)
        if packet and loop.packet(path,folder,planning)!=read(packet):raise ValueError("changed review inputs")
    handoff = None
    if not missing:
        try:
            if "construction" in doc:
                if not doc.get("plan"):
                    raise ValueError("missing ordinary plan")
                (job_plan,)=local_cases.selected(root/doc["plan"])
                if (local_cases.identity(job_plan)!=(paper,case,op)
                        or job_plan["solver"]!="fluent"
                        or (root/doc["plan"]).resolve().parent!=root):
                    raise ValueError("unmatched program task")
                from .program_author import prepare
                handoff = prepare(root,folder,doc,values,execute and built and not doc.get("environment_block"))
            else:
                handoff = render(root, doc, values)
            if doc.get("template_type") in ("channel","pin_fin","manifold"):
                if doc["template_type"] in ("pin_fin","manifold") and (
                    handoff.get("geometry",{}).get("kind")!=doc["template_type"]):
                    raise ValueError("wrong array geometry")
                from .channel import compile_case

                compile_case(handoff)
        except (KeyError, OSError, ValueError, TypeError, ImportError, RuntimeError, IndexError) as exc:
            incomplete.append("修复建模输入 " + str(exc))
            handoff = None
    artifact = None
    if handoff is not None:
        artifact = "model-" + digest(handoff)[:24] + ".json"
        model_file = folder / artifact
        if model_file.exists():
            if model_file.read_text(encoding="utf-8") != encode(handoff):
                raise ValueError("changed model snapshot")
        else:
            with model_file.open("x", encoding="utf-8") as stream:
                stream.write(encode(handoff))
    native = {"state": "NOT_RUN"}
    plan_path = None
    ready = False
    asset_hash = None
    if doc.get("plan"):
        plan_path = root / doc["plan"]
        if plan_path.is_file():
            if plan_path.resolve().parent != root:
                raise ValueError(
                    "keep the selected plan in the original task directory"
                )
            plans = local_cases.selected(plan_path)
            if len(plans) != 1 or local_cases.identity(plans[0]) != (paper, case, op):
                raise ValueError("expected a single matching paper, case and operation")
            plan = plans[0]
            if not (folder/"submitted.json").exists() and "paired_nu" not in doc:
                from .score_binding import preflight, verify_compiled
                verify_compiled(doc, plan, root)
                preflight(metrics, plan)
            asset = (
                plan_path.parent
                / plan["recipe" if plan["solver"] == "comsol" else "case"]
            )
            ready = asset.is_file() and asset.stat().st_size > 0
            (native,) = local_cases.run(plan_path, status=True)
            fresh_channel=(planning and doc.get("template_type")=="channel" and asset.name=="prepared.cas.h5"
                           and asset.parent!=root and (not ready or (asset.parent/"job.json").is_file()))
            if (execute and built and (fresh_channel or "construction" in doc or doc.get("template_type") in ("pin_fin","manifold"))
                    and plan.get("solver")=="fluent" and not doc.get("environment_block")
                    and not incomplete and not missing and handoff and doc.get("paper_file")
                    and (root/doc["paper_file"]).is_file() and not undefined_metrics(metrics)
                    and all(doc.get("physics",{}).values()) and native["state"]=="NOT_STARTED"
                    and not (folder/"submitted.json").exists()):
                from .array_build import ensure
                if planning and approvals.authorize(path,folder,planning,"BUILD")!=build_auth:
                    raise ValueError("HOLD_APPROVAL changed build")
                ensure(root,plan,asset,handoff,plan.get("version"))
                ready = True
            if ready:
                from .fluent_round import _hash

                asset_hash = _hash(asset)
    offline = doc.get("environment_block")
    pin = folder / "submitted.json"
    binding = {
        "operation": op,
        "plan": str(plan_path),
        "metrics": metrics,
        "artifact": artifact,
    }
    if doc.get("analysis_type")=="transient" and (not plan_path or not plan_path.is_file() or "transient" not in plan):
        raise ValueError("transient study requires a numerical plan")
    if plan_path and plan_path.is_file() and "transient" in plan:
        from .transient import contract,history
        binding["transient"]=c=contract(plan)
        matches=history(root,plan)
        if c.get("reuse_sha256") and not (folder/"submitted.json").exists():
            if not any(m["receipt"]==c["reuse_sha256"] and m["internal_s"]==c["internal_s"]
                       and m["mode"]==c["mode"] for m in matches):
                raise ValueError("unverified numerical history")
    if "score_binding_sha256" in doc:
        binding["score_binding_sha256"] = doc["score_binding_sha256"]
        binding["score_context"] = doc["score_context"]
    pair = "paired_nu" in doc
    if pair:
        from .paired_nu import validate
        if not ready or not plan_path or (root / plan["case"]).resolve().parent != root:
            raise ValueError("paired Nu requires a prepared local case")
        binding["paired_nu"] = validate(doc, plan, root)
        if asset_hash != plan["case_sha256"]:
            raise ValueError("paired Nu input changed")
    from .trial_policy import enabled
    if enabled(doc):
        binding["trial_policy_sha256"] = digest(doc["improvement"])
    undefined = [] if pair else undefined_metrics(metrics)
    if "after_prepared" in doc.get("improvement",{}):
        from .adaptive_channel import contract
        binding["after_prepared"]=contract(root,doc)
    binding.update(
        **({"approval_key":planning["key"],"approved_task":path.name,
            "approved_task_sha256":approvals.sha(path),"build_authorization":build_auth} if planning else {}),
        asset_sha256=asset_hash,
        inputs=digest(values),
        physics=doc.get("physics"),
        topology=doc.get("model"),
    )
    if (doc.get("paper_file") and (root/doc["paper_file"]).is_file()
            and (("repair_source" in read(pin)) if pin.exists() else bool(doc.get("improvement")))):
        from .adaptive_repair import scope
        binding["repair_source"] = scope(root,doc)
    if not planning and pin.exists():
        prior=read(pin)
        for field in ("approval_key","approved_task","approved_task_sha256","build_authorization"):
            if field in prior:binding[field]=prior[field]
    build_file = folder / "build.json"
    if "numerical_verification" in doc:
        from .numerical_verification import requirements
        binding["verification_sha256"]=digest(doc["numerical_verification"])
        binding["verification_inventory"]=requirements(doc)
    build = {k: v for k, v in binding.items() if k != "metrics"}
    # A new autonomous request still needs an evidence review if the reports
    # were omitted. Do not retrofit already compiled legacy recovery grants.
    if "verification_sha256" not in binding and (
            ("verification_sha256" in read(pin)) if pin.exists() else
            bool(owner and requested(doc) and (doc.get("trial_policy") or doc.get("autonomy"))
                 and not native.get("first_submit_ns"))):
        binding["verification_sha256"]=digest({})
    # Immutable eligibility and diagnostic definitions belong to the first submission.
    # Replayed labels cannot expand the allowed set, even if report history disappears.
    if pin.exists():
        frozen = read(pin)
        if "adjustable" in frozen:
            binding["adjustable"] = frozen["adjustable"]
        if "diagnostic_readbacks" in frozen:
            binding["diagnostic_readbacks"] = frozen["diagnostic_readbacks"]
            doc["diagnostic_readbacks"] = {**doc.get("diagnostic_readbacks", {}),
                                          **frozen["diagnostic_readbacks"]}
    else:
        binding["adjustable"] = {
            name: item["variable"] for name, item in decisions.items()
            if item.get("variable") and (item.get("selected") or {}).get("kind") == "assumption"
        }
        binding["diagnostic_readbacks"] = doc.get("diagnostic_readbacks", {})
    if built and not pin.exists() and not native.get("first_submit_ns"):
        if not ready or missing or incomplete:
            raise ValueError("record a complete, newly built input before submission")
        if build_file.exists():
            old = read(build_file)
            if old != build and old.get("asset_sha256") == asset_hash:
                raise ValueError("changed modeling inputs with unchanged native asset")
        from .science_report import replace

        replace(build_file, encode(build))
    linked = build_file.exists() and read(build_file) == build
    if incomplete:
        searches["geometry:incomplete"] = lookup(
            root, doc, " ".join(incomplete), "geometry", 3
        )
    for name, value in doc.get("physics", {}).items():
        if not value:
            searches["physics:" + name] = lookup(
                root, doc, name, doc.get("domains", {}).get(name, "thermal"), 3
            )
    for name, problem in doc.get("questions", {}).items():
        searches["question:" + name] = lookup(
            root, doc, problem["query"], problem["domain"], 3
        )
    pairing = ready and not linked and not native.get("first_submit_ns")
    changed = pin.exists() and (
        read(pin) != binding
        or (native.get("science_snapshot_sha256") and
            native["science_snapshot_sha256"] != digest(binding))
        or (native.get("input_sha256") and native["input_sha256"] != asset_hash)
    )
    posthoc = bool(native.get("first_submit_ns") and not pin.exists())
    can_start = (
        ready
        and linked
        and not undefined
        and not incomplete
        and not missing
        and not offline
        and all(doc.get("physics", {}).values())
        and not changed
        and not native.get("first_submit_ns")
        and native["state"] in ("NOT_STARTED", "FAILED")
    )
    if execute and can_start:
        from contextlib import nullcontext
        permit=nullcontext()
        if planning:
            def validate_release():
                if approvals.sha(asset)!=asset_hash:raise ValueError("HOLD_APPROVAL asset changed")
                return approvals.authorize(path,folder,planning,"SOLVE",asset)
            proof=loop.wait_for(validate_release,folder)
            if packet and loop.packet(path,folder,planning)!=read(packet):raise ValueError("changed review inputs")
            permit=approvals.permit(plan_path,proof,validate_release)
        if not pin.exists():
            with pin.open("x", encoding="utf-8", newline="") as fp:
                fp.write(encode(binding))
        try:
            with permit:
                if owner:
                    owner.in_preflight = False
                (native,) = local_cases.run(plan_path)
        except (ValueError, RuntimeError, KeyError, OSError, ImportError) as exc:
            # Recover the original local submission state. Never infer an extra attempt.
            (native,) = local_cases.run(plan_path, status=True)
            if owner and not owner.in_preflight and native["state"]=="NOT_STARTED":
                # Preserve the binding. Missing receipts cannot disprove a launch.
                raise
            native = dict(native, error=str(exc))
        if not native.get("first_submit_ns") and native["state"] in ("FAILED","NOT_STARTED"):
            # An older failed attempt read back after receipt loss cannot clear this pin.
            if (not owner or owner.in_preflight or
                    (getattr(owner,"current_row",None) is native and native.get("launch_attempted") is False)):
                pin.unlink(missing_ok=True)
    if native.get("first_submit_ns") and native.get("input_sha256") != asset_hash:
        changed = True
    from .science_review import checked_scores
    from .round_events import describe
    if supplement is not None:
        if execute or built or changed or posthoc or not linked:
            raise ValueError("supplement cannot launch or change inputs")
        native=supplement.effective(native)
    events = describe(native)
    incomplete_time=("transient" in binding and native.get("first_submit_ns") and
                     (native["state"]!="CLOSED" or native.get("time_contract")!=digest(binding["transient"])
                      or (native.get("transient") or {}).get("contract")!=native.get("time_contract")
                      or (native.get("transient") or {}).get("reopened_s")!=binding["transient"]["target_s"]))
    scores, findings = checked_scores(doc, {} if changed or incomplete_time else native, events)
    if posthoc:
        from .science_review import posthoc_comparisons
        scores, comparisons = posthoc_comparisons(scores)
    passed = (
        (native.get("solver") != "fluent" or events["termination"] == "CONVERGED" or "iteration_limit" not in native.get("returned",{}))
        and not changed
        and not undefined
        and not posthoc
        and bool(scores)
        and all(v["status"] == "PASS" for v in scores.values())
    )
    queue, repair = ([], None) if posthoc else remediation(
        root, dict(doc, _findings=findings, _conditional_context={
            "decisions": decisions,
            "matched": linked and pin.exists() and not (posthoc or changed or missing or incomplete or undefined or offline)
            and all(doc.get("physics", {}).values()),
        }, _diagnostic_row={} if changed or posthoc else native, _observed_native={} if changed or posthoc else {
            "state": native["state"], "returned": bool(native.get("returned")),
            "save": events["save"], "termination": events["termination"],
            "checkpoint": events.get("checkpoint_diagnostic"),
            "has_limit": "iteration_limit" in native.get("returned", {}),
        }), scores, searches
    )
    verification=None
    if "verification_sha256" in binding and native.get("state")=="CLOSED" and not changed and not posthoc:
        from .numerical_verification import assess, SUPPORTED
        verification=assess(doc,native,events,scores)
        if verification["status"]!=SUPPORTED:
            passed=False
            queue.insert(0,dict(domain="numerics",action=verification["next_action"],
                                read_only=bool(queue and queue[0].get("read_only"))))
    stages = []

    def stage(owner, title, status, evidence, action):
        stages.append(
            {
                "id": f"S{len(stages) + 1:02}",
                "owner": owner,
                "module": title,
                "status": status,
                "evidence": evidence,
                "action": action,
            }
        )

    def check(owner, title, issues, proof, action):
        stage(
            owner,
            title,
            "RETRY" if issues else "COMPLETED",
            issues or proof,
            action if issues else "",
        )

    check(
        "A01",
        "全文与图表",
        gaps,
        doc.get("inventory"),
        "补读缺项并标注页码或不适用理由",
    )
    stage(
        "A00",
        "工况配对",
        "COMPLETED",
        [paper, case, op, doc.get("comparison", "未指定历史配对")],
        "",
    )
    check(
        "A01",
        "参数提取",
        missing if decisions else ["登记模型输入或引用原文参数表"],
        values,
        "补原文、图纸或物理推导",
    )
    stage(
        "A02/A03",
        "检索与主备方案",
        "RETRY" if missing else "CONDITIONAL" if conditional else "COMPLETED",
        list(searches),
        "核查候选原页并补入有依据的选项" if missing else "",
    )
    check("A03", "几何与连通", incomplete, doc.get("model"), "补齐必要实体与有向通路")
    physics = doc.get("physics", {})
    unset = (
        [k for k, v in physics.items() if not v] if physics else ["列出适用物理设置"]
    )
    check("A03", "材料与边界", unset, physics, "确认材料、边界和耦合并记录出处")
    check(
        "A01",
        "指标定义",
        undefined,
        binding["paired_nu"] if pair else metrics,
        "补齐指定指标和统计口径",
    )
    check(
        "A04",
        "原生输入",
        []
        if ready and not pairing and not incomplete and not missing
        else ["生成原生输入后记录 --built" if pairing else "尚需生成或修正原生输入"],
        [str(plan_path), artifact],
        "按模型输入生成本轮 Case 或 Java 配方，保留设置读回",
    )
    state = native["state"]
    closed = state == "CLOSED"
    action = (
        "恢复提交时的工况、模型和指标定义"
        if changed
        else "核对原始终态，禁止重投"
        if native.get("first_submit_ns") and not closed
        else ""
        if closed
        else "环境恢复后继续"
        if offline
        else "调用 workflow --execute"
        if can_start
        else "完成原生输入或检查已有作业"
    )
    stage(
        "A04/A05",
        "提交及求解",
        "INPUT_CHANGED"
        if changed
        else "EXTERNAL_BLOCKED"
        if offline and not closed
        else state,
        [
            offline,
            native.get("submissions", 0),
            native.get("error"),
            native.get("deadline_ns"),
        ],
        action,
    )
    if ready and handoff and "program" in handoff and (asset.parent/"status.json").is_file():
        mesh=read(asset.parent/"status.json").get("mesh",{})
        if mesh.get("route",{}).get("backend")=="solidworks":
            stage("A04","SolidWorks 建模与流固网格","COMPLETED" if linked else "REVIEW",
                  mesh,"核对原生特征、入口面积和耦合壁")
        elif handoff["program"]["spec"].get("cad_fallback"):
            stage("A04","本机未发现 SW 建模能力","NOT_RUN",handoff["program"]["spec"]["cad_fallback"],
                  "保留结构网格，核对离散误差")
    stage(
        "A04",
        "保存与重开",
        "COMPLETED" if closed else "NOT_RUN",
        [
            native.get("saved"),
            native.get("readback"),
            native.get("save_receipt_present"),
        ],
        "",
    )
    if verification:
        stages[-1]["verification"]=verification["status"]
    stage(
        "A07",
        "逐项评价",
        "NOT_RUN" if posthoc else "PAIR_PENDING" if pair and closed else "PASS" if passed else "RETRY" if closed else "NOT_RUN",
        scores,
        "从已保存解核对提取" if closed and not passed and not posthoc else "",
    )
    stage(
        "A06/A09",
        "整改排序",
        "NOT_APPLICABLE" if passed else "RETRY" if repair else "NOT_RUN",
        queue,
        repair or "",
    )
    stage("A08", "决策归档", "COMPLETED", folder.name, "")
    report = {
        **({"verification":verification} if verification else {}),
        **({"r4_plan":planning["key"],"review_sha256":review_sha} if planning else {}),
        "native_events": events,
        "deadline_ns":native.get("deadline_ns"),
        "watch_end_tick":native.get("watch_end_tick"),
        "native_asset":native.get("input_sha256"),
        "binding": binding,
        "discovered": found,
        "paper": paper,
        "case": case,
        "operation": op,
        "stages": stages,
        "conditional": conditional,
        "inputs": decisions,
        "searches": searches,
        "model": artifact,
        "metrics": scores,
        **({"diagnostic_comparisons": comparisons} if posthoc else {}),
        "queue": queue,
        "submitted": native.get("submissions", 0),
        "native_state": state,
        **({"native_error":native["error"]} if native.get("error") else {}),
        "task_sha256": digest(doc),
        "timestamp_ns": time.time_ns(),
        "attempts": doc.get("attempts", {}),
    }
    if "transient" in binding:
        from .transient import AXES,latest_point
        c=binding["transient"]
        from .numerical import export,imported
        report["time_history"]=matches
        report["portable_settings"]=[export(plan,m) for m in matches]
        report["imported_settings"]=imported(plan)
        report["time_result"]=native.get("transient")
        if incomplete_time:
            report["last_partial"]=latest_point(native,c)
            report["numerical_first"]=[x for k in c["physics"] for x in AXES[k]]
    report["next"] = [s["id"] + " " + s["action"] for s in stages if s["action"]]
    if passed:
        report["next"] = ["归档，不再优化或重投"] + [
            a
            for a in report["next"]
            if a.startswith(("S01", "S03", "S04", "S05", "S06", "S07"))
        ]
    if repair:
        report["next"] = ["S12 " + repair] + [
            a for a in report["next"] if not a.startswith(("S11", "S12"))
        ]
    if posthoc and closed and not changed:
        report["next"] = ["仅作事后对比，缺少提交前的指标快照，保留原提交"]
    if verification and verification["gaps"]:
        report["next"].insert(0,verification["next_action"])
    report["verdict"] = (
        "PASS"
        if passed
        else "INPUT_CHANGED"
        if changed
        else "POSTHOC"
        if posthoc and closed
        else "PAIR_PENDING"
        if pair and closed
        else "REVIEW"
        if closed
        else state
    )
    if report["verdict"] == "PAIR_PENDING":
        report["next"] = ["单案不可评分，待两案独立重开后使用 paired_nu 核验"]
    if report["verdict"] == "INPUT_CHANGED":
        report["next"] = ["保留原结果，恢复提交时的参数、原生文件及指标定义，禁止重投"]
    if closed and not posthoc and not changed and native.get("solver")=="fluent" and events["termination"]=="UNKNOWN" and "iteration_limit" in native.get("returned",{}):
        report["next"] = ["缺少原生收敛证据，暂不评分，不自动重投"]
    if closed and not posthoc and not changed and events["termination"] == "LIMIT_UNCONFIRMED":
        report["next"] = ["达到迭代上限，核实原生日志和收敛记录，不自动重投"]
    if supplement is not None:
        folder=supplement.folder
    from .trial_policy import continuation
    if (ready and not changed and not posthoc and doc.get("improvement",{}).get("visual_review") is True
            and doc.get("paper_file","").lower().endswith(".pdf") and "repair_source" in binding
            and plan["solver"]=="comsol" and (not native.get("first_submit_ns")
                or (closed and events.get("reopen")=="VERIFIED"))):
        from .paper_visual import context
        try:
            if native.get("first_submit_ns"):
                evidence,_=context(root,doc,report,plan,native,render=False)
            else:
                evidence,_=context(root,doc,report,plan,dict(input_sha256=asset_hash),build_asset=asset,render=False)
            report["visual_review"]=evidence
        except (ImportError,OSError,ValueError,KeyError,TypeError,RuntimeError) as exc:
            report["visual_review"]=dict(status="UNRESOLVED",reason=str(exc))
    report["correction_entry"] = continuation(doc,report,execute)
    from .review_handoff import review
    report["review_handoff"] = review(doc, report, native, execute)
    publish(folder, report, doc)
    if closed and not changed and not posthoc and supplement is None:
        try:
            from .round_review import baseline
            baseline(root,doc,report,native,events,findings,folder)
        except Exception as exc:
            import warnings
            warnings.warn('Baseline review unavailable: '+str(exc))
    return report, folder


def continue_authorized(path, report, execute):
    """Only a configured, authorized improvement task opts into native attempts."""
    if not execute or report["verdict"] not in ("REVIEW","FAILED"):
        return None
    if report.get("effective_task") and Path(report["effective_task"]).resolve()!=Path(path).resolve():
        target=Path(report["effective_task"]).resolve(strict=True)
        from .campaign import compile_task
        if (target.parent!=Path(path).resolve().parent or target!=compile_task(Path(path))
                or digest(read(target))!=report["task_sha256"]):
            raise ValueError("changed effective task")
        path=target
    doc = read(path)
    from .trial_policy import continuation
    if continuation(doc,report,execute) != "ENTER_CORRECTION":
        return None
    from .numerical_verification import supported
    if (supported(report) and doc.get("construction") and "inlet_area_target" in doc["improvement"]
            and report["verdict"]=="REVIEW"):
        from .cad_correction import correct
        result=correct(path,True)
        if result:
            return result
    if doc.get("ordinary_recovery") and report["native_state"]=="CLOSED":
        plan,=local_cases.selected(path.parent/doc["plan"])
        ref=managed_job.stop_path(path.parent,doc["revision"]["stop_receipt"])
        if not ref.is_file() and not doc.get("improvement",{}).get("max_revisions")==0:
            if plan["solver"]=="comsol":
                from .java_study_stop import ensure
            else:
                from .study_stop import ensure
            ensure(path)
    elif doc.get("study") and report["native_state"]=="CLOSED":
        from .study_stop import ensure
        ensure(path)
    from .improve_case import run as improve
    result = improve(path, True)
    fields=("state","new_submissions","best","reason","deadline_ns","agent_request","decisions","agent_calls","research_failure","research_summary","next_review","estimated_with_reserve_s","trial_basis",
            "control_review","read_only_recheck","actions","policy_calls")
    if result.get("verification") or result.get("state")=="TIMEOUT":
        fields+=("verification","verification_progress","history")
    if result.get("state")=="TIMEOUT":
        fields+=("proposal",)
    return {key: result.get(key) for key in fields}


def main(argv):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("task", type=Path)
    parser.add_argument(
        "--built", action="store_true", help="record this newly generated native input"
    )
    parser.add_argument(
        "--execute",
        action="store_true",
        help="submit the matched ordinary case via the frozen local runner",
    )
    group = parser.add_mutually_exclusive_group()
    group.add_argument("--draft", nargs="+", help="ordered task paths relative to new campaign file")
    group.add_argument("--research-only",action="store_true",help="Evidence continuation without builds or submission")
    group.add_argument("--progress", action="store_true", help="read campaign and ledger summaries")
    group.add_argument('--archive', type=Path, help='new destination for offline campaign or case evidence')
    args = parser.parse_args(argv)
    if (args.draft or args.progress or args.archive or args.research_only) and (args.execute or args.built):
        parser.error("draft, progress and archive cannot execute or build")
    try:
        from . import campaign
        if args.research_only:
            from .c3_research import prepare
            outcome=prepare(args.task)
            print(encode(outcome))
            return 0 if outcome["state"]=="REVIEW_READY" else 2
        if args.archive:
            from .campaign_export import export
            return export(args.task,args.archive)
        if args.draft:
            return campaign.draft(args.task, args.draft)
        if args.progress:
            return campaign.progress(args.task)
        spec=read(args.task)
        if "tasks" in spec:
            return campaign.run(args.task,spec,args.execute,args.built)
        result,folder,follow,args.task=campaign.one(args.task,args.execute,args.built)
        if follow and read(args.task).get("improvement",{}).get("parameter_learning") in ("study-v2","study-v3"):
            try:
                from .study_summary import publish_study
                publish_study(folder,read(folder/"improvement.json"))
            except Exception as exc:
                import sys
                print("Optional study summary unavailable:",str(exc)[:240],file=sys.stderr)
        if follow and read(args.task).get("study"):
            from .science_report import replace
            replace(folder/"progress.json",encode(follow))
            current = folder/"report.md"
            if (folder/"improvement.json").is_file():
                saved=read(folder/"improvement.json")
                if saved.get("state")==follow.get("state"):
                    rows=["| 原生作业 | 实际步数 | 判定 | 最大归一化误差 | 参数 |",
                          "|---|---:|---|---:|---|"]
                    for trial in saved.get("history",[]):
                        rows.append("| {} | {} | {} | {} | {} |".format(
                            Path(trial.get("folder") or "").name,
                            trial.get("events",{}).get("actual_iterations") or "UNKNOWN",
                            trial.get("decision"),trial.get("objective","—"),
                            json.dumps(trial.get("point"),ensure_ascii=False)))
                    replace(current,current.read_text(encoding="utf8")+"\n\n## 实际试验记录\n\n"+"\n".join(rows)+"\n")
            replace(current,current.read_text(encoding="utf8")+"\n## 同工况自动纠偏\n\n"
                    +"首轮与后续试验分别记录。最终选择见下表。\n\n```json\n"+
                    encode(follow)+"\n```\n")
        print(
            encode(
                {
                    "verdict": result["verdict"],
                    **({"final_state":follow["state"]} if follow else {}),
                    "improvement": follow,
                    "next": result["next"],
                    "report": str(folder / "report.md"),
                }
            )
        )
        if args.execute and result["native_state"] == "TIMEOUT":
            return 124
        return int(args.execute and result["verdict"] != "PASS"
                   and (follow or {}).get("state") != "CONDITIONAL_PASS")
    except (
        ValueError,
        TypeError,
        KeyError,
        OSError,
        RuntimeError,
        AttributeError,
    ) as exc:
        message=str(exc)
        code=next((k for k in ("HOLD_APPROVAL_IO","HOLD_APPROVAL","HOLD_TRUST","HOLD_URF","R4 REVIEW")
                   if message.startswith(k)), "HOLD_IO" if isinstance(exc,OSError) else "HOLD_CONFIG")
        print(encode({"error":message,"state":code,"winerror":getattr(exc,"winerror",None)}))
        return 2

if __name__=="__main__":
    import sys
    raise SystemExit(main(sys.argv[1:]))

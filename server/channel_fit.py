"""Conditional fitting for new native channel jobs. One budget unit per solver submission."""

import argparse
import hashlib
import json
import math
import time
from copy import deepcopy
from decimal import Decimal
from importlib.util import find_spec
from pathlib import Path

from . import channel
from .calibration import CalibrationLedger
from .fit_search import posterior, search
from .scientific_readback import number

UNITS = {
    "water.cp": "J/(kg K)",
    "water.k": "W/(m K)",
    "water.mu": "Pa s",
    "water.rho": "kg/m3",
    "silicon.k": "W/(m K)",
    "base_m": "m",
    "height_m": "m",
    "width_m": "m",
    "length_m": "m",
}
METRICS = {
    "bulk_rise_k",
    "outlet_bulk_k",
    "outlet_area_k",
    "base_area_k",
    "inlet_kg_s",
    "outlet_kg_s",
}


def residual(value, target):
    ref = Decimal(str(number(target["value"])))
    scale = abs(ref) * Decimal("0.15")
    if "abs_tol" in target:
        scale = Decimal(str(number(target["abs_tol"], True)))
    if not scale:
        raise ValueError("zero reference requires abs_tol")
    z = (Decimal(str(number(value))) - ref) / scale
    result = number(float(z))
    return math.copysign(math.nextafter(1.0, 0.0), result) if abs(z) < 1 <= abs(result) else result


def validate(plan):
    allowed = {
        "solver",
        "version",
        "base",
        "locked",
        "budget",
        "variables",
        "train",
        "holdout",
        "method",
        "min_improvement",
        "issue",
        "measurement_sd",
        "discrepancy_sd",
        "re_diagnostic",
        "response",
    }
    if set(plan) - allowed:
        raise ValueError("unknown plan field")
    channel.compile_case(plan["base"])
    if (
        plan["solver"] not in ("comsol", "fluent")
        or not isinstance(plan["version"], str)
        or not plan["version"].strip()
    ):
        raise ValueError("solver and version required")
    if not isinstance(plan["locked"], list) or any(not isinstance(k, str) for k in plan["locked"]):
        raise ValueError("invalid locked fields")
    if plan.get("issue") not in (None, "GEOMETRY", "BOUNDARY", "NUMERICAL", "METRIC"):
        raise ValueError("unknown diagnosis")
    number(plan.get("re_diagnostic", 0.05), True)
    budget = plan["budget"]
    if type(budget) is not int or budget < 1:
        raise ValueError("positive native budget")
    if number(plan.get("min_improvement", 0)) < 0:
        raise ValueError("min_improvement must be nonnegative")
    variables = plan["variables"]
    method = plan.get("method", "auto")
    if not variables or method not in {
        "auto",
        "scalar",
        "gp",
        "least_squares",
        "morris",
        "oat",
        "grid",
    }:
        raise ValueError("specify tentative variables and a supported method")
    if method in ("scalar", "grid") and len(variables) != 1:
        raise ValueError("one parameter required")
    start = []
    for name, spec in variables.items():
        if (
            name not in UNITS
            or spec["origin"] != "tentative"
            or name in plan["locked"]
            or name.split(".")[0] in plan["locked"]
            or not isinstance(spec["evidence"], str)
            or not spec["evidence"].strip()
            or spec["unit"] != UNITS[name]
        ):
            raise ValueError("locked, unsupported or unevidenced parameter: " + name)
        lo, hi = map(lambda x: number(x, True), spec["bounds"])
        value = plan["base"]
        for key in name.split("."):
            value = value[key]
        if not lo <= value <= hi or lo == hi:
            raise ValueError("baseline outside prior")
        start.append((value - lo) / (hi - lo))
    ids, flows = set(), set()
    for case in plan["train"] + plan["holdout"]:
        if set(case) != {"id", "re", "targets"}:
            raise ValueError("only Re may vary between conditions")
        flow = number(case["re"], True)
        if (
            not isinstance(case["id"], str)
            or not case["id"].strip()
            or case["id"] in ids
            or flow in flows
            or not case["targets"]
        ):
            raise ValueError("duplicate case, flow or missing targets")
        ids.add(case["id"])
        flows.add(flow)
        for name, target in case["targets"].items():
            if name not in METRICS:
                raise ValueError("unsupported observable")
            if set(target) - {"value", "abs_tol", "near_zero"} or (
                target.get("near_zero") and "abs_tol" not in target
            ):
                raise ValueError("check target definition and near-zero tolerance")
            if "abs_tol" in target and target["value"] != 0 and target.get("near_zero") is not True:
                raise ValueError("absolute tolerance reserved for predeclared near-zero references")
            residual(target["value"], target)
    if not plan["train"] or budget < len(ids):
        raise ValueError("need baseline budget plus reserved holdouts")
    if method == "grid":
        if (
            len({tuple(c["targets"]) for c in plan["train"]}) != 1
            or len(plan["train"][0]["targets"]) != 1
        ):
            raise ValueError("grid posterior requires one shared metric")
        if budget < 3 * len(plan["train"]) + len(plan["holdout"]):
            raise ValueError("baseline and at least two grid points required")
        for key in ("measurement_sd", "discrepancy_sd"):
            number(plan[key], True)
    if plan.get("response") not in (None, "smooth", "expensive", "nonsmooth"):
        raise ValueError("unknown response")
    if method in ("least_squares", "scalar") and find_spec("scipy") is None:
        raise ValueError("install the calibration extra to use SciPy")
    return start


def diagnose(p, receipt, plan):
    if receipt["phase"] != "COMPLETE" or not receipt["solve_requested"]:
        return "FAILED"
    if receipt["convergence"] not in ("REPORTED", "STATIONARY_RETURNED_NONEMPTY"):
        return "NUMERICAL"
    if receipt.get("coupled", ["Coupled", "Coupled"]) != ["Coupled", "Coupled"]:
        return "BOUNDARY"
    if "inlet_kind" in receipt and receipt["inlet_kind"] != "Inflow":
        return "BOUNDARY"
    if not math.isclose(number(receipt["applied_w"]), p["power_w"], rel_tol=1e-6):
        return "BOUNDARY"
    if not math.isclose(number(receipt["inlet_k"]), p["inlet_k"], abs_tol=1e-7):
        return "BOUNDARY"
    if abs(number(receipt["measured_re"]) / p["re"] - 1) > plan.get("re_diagnostic", 0.05):
        return "INLET"
    return None


def native(plan, model, folder):
    path = folder.with_suffix(".json")
    channel.write(path, model)
    args = [plan["solver"], str(path), str(folder), "--version", plan["version"], "--solve"]
    if channel.main(args):
        raise RuntimeError("channel failed: " + str(folder))
    manifest = json.loads((folder / "manifest.json").read_bytes())
    if manifest["exit_code"] or not {"status.json", "input.json"} <= manifest["sha256"].keys():
        raise RuntimeError("missing native receipt")
    for name, digest in manifest["sha256"].items():
        if hashlib.sha256((folder / name).read_bytes()).hexdigest() != digest:
            raise RuntimeError("artifact changed")
    receipt = json.loads((folder / "status.json").read_bytes())
    expected = {"result.mph"} if plan["solver"] == "comsol" else {"result.cas.h5", "result.dat.h5"}
    if not expected <= manifest["sha256"].keys():
        raise RuntimeError("missing native solution")
    if receipt["solver"] != plan["solver"] or receipt["derived"] != channel.compile_case(model):
        raise RuntimeError("wrong model or solver")
    return receipt


class Stop(Exception):
    pass


def save_provenance(result, plan):
    if result["origin"] != "fitted":
        return
    best, revision, notes = result["best"], result["plan_sha256"], result["search"]
    train, variables, events = plan["train"], plan["variables"], result["runs"]
    ledger = CalibrationLedger()
    frozen = hashlib.sha256(
        (revision + json.dumps(best["params"], sort_keys=True)).encode()
    ).hexdigest()
    for key, value in best["params"].items():
        ledger.fit(
            parameter_id=key,
            value=value,
            unit=UNITS[key],
            target_claim_id="train:" + revision,
            method=notes["method"],
            run_id=",".join(best["folders"]),
            bounds=variables[key]["bounds"],
            data_ids=[c["id"] for c in train],
            model_revision=frozen,
            spec_revision=revision,
        )
    if "holdout" in result:
        files = [e["folder"] + "/status.json" for e in events if e["stage"] == "HOLDOUT"]
        for key in variables:
            ledger.record_holdout(
                parameter_id=key,
                claim_id="holdout:" + revision,
                partition={"data_ids": [c["id"] for c in plan["holdout"]]},
                frozen_parameter_ids=list(variables),
                frozen_model_revision=frozen,
                holdout_run_id=",".join(files),
                score={"joint": {"status": result["validation"]}},
                evidence_paths=files,
            )
    result["ledger"] = ledger.snapshot()


def run(plan, root, solve=native):
    plan = deepcopy(plan)
    start = validate(plan)
    if plan.get("issue"):
        raise ValueError("resolve declared issue before any submission: " + plan["issue"])
    root.mkdir(parents=True, exist_ok=False)
    channel.write(root / "plan.json", plan)
    history, events, notes = [], [], {"variables": list(plan["variables"])}
    revision = hashlib.sha256((root / "plan.json").read_bytes()).hexdigest()
    result = dict(
        plan_sha256=revision,
        history=history,
        runs=events,
        search=notes,
        validation="NOT_RUN",
        origin="baseline",
        feasible=[],
        budget=plan["budget"],
    )
    variables = plan["variables"]
    train = plan["train"]
    limit = plan["budget"] - len(plan["holdout"])
    best = None
    begin = time.monotonic()

    def remaining():
        return (limit - len(events)) // len(train)

    def record():
        channel.write(root / "result.json", result)
        lines = ["<html><meta charset=utf-8><title>Native runs</title><pre>"]
        total = max(0.001, time.monotonic() - begin)
        for i, e in enumerate(events, 1):
            left = int(80 * e["start"] / total)
            bars = max(1, round(80 * e.get("seconds", 0) / total))
            lines.append(
                f"{i:03} {e['stage']:10} {e['state']:10} "
                + " " * left
                + "#" * bars
                + f" {e.get('seconds', 0):.2f}s"
            )
        (root / "timeline.html").write_text("\n".join(lines + ["</pre></html>"]), encoding="utf8")

    def measure(cases, params, stage):
        z, errors, rows = [], [], []
        for case in cases:
            model = deepcopy(plan["base"])
            model["re"] = case["re"]
            for name, value in params.items():
                obj = model
                *parts, key = name.split(".")
                for part in parts:
                    obj = obj[part]
                obj[key] = value
            folder = root / f"run-{len(events) + 1:04}"
            event = dict(
                stage=stage,
                case=case["id"],
                params=params,
                folder=folder.name,
                start=time.monotonic() - begin,
                state="RUNNING",
            )
            events.append(event)
            record()
            try:
                receipt = solve({k: plan[k] for k in ("solver", "version")}, model, folder)
                reason = diagnose(channel.compile_case(model), receipt, plan)
                event["diagnostics"] = {
                    k: receipt.get(k)
                    for k in ("convergence", "measured_re", "applied_w", "net_heat_in_w", "thermal")
                }
                if reason:
                    event.update(state="FAILED" if reason == "FAILED" else "HOLD", reason=reason)
                    raise Stop(reason)
                row = {}
                for name, target in case["targets"].items():
                    value = receipt["thermal"][name] if name == "bulk_rise_k" else receipt[name]
                    r = residual(value, target)
                    z.append(r)
                    errors.append(value - target["value"])
                    row[name] = dict(value=value, normalized=r, passed=abs(r) < 1)
                rows.append(row)
                event.update(state="MEASURED", metrics=row)
            except Stop:
                raise
            except Exception as exc:
                event.update(state="FAILED", error=str(exc))
                raise Stop("FAILED") from exc
            finally:
                event["seconds"] = time.monotonic() - begin - event["start"]
                record()
        return dict(params=params, residuals=z, errors=errors, J=max(map(abs, z)), metrics=rows)

    def evaluate(x):
        nonlocal best
        x = [float(v) for v in x]
        if len(x) != len(start) or not all(0 <= v <= 1 for v in x):
            raise ValueError("invalid candidate")
        for row in history:
            if row["x"] == x:
                return row
        if remaining() < 1:
            raise Stop("BUDGET")
        params = {}
        for v, (name, spec) in zip(x, variables.items(), strict=True):
            lo, hi = spec["bounds"]
            params[name] = min(hi, max(lo, lo + v * (hi - lo)))
        if not history:
            for key in params:
                value = plan["base"]
                for part in key.split("."):
                    value = value[part]
                params[key] = value
        offset = len(events)
        row = measure(train, params, "BLIND" if not history else "CALIBRATE")
        row["folders"] = [e["folder"] for e in events[offset:]]
        row["x"] = x
        protected = best and any(
            abs(a) < 1 <= abs(b) for a, b in zip(best["residuals"], row["residuals"], strict=True)
        )
        if best and not protected and 0 < best["J"] - row["J"] <= plan.get("min_improvement", 0):
            row["decision"] = "HOLD"
            history.append(row)
            raise Stop("NUMERICAL")
        if best is None or (not protected and row["J"] < best["J"]):
            row["decision"] = "KEEP" if history else "BASELINE"
            best = row
            result.update(best=best, origin="fitted" if history else "baseline")
        else:
            row["decision"] = "REVERT"
        history.append(row)
        if row["J"] < 1:
            result["feasible"].append(params)
        record()
        if row["J"] < 1 and plan.get("method") != "grid":
            raise Stop("TARGET")
        return row

    try:
        try:
            evaluate(start)
            if remaining():
                method = plan.get("method", "auto")
                if method == "auto" and plan.get("response") in ("expensive", "nonsmooth"):
                    method = "gp"
                elif method == "auto" and plan.get("response") == "smooth" and 1 < len(start) < 4:
                    method = "least_squares"
                search(method, start, evaluate, history, remaining, notes)
            result["stop"] = "SEARCH_DONE" if remaining() else "BUDGET"
        except Stop as exc:
            result["stop"] = str(exc)
            if str(exc) not in ("TARGET", "BUDGET"):
                return result
        if plan.get("method") == "grid" and len(history) > 1:
            grid = [next(h for h in history if h["x"] == [x]) for x in notes["grid"]]
            notes["posterior"] = list(
                zip(
                    [h["params"] for h in grid],
                    posterior(grid, plan["measurement_sd"], plan["discrepancy_sd"]),
                    strict=True,
                )
            )
        result["train_pass"] = best["J"] < 1
        channel.write(root / "frozen.json", best["params"])
        save_provenance(result, plan)
        record()
        if plan["holdout"]:
            try:
                validation = measure(plan["holdout"], best["params"], "HOLDOUT")
                result.update(
                    holdout=validation, validation="PASS" if validation["J"] < 1 else "MISS"
                )
            except Stop as exc:
                result["validation"] = str(exc)
        save_provenance(result, plan)
        return result
    finally:
        record()


def main(argv):
    parser = argparse.ArgumentParser()
    parser.add_argument("plan", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--execute", action="store_true")
    args = parser.parse_args(argv)
    plan = json.loads(args.plan.read_text(encoding="utf-8-sig"))
    validate(plan)
    if plan.get("issue"):
        print("Repair before calibration:", plan["issue"])
        return 1
    if not args.execute:
        print("Plan checked. No native submission.")
        return 0
    result = run(plan, args.output)
    print(result["stop"], result["validation"])
    return (
        0 if "train_pass" in result and result["validation"] in ("NOT_RUN", "PASS", "MISS") else 1
    )

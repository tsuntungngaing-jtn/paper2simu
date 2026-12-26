"""Read-only comparison of two pre-bound, independently reopened Fluent solutions."""
from fractions import Fraction
from pathlib import Path
import re

from . import clinic_reconcile, local_cases, science_workflow as wf
from .clinic_approval import sha
from .clinic_urf import ALIASES, PROFILES


def require(ok, reason):
    if not ok:
        raise ValueError("paired Nu: " + reason)


def positive(value):
    require(type(value) in (int, float) and 0 < value < float("inf"), "invalid scalar")
    return Fraction(str(value))


def validate(doc, plan, root):
    """No paper target for a standalone control. Freeze the complete pair in both tasks."""
    spec = doc["paired_nu"]
    common = spec["common"]
    members = spec["members"]
    require(doc.get("metrics", {}) == {} and set(members) == {"H0", "smooth"}
            and spec["formula"] == "area-corrected-nu-v1"
            and positive(spec["reference"]) == Fraction(93, 100)
            and spec["source"] == "Fig16a", "expected dedicated pair contract")
    require(positive(common["U_m_s"]) == 1 and positive(common["Re"]) == Fraction(519, 4)
            and common["Tw"] == "heated-area-mean-K"
            and common["Tf"] == "fluid-volume-mean-K"
            and common["boundary"] and isinstance(common["properties"], dict) and common["properties"], "different condition or definition")
    for key in ("q_W_m2", "Aw_m2", "Dh_m", "kf_W_mK"):
        positive(common[key])
    require(spec["paper"] == doc["paper"] == plan["paper"] and plan["solver"] == "fluent"
            and common["version"] == plan["version"] in PROFILES
            and doc["physics"] == common["boundary"], "paper, physics or route")
    for member in members.values():
        positive(member["Acon_m2"])
        require(re.fullmatch("[a-f0-9]{64}", member["review_sha256"]), "missing setup review")
        zones = member["contact"]
        require(isinstance(zones, list) and zones and all(
            isinstance(z, str) and z.strip() and "shadow" not in z.casefold() for z in zones)
            and len({z.strip().casefold() for z in zones}) == len(zones), "contact side")
        require(re.fullmatch("[a-f0-9]{64}", member["case_sha256"])
                and all(isinstance(member[k], str) and member[k].strip()
                        for k in ("case_id", "operation_id", "heater", "fluid", "Tw", "Tf"))
                and member["Tw"] != member["Tf"], "incomplete selection")
    for k in ("case_id", "operation_id", "case_sha256"):
        require(len({v[k].strip().casefold() for v in members.values()}) == 2, "duplicate " + k)
    role = plan["nu_role"]
    require(role in members and isinstance(plan["reports"], list), "invalid report mapping")
    member = members[role]
    require(local_cases.identity(plan) == local_cases.identity(doc)
            == local_cases.identity(dict(member, paper=spec["paper"]))
            and plan["case_sha256"] == member["case_sha256"]
            and all(plan["reports"].count(member[k]) == 1 for k in ("Tw", "Tf")),
            "wrong member, dataset or report")
    # The reviewed setup export is independent of the editable task and plan.
    review = root / "nu-setup.json"
    require(not review.is_symlink() and sha(review) == member["review_sha256"], "setup digest")
    setup = wf.read(review)
    expected = {member["Tw"]: ["area-weighted-average", member["heater"], "K"],
                member["Tf"]: ["volume-average", member["fluid"], "K"]}
    require(setup["reports"] == expected and setup["common"] == common
            and setup["case_sha256"] == plan["case_sha256"]
            and setup["role"] == role and setup["contact"] == member["contact"]
            and setup["Acon_m2"] == member["Acon_m2"] and sha(review) == member["review_sha256"],
            "different native selection")
    frozen = dict(contract=spec, role=role, plan_sha256=local_cases.fr.content_digest(plan))
    if doc.get("paper_file"):
        frozen["paper_sha256"] = sha(root/doc["paper_file"])
    return frozen


def preflight(root, doc):
    """Bind this role to its actual prepared input before consultation or approval."""
    path = (root / doc["plan"]).resolve(strict=True)
    require(path.parent == root, "external plan")
    plan, = local_cases.selected(path)
    frozen = validate(doc, plan, root)
    asset = (root / plan["case"]).resolve(strict=True)
    require(asset.parent == root and sha(asset) == plan["case_sha256"], "input changed")
    return frozen


def scalar(raw, key):
    matches = [item[key] for item in (raw if isinstance(raw, list) else [raw]) if key in item]
    require(len(matches) == 1, "missing or ambiguous report")
    value = matches[0]
    if isinstance(value, list):
        require(len(value) == 1, "ambiguous component")
        value = value[0]
    return positive(value)


def _nu(common, member, raw):
    delta = scalar(raw, member["Tw"]) - scalar(raw, member["Tf"])
    require(delta > 0, "nonpositive temperature difference")
    return (positive(common["q_W_m2"]) * positive(common["Aw_m2"]) * positive(common["Dh_m"])
            / (positive(common["kf_W_mK"]) * positive(member["Acon_m2"]) * delta))


def _read(path, role):
    path = Path(path).resolve(strict=True)
    doc = wf.read(path)
    plan_path = (path.parent / doc["plan"]).resolve(strict=True)
    plan, = local_cases.selected(plan_path)
    frozen = validate(doc, plan, path.parent)
    require(plan_path.parent == path.parent and frozen["role"] == role, "wrong role")
    row, = local_cases.run(plan_path, status=True)
    require(row["state"] == "CLOSED" and row.get("terminal_sha256"), "no sealed result")
    folder = Path(row["folder"]).resolve(strict=True)
    require(folder.parent == path.parent / ".paper2simu-local", "foreign dataset")
    paper, case, op = local_cases.identity(plan)
    pin = path.parent / ".paper2simu-science" / wf.digest([paper, case])[:24] / "submitted.json"
    require(not pin.is_symlink() and pin.resolve(strict=True).is_relative_to(path.parent),
            "foreign snapshot")
    binding = wf.read(pin)
    require(binding["paired_nu"] == frozen and binding["operation"] == op
            and binding["asset_sha256"] == row["input_sha256"] == plan["case_sha256"]
            and row["science_snapshot_sha256"] == wf.digest(binding) == sha(pin)
            and row["plan_sha256"] == frozen["plan_sha256"], "changed submission")
    audit = clinic_reconcile.inspect_pair_member(row, folder)
    require(audit["classification"] == "MATCHED_RECEIPTS", audit.get("reason", "unverified"))
    terminal = wf.read(folder / "terminal-c2.json")
    require(sha(folder / "terminal-c2.json") == row["terminal_sha256"]
            and all(row[k] == terminal[k] for k in ("science_snapshot_sha256", "readback",
                    "ready", "saved", "returned", "guard", "folder")), "unbound readback")
    staged = wf.read(folder / "plan.json")
    require(staged == dict(plan, case=str((path.parent / plan["case"]).resolve()),
                          round=plan.get("round", 1)), "different staged plan")
    rb = terminal["readback"]
    versions = ALIASES[PROFILES[plan["version"]][0]]
    require(rb["version"] in versions and terminal["ready"]["version"] in versions, "wrong route")
    spec = frozen["contract"]
    paper_hash = frozen.get("paper_sha256")
    if binding.get("approval_key") or row.get("authorization_sha256"):
        require(binding.get("approval_key") and row.get("authorization_sha256")
                and binding["approved_task_sha256"] == sha(path), "unsigned or changed task")
        require(paper_hash, "missing signed paper")
    return spec, _nu(spec["common"], spec["members"][role], rb["raw"]), terminal["saved"], row["terminal_sha256"], paper_hash


def compare(h0, smooth):
    spec, nu, a, h, paper = _read(h0, "H0")
    other, nu0, b, s, other_paper = _read(smooth, "smooth")
    require(paper == other_paper and wf.digest(spec) == wf.digest(other) and h != s and all(a[k] != b[k] for k in a),
            "mixed or reused dataset")
    return _score(spec, nu, nu0, h, s)


def _score(spec, nu, nu0, h, s):
    require(nu > 0 and nu0 > 0, "nonpositive Nu")
    ratio = nu / nu0
    ref = positive(spec["reference"])
    error = abs(ratio - ref) / ref
    return dict(Nu=float(nu), Nu0=float(nu0), nu_ratio=float(ratio), reference=spec["reference"],
                relative_error=float(error), metric_status="PASS" if error < Fraction(15, 100) else "FAIL",
                terminal_sha256={"H0": h, "smooth": s}, contract_sha256=wf.digest(spec))


if __name__ == "__main__":
    import argparse
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("h0")
    parser.add_argument("smooth")
    args = parser.parse_args()
    try:
        print(wf.encode(compare(args.h0, args.smooth)))
    except (ValueError, KeyError, TypeError, OSError, ArithmeticError) as exc:
        parser.error(str(exc))

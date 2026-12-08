"""Pure local-policy schema and bounded research checks; no host enrollment or I/O."""
from .native_first import digest
from .review_authority import content_digest, require_permission as require


BASELINE = "BASELINE_SINGLE_WRITER"
MODE = "UNATTENDED"
PREPARATION = {"model_path", "mph_sha256", "study_tag", "output_root",
               "result_path", "version", "cores", "progress_path"}
POLICY_FIELDS = {"schema", "host", "administrator_sid", "execution_profile", "execution_mode",
                 "strict_required", "review_requirement", "human_hold", "independent_veto",
                 "resource_id", "executor_id", "endpoint_id", "coordination_db", "enrollment",
                 "roots", "output_root", "resource_receipt", "reconciliation_trust", "legacy_migration",
                 "worker_python", "worker_python_sha256", "source_sha256", "audit_dir",
                 "authorization_expires_ns", "submission_window_expires_ns", "max_submissions",
                 "historical_submission_count", "counted_job_ids", "production_clock",
                 "clock_enrollment", "clock_contract", "fixtures", "production", "phase_review"}


FIXTURE_SCHEMA = "pc10-independent-fixtures/1"
PRODUCTION_FIELDS = {"production_clock", "clock_enrollment", "clock_contract", "production", "phase_review"}


def fixture_only(policy):
    return policy.get("schema") == FIXTURE_SCHEMA


def fixture_grant_digest(p):
    """Bind the exact test grant without a circular digest of the resource receipt."""
    return content_digest({key: value for key, value in p.items() if key != "resource_receipt"})


OPTIONAL_POLICY_FIELDS = {"research", "window_authorization"}


def validate_policy(p):
    require(isinstance(p, dict), "exact local task policy required")
    standalone = fixture_only(p)
    required = POLICY_FIELDS - PRODUCTION_FIELDS if standalone else POLICY_FIELDS
    optional = set() if standalone else OPTIONAL_POLICY_FIELDS
    require(required <= set(p) <= required | optional
            and p["schema"] in {"pc10-native-policy/1", FIXTURE_SCHEMA},
            "exact local task policy required")
    require(p["execution_profile"] == BASELINE and p["execution_mode"] == MODE
            and p["strict_required"] is False and p["review_requirement"] == "ADVISORY"
            and p["human_hold"] is False and p["independent_veto"] is False,
            "this entry requires an explicitly approved advisory baseline; preserve strict or mandatory review")
    require(p["enrollment"] in {"FIRST", "RESTORE"} and (standalone or p["clock_enrollment"] in {"FIRST", "RESTORE"}),
            "explicit first enrollment or restore required")
    require(all(isinstance(p[k], str) and p[k].strip() for k in
        ("host", "administrator_sid", "resource_id", "executor_id", "endpoint_id")),
        "actual host, administrator and resource identities required")
    require(type(p["legacy_migration"]) is bool
            and (not p["legacy_migration"] or p["reconciliation_trust"] is not None),
            "legacy migration requires existing trust")
    require(type(p["submission_window_expires_ns"]) is int and p["submission_window_expires_ns"] > 0
            and (p["authorization_expires_ns"] is None or
                 type(p["authorization_expires_ns"]) is int and p["authorization_expires_ns"] > 0),
            "actual operational expiry required; no invented appointment")
    require((p["max_submissions"] is None or type(p["max_submissions"]) is int and p["max_submissions"] > 0)
            and type(p["historical_submission_count"]) is int and p["historical_submission_count"] >= 0
            and isinstance(p["counted_job_ids"], list)
            and len(set(p["counted_job_ids"])) == len(p["counted_job_ids"])
            and len(p["counted_job_ids"]) <= p["historical_submission_count"],
            "preserve original operational submission count/limit")
    require(digest(p["worker_python_sha256"]) and digest(p["source_sha256"]), "actual pinned worker and source required")
    require(isinstance(p["roots"], list) and p["roots"] and len(set(p["roots"])) == len(p["roots"])
            and p["output_root"] in p["roots"], "exact complete participating roots required")
    if not standalone:
        cc = p["clock_contract"]
        require(isinstance(cc, dict) and set(cc) == {"case_id", "budget_seconds", "contract_sha256", "history"}
                and cc["budget_seconds"] == 14400 and digest(cc["contract_sha256"])
                and isinstance(cc["history"], list), "original P044 cumulative native-time contract required")
    require(isinstance(p["fixtures"], list) and len(p["fixtures"]) == 2
            and {f.get("mode") for f in p["fixtures"]} == {"normal", "stop"}, "exact normal and stop fixtures required")
    ops = p["fixtures"] if standalone else [*p["fixtures"], p["production"]]
    require(len({o["operation_id"] for o in ops}) == len(ops) and len({o["run_id"] for o in ops}) == len(ops),
            "distinct immutable operation/run IDs required")
    for o in ops:
        require(set(o) == {"mode", "operation_id", "run_id", "case_id", "preparation", "cap_seconds", "stop_seconds"}
                and all(isinstance(o[k], str) and 0 < len(o[k]) <= 128
                        and all(c.isalnum() or c in "_-:" for c in o[k])
                        for k in ("operation_id", "run_id", "case_id")),
                "exact bounded operation identifiers required")
        require(type(o["cap_seconds"]) is int and 0 < o["cap_seconds"] <= 86400,
                "bounded independent outer safety cap required")
        pr = o["preparation"]
        require(isinstance(pr, dict) and set(pr) == PREPARATION and digest(pr["mph_sha256"])
                and pr["output_root"] == p["output_root"], "exact approved model preparation required")
        if o["mode"] == "stop":
            require(type(o["stop_seconds"]) is int and 0 < o["stop_seconds"] < o["cap_seconds"],
                    "shorter independent stop budget required")
        else:
            require(o["stop_seconds"] is None, "unexpected stop fixture duration")
    require(all(f["case_id"].startswith("fixture:") and f["cap_seconds"] <= 1800
                for f in p["fixtures"]), "separate bounded fixture cases required")
    if standalone:
        require(type(p["authorization_expires_ns"]) is int
                and p["authorization_expires_ns"] > 0,
                "independent test authorization must expire")
    else:
        prod = p["production"]
        require(prod["mode"] == "production" and prod["case_id"] == cc["case_id"]
                and all(f["case_id"] != cc["case_id"]
                        and f["preparation"]["mph_sha256"] != prod["preparation"]["mph_sha256"]
                        for f in p["fixtures"]), "separate test cases/models/budgets required")
    require(len({o["preparation"]["result_path"] for o in ops}) == len(ops)
            and len({o["preparation"]["progress_path"] for o in ops}) == len(ops),
            "fresh distinct result and progress paths required")
    if "research" in p:
        from .pc10_research_plan import planned_trials
        require(isinstance(p["research"],dict), "explicit research scope required")
        trials = planned_trials(p)
        generated = [x["operation"] for x in trials]
        require(len({o["operation_id"] for o in ops+generated}) == len(ops+generated)
                and len({o["run_id"] for o in ops+generated}) == len(ops+generated)
                and all(len({o["preparation"][k] for o in ops+generated}) == len(ops+generated)
                        for k in ("result_path","progress_path")), "candidate identities and output paths must be unique")
    return p



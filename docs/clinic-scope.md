# Read-only research scope review

Use the existing Clinic reviewer from a trusted checkout containing both
commits. The original draft command is unchanged. No service, solver hook,
workflow filter or branch rule is installed.

    python -B scripts/clinic_review.py --scope e361cf8e9430aad5b8c5d3c42782f95ce3b3759a f950e5658f32e05d3509ac2d5ab5cd20a5d1b360 docs/clinic-report-review.json

Before evaluating a candidate, freeze the baseline, request or reproduced
failure, protected scope and expected impact. Independently inspect the
intended edits. Record SHA-256 of each reviewed Git blob (raw repository
bytes) in a separate trusted plan. Never auto-enroll a candidate from its
own diff. The example pins a previously inspected reporting change.
The comparison detects drift from that review. It cannot infer scientific
necessity or authenticate a plan. Keep the plan outside candidate control.

The review covers committed differences only. Run it on the isolated
scientific commit range. Review tooling and its tests separately. An
aggregate diff including tooling must fail a science-only plan.
Only existing regular files for scientific inputs, reports and the
microchannel example are eligible. Each needs an exact reviewed digest.
New paths, copies, removals, mode changes and unlisted content fail.
JSON checks give old and new hunk ranges (start,count), or metadata
for changes without text. Exit zero means a nonempty matching diff.
Failure or invalid input returns nonzero. No approval is issued.

## Reproduction

Missing pairing used to display a warning only for an absent key.
Null, empty object, empty string and spaces hid the warning. The report
now preserves it for empty pairings. Optional research_rounds is an
ordered list of records with round, analysis, hypothesis, basis, trial,
objective, decision and unknown. Use the basis for a source locator and
applicability, and objective for constraints and comparison window.
Record rejected trials too. These are reported observations only.
The table does not imply a solve, independent review or optimization gain.

Targeted offline regression covered Clinic, science workflow, science gate
and scope tests (64 passed). Fixtures include a frozen runtime edit, a
second workflow, an unrelated setting and drift inside the reviewed file.
No native paper run or cross-machine result is claimed.

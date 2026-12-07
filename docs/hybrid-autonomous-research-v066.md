# v0.6.6-dev — consolidated hybrid autonomous research (MA-01–10)

> **UA-20261208 precedence:** [latest confirmed user contract](autonomy-contract-ua-v066.md) governs new Skill-managed simulations: strict multi-agent and multiple independent AI reviews are required. Historical baseline/advisory lanes below remain only for already authorized historical work. Human participation is an interaction choice, not a profile downgrade. Project/batch once-only authorization and automatic in-scope review are required targets, not proven production capability. Actual authority, existing vetoes and original accounting remain binding.

## Frozen decisions and limits

Implement DP-01–05 and Q31–Q40 approved by the user: risk-layered hybrid
collaboration, scoped once-only actual authorization, necessary independent
science/resource review, compliant recovery, unattended exploration of missing
paper information. Q01–Q30 not individually confirmed: preserve current roles,
ACL, veto, actual authorization and mandatory independent review. A00 and nine
specialists; A04 unique writer. Do not force all agents for each ordinary call.
No new approval service, fixed appointments, resource ID, budget or mandatory
SRE agent. SRE is advisory. Keep the original six QoIs and strict individual
relative errors below 0.15, original 14400-second actual native solve clock
where specified; preparation/queue/save excluded per original contract.
A failed/aborted actual solve is not free. Never fabricate a stop or reset time.

The PC10 decision is D (operation-level) + B (present resource evidence) +
C (existing native components) + A (retain original historical verification).
The earlier report reproduced AT04 and AT06; AT07/AT08 partial offline,
AT03 existing same-root test, AT01/02/05/09 complete cases NOT_RUN. This
revision supplies focused code and regression tests, not site acceptance.

## WP1: current operation/resource admission

The actual pc10_native_entry.open_domain retains canonical original Coordinator
identity, roots and policy; it does not decide the history of a not-yet-selected
operation. run_one calls its operation-scoped history callback in the existing
Coordinator.reserve transaction. Active claims and duplicate operation identity
retain priority. The existing owned Windows Worker, stop path, exact phase
classification, original policy/count and native clock are reused unchanged.
`check` reports DOMAIN_CHECKED with operation_admission NOT_EVALUATED; use
`check --operation-id <original policy operation>` for a read-only diagnostic,
never a reservation or proof that a solve can execute. Existing trust and
original signed sidecars remain valid; no history record is rewritten.

Optional current_admission object in the existing protected administrator
resource_receipt allows a bounded local resource projection, not an alternate
historical disposition. Use only the existing explicitly authorized
BASELINE_SINGLE_WRITER / UNATTENDED / ADVISORY profile, never a strict
fallback or veto override. Scope includes exact original resource_id, host,
roots, epoch_id and original policy operation_ids; no new domain. The
administrator maintains actual exclusion of every overlapping producer and
must supply original evidence of complete local/remote resource coverage and
actual license scope. The new local verifier checks retained protected hashes
and actual Windows inventory before reservation and rechecks excluded producers
before native launch/release. This is not an OS sandbox, remote resource
authority, automatic license checkout, or assertion that a protected arbitrary
file alone proves a resource fact. An authorized administrator must genuinely
establish and maintain coverage. No same-root lock, empty queue, missing
SERVER, lmstat error, port absence or local reboot alone can establish it.

Object fields:
- schema current-resource-admission/1, epoch_id, resource_id, host, roots,
  operation_ids (subset of original policy fixtures/production).
- license_type CPU_LOCKED / NAMED_SINGLE_USER / FLOATING_NETWORK / OTHER;
  license_evidence and coverage_evidence: nonempty protected original
  evidence refs {path,sha256}. A local license does not require a network
  SERVER query; network allocation still needs actual administrator evidence.
- excluded_entries: exact entry_id, kind WINDOWS_SERVICE / WINDOWS_TASK /
  ADMIN_CONTROLLED_MANUAL, name, command_fragments, evidence refs. Actual
  service must be Disabled/Stopped, scheduled task Disabled; process matches
  must be absent. Manual exclusion requires real continuing administrator
  control, not a claim inferred from absence. Do not disable/terminate other
  users' jobs. The same original resource and all producers must stay controlled.
- records: each original uncoordinated failed shared manifest {path,sha256}
  plus protected origin {path,sha256}; origin has job_id, operation_id,
  model_name, study_name, submitted_at, case_id, host_id, resource_id,
  execution_site LOCAL_ONLY, source_artifacts. Bind to actual original bytes,
  other physical case and actual boot boundary following all original times.
  No evidence -> hold. This initial local candidate deliberately does not
  cover an ambiguous remote execution or current physical case. Legacy isolated
  records use existing signed legacy migration. Do not force-fit P033/P005
  into this schema if original scope cannot be established. R14 unknown stays
  blocked if potentially overlapping. If a non-boot drain/remote allocation is
  required, obtain actual resource-side evidence and review the narrower
  extension; never infer historical release.

Run audit stores current resource observation separately from unchanged
historical outcome and original unknown exit time. No synthetic signed
receipt or cleared legacy record. Original ledger/clock/source fingerprints,
all mandatory reviews and strict paths remain in force.

## WP2: existing Controller conditional candidates

The actual workflow_start accepts explicitly selected scientific planning
metadata in spec (not a permission grant):
`exploration_policy = {"mode":"UNATTENDED_CONDITIONAL","authorization_ref":"<original task approval locator>","max_candidates":<existing task-approved candidate limit>}`.
No additional user approval per parameter; read existing scoped task contract.
Missing_information kind: paper_parameter, paper_geometry, paper_material,
paper_boundary or paper_model_choice, with quantity_id, description, unit and
affects; requires_user=true remains an explicit mandatory decision.
Untyped/non-scientific gaps keep existing policy. The Controller now returns
EVIDENCE_INTAKE rather than WAITING_FOR_USER for scientific gaps in this mode.
It does not mark an incomplete model solve-ready.

A01/A02/A03/A09 supply multiple plausible assignments (quantity_id, value, unit,
origin, range, basis, constraints, evidence_refs, falsifier, calibration_refs,
validation_refs). Finite numeric range includes value; categorical model
choice has explicit alternatives. Source classes: digitized_estimate,
derived, library, documented_default, assumption, inferred, fitted. Known
paper facts cannot be overwritten, and no assumption becomes reported or
user_approved. Preserve unsupported/unidentifiable alternatives. A00 calls
actual workflow_propose_exploration and workflow_select_exploration, selects
candidate using physical constraints, evidence and experiment design; the
candidate does not authorize native submission. Only covered scientific
dependencies return CONDITIONAL_READY; actual native gate, review, physical
well-posedness and A04 writer are still required. Keep original case, run
identity, candidate budget and clock; select a candidate on the existing
case, never restart it to reset counters. The controller records candidates,
provenance, original unresolved facts and spec revision; native readback
and review must verify the real resulting model. If no candidate is
well-posed, leave only dependent work unready, continue other authorized
tasks. Do not call decision_resolve pretending to be the user. A03 proposes
viable alternatives and rejects invalid branches; A07 rejects false claims
without blocking unrelated authorized exploration.

## WP3: calibration and independent validation

Use existing CalibrationLedger, now retained in original case state.
workflow_calibration_fit binds parameter, fitting run, data_ids and current
model/spec revision. workflow_calibration_holdout binds separate recorded
run, independent claim, partition.data_ids, frozen model revision, score
and evidence references. A07 checks actual artifact identities, frozen
parameters, data partitions and reviewer independence; caller declarations
are NOT authenticated proof. Refitting invalidates old holdouts. Same data
under renamed claim is not independent. The integrated current_validation
requires disjoint data IDs, exact current revision, holdout run, retained
score/evidence. The generic scientific evaluator consumes fitted provenance
and ledger rather than treating a fit as PASS. Missing/overlapping/stale
holdout => CALIBRATED_NOT_INDEPENDENTLY_VALIDATED. Failure remains failure.
The Controller reports numeric comparison separately; conditional candidate
cannot certify exact reproduction merely from numeric success. The existing
independent final acceptance path remains mandatory. A separate held-out
predictive claim may be evaluated, not a claim that original unknown inputs
were uniquely identified. This revision does not authenticate caller-provided
holdout scores or declare validated commercial runs.

## WP4/WP5: continuity and professional responsibilities

Reuse original Journal/READY view, recovery memory, Coordinator and Case
Clock; no second state machine. Continue eligible independent work when
one scientific branch fails. Reconcile exact original operation before
retry. Unknown submission cannot be resubmitted, unknown elapsed interval
cannot become zero. On exhausted original budget, stop owned work, retain
best evidence and limitations and advance next preauthorized case using
existing task queue. Candidate branches share original physical-case
clock; no new time budget. These are host/skill workflow obligations, not
a newly implemented native scheduler. Existing host and actual dispatch
must verify complete end-to-end continuation on site.

SRE 0.1.0 source pin 521b6c6c98e878a8262425ad487a1a4ee717a6fe at
https://github.com/tsuntungngaing-jtn/sre-reliability-engineering .
R06/R13/R15/R17 are advisory candidate rules, zero independently verified
cards, 12 arithmetic tests. A06/A05/A00 use original evidence, record
hypotheses, falsifiers, actual outcomes and negatives. Separate license
type/eligibility, transport and native solver state; do not infer no license
from lmstat or stopped job from disconnection. Compare known good native
path; do not repeat unchanged probes. No new SRE approval gate. Q23
specific retry count is unconfirmed; use existing budgets and observed
lack of progress.

## Acceptance boundary

Focused regression files test_current_resource_admission.py and
test_hybrid_autonomous_research.py cover original guard transaction, exact
failed-manifest bytes, current control, remote unknown, mandatory gaps,
candidate persistence, strict numeric threshold, overlapping/stale holdout
and no case reset. Actual PC10 all-producer interlock, actual license,
normal native save/reopen, real owned stop, exact native phase measurement,
P044 std1 and full cross-case end-to-end autonomy remain NOT_RUN here.
Do not report production readiness from unit tests. Production MCP must
be checked separately from the installed Skill and candidate package.


## E01–E08 integration
See [direct bounded parameter execution](autonomous-research-execution-v066.md). The previous statement that candidate execution is only a host/skill obligation is now superseded **for the explicit local advisory parameter-research route only**. The original runner, clock, Controller and calibration restrictions are consumed in code; commercial execution and cross-case field acceptance remain NOT_RUN. General geometry/Fluent/strict dispatch is not claimed by this direct COMSOL lane.

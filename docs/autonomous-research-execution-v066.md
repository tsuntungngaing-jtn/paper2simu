# v0.6.6-dev — E01–E08 direct bounded research execution

> **UA-20261208 precedence:** [latest confirmed user contract](autonomy-contract-ua-v066.md) governs new Skill-managed simulations: strict multi-agent and multiple independent AI reviews are required. Historical baseline/advisory lanes below remain only for already authorized historical work. Human participation is an interaction choice, not a profile downgrade. Project/batch once-only authorization and automatic in-scope review are required targets, not proven production capability. Actual authority, existing vetoes and original accounting remain binding.

## Scope and invariants
User-approved DP-01–05/Q31–40; Q01–30 remain unchanged. Use existing A00 and
nine specialists, actual A04 writer, original resource identity/Coordinator,
physical-case clock and scientific contract. No new review service, artificial
operation ID, fixed appointment or submission quota. Strict/mandatory review
lanes are unchanged; this concrete launcher is only the existing explicitly
approved local advisory baseline. Source and interpreter fingerprints change
with code; run identity in the actual isolated installed interpreter. The
production MCP registration is not inferred from a checkout or package version.

## E01/E02
Independent tolerance regression cases use distinct IDs. workflow_resume
reopens an identical initial case specification, never reinitializes the
budget; conflicting initial spec is rejected. Existing case JSON snapshots
use fsynced atomic replacement under the original single-writer assumption.
Historical manifests with absent operation_id retain that absence: the
protected origin association uses operation_id:null ONLY if the original field
is absent. Bind exact original job_id, model_name, study_name, submitted_at,
physical case, local host/resource scope, original artifact bytes, actual boot
and all-entry control as before. Do not fabricate IDs or infer local scope from
failure. The original historical FAILED is unchanged; R14 still HOLD if its
possibly overlapping remote execution is unknown. P033/P005 still require real
local origin and present resource control. Existing signed historical paths stay.

## E03/E04/E06: actual integrated bounded parameter route
The existing pc10-native-policy/1 optionally contains research. The actual
elevated administrator enrolls the approved original scope once. This is
not a separate per-trial review or permission based on an AI hypothesis.
Use these fields:
- controller_root: existing canonical ACL-protected private directory
  containing the original ClosedLoopController workflow-cases state, outside
  all writable native output roots; exactly one authorized case writer.
- case_spec: original spec with UNATTENDED_CONDITIONAL exploration_policy,
  actual authorization_ref, original max_candidates, typed scientific gaps
  and the six frozen acceptance_spec criteria (strict relative tolerance
  0.15; any near-zero absolute tolerance must be the original frozen value).
- seed_assignments: list of complete candidate assignment lists in the existing
  workflow_propose_exploration format, with value, origin, source refs,
  physical bounds/constraints, falsifier and calibration/validation refs.
- parameter_bindings: quantity_id -> {name,unit,range:[low,high]}. Existing
  model global scalar parameters only; units and finite physical ranges
  must match every assignment. Not arbitrary geometry/code or a permission
  to overwrite known facts. Model construction and additional evidence
  retrieval remain with the existing A01/A02/A03/A04/A09 host paths.
- qois: exact six acceptance IDs -> {expression,unit,dataset_tag,solution_tag,
  inner,outer}. Match original definitions, reviewed native indices and units.
- expand_endpoints: true uses the existing plan_endpoint_runs for bounded
  OAT alternatives; false compares only seed assignments. Candidate count
  never exceeds original max_candidates. Equal numerical designs are not
  repeatedly submitted. Rank remaining approved designs by proximity to
  best actually observed normalized error, not invented sensitivity or
  probabilistic optimizer. This is finite local parameter exploration,
  not a general inverse solver or surrogate training service.

planned_trials(p) derives immutable operation/run IDs from the original
resource/clock/candidate identity and fresh candidate-specific output paths.
The current resource receipt's existing operation_ids must cover these
actual derived IDs as applicable; no per-trial human decision. The existing
production phase review must cover the same research scope via
research_sha256=content_digest(policy.research), original template MPH,
vendor build, attached solver tag, actual normal/stop fixture evidence,
source and interpreter pins. This does not invent phase equivalence. Do not
reuse stale review from another source or parameterized scope.

Actual run command uses run_one for each selected candidate. RepairController
propose_conditional feeds the original Controller, not decision_resolve or
a simulated user. Candidate and native identities, spec/model revisions,
preparation digest, original clock and resource are bound before launch.
Native worker uses the existing Job-owned standalone client and same
two-way release/watchdog. Set only approved existing parameters on the
loaded copy, read back actual values before release, preserve source MPH.
Save/reopen the candidate MPH, read back parameters, exact nonempty
solution/dataset and finite real scalar QoIs, retain partial readback
errors without promoting them to PASS. The original Controller consumes
verified retained local-host summary, Coordinator claim, clock phases and
artifact hashes; caller-supplied execution statuses cannot stand in for
this route. Six numerical errors and J are compared by the original
acceptance evaluator; retain competing fits and best observed score,
not a claim that inferred original inputs are uniquely identified. Fitted
parameters still require the existing calibration and independent holdout
gate; conditional trials do not certify strict reproduction.

All trial operations share the same original 14400-second PersistentNativeClock
and Coordinator. Prior solved intervals (including failed/interrupted actual
solve with observed boundaries) are retained. Unknown end/terminal is never
settled as zero, and the native guard blocks further conflicting work.
The existing native runner never treats a forced process exit as a measured
numerical end without actual reviewed phase evidence; true commercial
hard-stop/settlement remains field acceptance. Independent fixtures remain
separate; exact already completed fixture receipts can be reused.

## E05/E07: lost response, archive, next case
The protected local orchestration lock prevents concurrent writers in the
direct research lane; a crash releases only that lock, not a native claim.
If the result reply is lost after native summary and terminal/clock/resource
settlement, reopen the original protected summary, verify exact claim,
operation/run, request digest, phase receipts, original policy and artifact
hashes and consume once. No new submission and no double count. If a crash
occurs before the original native summary or exact phase evidence exists,
HOLD for original recovery; do not fabricate an ACK, exit or elapsed time.
Archive each trial in the original case state before selecting another.
When settled clock reaches zero, or finite approved candidates are exhausted,
write the original case final record with full archive, best observed,
competing fits, unrun candidates, limitations and actual clock. Only then
handoff=True. A still-pending native interval is not an exhausted settled
clock and does not authorize conflicting work.

Optional actual CLI:
`python -I -m server.pc10_native_entry run-queue --queue <protected JSON>`
The existing administrator-controlled ordered queue is
{"schema":"pc10-research-queue/1","policies":[{"path":"<absolute approved policy>","sha256":"<actual SHA-256>"}]}.
Only existing approved policies; same original Coordinator, complete roots,
resource, host/executor, source/interpreter and original submission window,
historical count and limit; each distinct physical case retains its own
original clock, audit domain and unique operation/output IDs. Reopening
replays finished original archives, advances automatically after handoff,
and stops this resource on pending/unknown/conflicting work. It does not
start a second resource or silently drop an unresolved case. Other already
authorized independent read-only tasks retain existing Journal/READY
scheduling. Queue validation is not a new dispatcher or a replacement
scientific ledger. Each policy's existing native fixture/phase review must
actually apply; do not repeat a completed identical fixture.

## E08 and evidence
`python -I -m server.pc10_native_entry identity --skill <actual SKILL.md> [--policy <existing policy>]`
reads actual Python path and hash, loaded Controller/research/endpoint module
paths and hashes, actual distribution metadata and source fingerprint; optional
Skill file hash and protected policy identity. This reports production MCP
registration NOT_OBSERVED. Compare actual registered production MCP runtime
identity independently; do not deploy or claim ready based on isolated import.
`check --policy ... --operation-id ...` is a diagnostic, not admission.

CI controls: legacy identity absent/forged/remote unknown, separate tolerance
fixtures, exact resume/conflicting contract, original controlled native
worker plus real SQLite coordinator/clock + lost completed reply + two trials,
strict error boundary, exhausted settled clock archive, protected queue order
and HOLD. Controlled worker readbacks are test doubles, not actual COMSOL,
license/remote interlock, Windows ACL proof, or scientific results. Actual
native parameter readback, vendor phase semantics, forced stop accounting,
live ACK loss and next-case production transition remain PC10 site tests.
No production installation, P044 submission or resource clearance is performed
by this central code revision. No new version/PR; retain 0.6.6.dev0.


## R10 actual progress
Use the read-only native progress projection described in [R06–R10](pc10-registration-lifecycle-v066.md) to separate observed native solve starts, terminals, comparable six-QoI readbacks, strict numeric matches and independent scientific acceptance. Counts are for original planned production operations, not test fixtures, and unknowns are explicit. No new dispatch or scientific gate.

# COMSOL native-first backup and recovery plan — v0.6.6-dev

Status: operational contingency plan, supplementary to RAR01–RAR06.
Reviewed baseline c1860af15069c30ba6b04737bb3a2e28a10327ae, PR53.
No new runtime, automatic failover, external installation, production
deployment or new approval service is introduced by this plan.

## 1. Common contract and fault-specific route selection

COMSOL native remains preferred; keep the existing native_first.py and
execution_continuity.py route selectors, actual provider admission and the
original task journal. B–E are fault-specific alternatives, NOT a serial
retry ladder. C/D concern ownership and history, not solver transports.
They may support A/B while the affected solve remains held. E is a future
optional scheduler adapter, not a solver or installed dependency.
Keep A00 and A01–A09, exact original solver/model/physical case, immutable
input and QoI definitions, original quota, cumulative 14400 s actual-native
solve time for P044, and every applicable QoI relative error strictly below
15% (original near-zero rule). No silent strict downgrade, human-hold/veto
override, unknown-job duplicate, clock reset, changed resource identity,
or unapproved cross-host action. Final scientific independent acceptance
remains mandatory where required by original contract.

| Plan | Purpose | Trigger | Existing implementation / readiness |
|---|---|---|---|
| A | COMSOL native first | Normal work; original job recovery and native evidence | Existing RAR, isolated Batch, Java/MPh worker and saved-solution readback; live acceptance still required |
| B | Existing COMSOL MCP fallback | Demonstrated route-specific native API or access failure; actual alternative capability verified | Existing registered MCP and native-first planner; production 0.6.2 reported no running-job hard stop, so not eligible for P044 solve absent new matching evidence |
| C | Terraform Import-inspired adoption | Original resource exists but old architecture lacks a new infrastructure binding | Existing pc10_adoption, pc10_enrollment and historical reconciliation; actual decision and history required |
| D | Crossplane Observe-inspired reconciliation | Running/unknown prior job, license/remote uncertainty or incomplete source history | Existing comsol_native_observe, isolated_batch.status, journal/metadata; read-only, no new state authority |
| E | HTCondor optional scheduler study | Reproduced scheduler-specific limitation after A/B and resource recovery, not merely missing approval | NOT_IMPLEMENTED / NOT_ENROLLED; isolated compatibility study only after separate approval |

## 2. A — native execution and recovery first

Prefer matching saved MPH readback for approved read-only reuse; fresh replay/
batch solve uses verified COMSOL Batch, then direct Java/MPh when its actual
operation and timing semantics match. Interactive build/inspect uses verified
Java/MPh. Discover actual installed release and documented capabilities rather
than pinning 6.4. Query known authorized FlexNet target using existing RAR
observer, retain actual native license information privately. Non-network
license types require their own actual evidence. No checkout probe by default.

For lost MCP/host response, inspect exact original job/operation, native
.log/.status/.recovery (when present for installed release and batch mode),
MPH, existing request/state, PID creation identity, actual host/endpoint and
owned process tree. Use existing isolated_batch.status and comsol_native_observe.
Vendor logs, live process and recovery files are separate observations;
file presence, "completed" text, exit code or license idleness alone cannot
certify terminal/released, native-time intervals or scientific acceptance.
Use only applicable documented native recovery or attach on the original
authorized session; preserve original artifacts, verify actual solution/
dataset identity. Unknown state goes to D, not a new launch.

For an authorized new attempt after confirmed original release, use existing
admitted owned-worker route; Batch outer wall time is not equivalent to P044
actual numerical-solve phase time. Verify native phase accounting and stop
before using that route for P044. Do not call comsolbatch directly outside
the original admission/supervisor. A05 confirms remaining original budget and
actual hard-stop; A07 reviews scientific results. Reuse matching E01/E02
receipts; no duplicate tests without changed evidence.

## 3. B — bounded existing MCP fallback

Only when failure is specific to the selected native route and the existing
configured COMSOL MCP exposes a verified equivalent operation. Use same-turn
tool discovery, comsol_queue_status, original comsol_job_status, and
comsol_status when JVM is idle; distinguish transport, backend and original
job identity. If applicable use documented comsol_connect to an identified
authorized existing backend; not a restart of an ambiguous job.

Use plan_continuity/plan_route with actual original profile, previous_route,
switch_review, current route capability, scope and remaining budget. Verify
prior idle/not submitted/terminal released before any substitute attempt.
CANDIDATE is not permission. If original state is running/unknown, continue
observation (D) instead. For readback/build use only allowed scope; missing
hard-stop evidence cannot be papered over for solve/replay. An MCP-only fault
does not block a verified independent native route. A shared missing license,
resource grant, expired window, review/veto or unknown history is not fixed by
switching transports.

Return to A after actual native route repair and matching verification;
no automatic provider switching mid-operation. Existing strict routes and
approved baseline remain distinct.

## 4. C — import/adopt without inventing history

Terraform Import is an architectural reference, not an installed COMSOL
provider. Use existing pc10_adoption materialize-resource and plan only with
the actual protected administrator decision and retained original clock
contract. If a real existing receipt is valid, reuse it. Determine RESTORE
(exact existing pinned ledger) versus FIRST (actual administrator-approved
new infrastructure after complete settled original inventory) versus UNKNOWN
(no materialization). New IDs/paths only for genuinely new infrastructure;
do not recreate missing historical identity, intervals or lost state.
Check original request hash, exact resource roots, host, immutable scientific
case and quota. Preserve the original draft. Resolve the twelve resource/
history dependencies with the existing receipt, then request the exact
scoped real management window from its issuer; no auto-renewal. Use existing
prepare/register, never a parallel Terraform state or database.
A05 collects actual resource/license/all-entry/remote R14 disposition;
A00 and A08 reconcile; actual administrator owns the decision. Do not treat
local admin status or license availability as exclusive permission.

## 5. D — observe-only reconciliation

Inspired by Crossplane Observe-only management. This is the default safe
response to UNKNOWN_RUNNING, lost acknowledgment, ambiguous remote job,
conflicting inventory, unresolved history or absent authority.
Use read-only observations from actual native records, authorized license
server, verified original host/provider and existing historical journal.
Separate observed identity, provenance and timestamp from disposition;
retain exact source hashes and contradiction list. No launch, attach with
side effects, stop, replace, delete, ACL change, checkout or claim transfer
in Observe-only. Record WAITING_EXTERNAL for the missing actual dependency
in the existing journal, continue independent authorized nodes, re-evaluate
on changed evidence only. No broad scan or retry storm. Advance to C only
when actual original inventory and decision support it, to A/B only when
admissible. This is not an installation of Crossplane or a new controller.

## 6. E — HTCondor contingency engineering (not enabled)

Consider only if a specific reproduced limitation of existing scheduling/
fencing/liveness remains after resolving shared resource authorization.
Do not install on PC10 or move production jobs in this revision.
If separately approved, build an isolated non-commercial test pool first
and verify the actual Windows release/support, identity and ACL, coordinator/
execute-host coverage, remote ownership and service configuration. Map
original operation/run/case IDs to one scheduler job identity (cluster/proc
and schedd/pool scope), retain condor_q, condor_history and job event log
observations. Scheduler claim is not the license entitlement; concurrency
limits cover only the managed pool. No external/manual producer assumed
excluded. A job duration cap is not a cumulative actual native-phase clock.

Before any licensed test require actual separate authorization, a verified
same original resource control/fencing boundary and one writer. Reuse the
existing native worker/phase-stop guard under the scheduler, validate
process-tree stop and license release on Windows, durable result transfer/
hashes, lost-response recovery, no duplicate under network failure or restart,
remaining budget across hosts and actual native numerical phases. Do not
allow automatic restart/requeue of unresolved production operations. Verify
one authoritative owner and canonical clock/journal; no dual submission
queue or second scientific ledger. Compare to existing A/B with matched
conditions. No field migration until all applicable tests pass and explicit
cutover approved. If trial fails, abandon candidate without modifying original
production state. Return to A only after confirmed no active/ambiguous
candidate process/claim and original identity/clock revalidated.

## 7. Trigger, stop and handoff

| Observed failure | Next action | Prohibited shortcut |
|---|---|---|
| Native call fails before submission and route-specific defect proven | A minimal causal repair; B only if verified and scope compatible | Guess tool aliases or duplicate submission |
| Lost response / original job possibly active | D read-only reconciliation on original identity | Switch transport or machine and re-submit |
| Old state missing or schema mismatch | C actual adoption, D while unknown | Rebuild historical DB or set history=[] by assumption |
| License/remote ownership unknown | D actual observations and real resource manager decision | Infer exclusive seat from empty queue |
| Window expired, veto, hold, clock unknown/exhausted | Preserve affected hold; actual decision or evidence | Renew automatically or downgrade |
| Repeated actual cross-host scheduler-specific defect after common gates met | E isolated compatibility proposal | Install alternate production scheduler automatically |
| Numerical divergence or QoI mismatch | Existing A03/A06/A09 scientific repair | Change solver or acceptance contract to obtain PASS |

A00 records selected plan, concrete trigger, observed primary failure,
evidence SHA-256, original job/clock/lease state, actual eligibility,
next action, responsible role and return-to-primary condition in existing
incident journal. No new recurring approval for routine already-authorized
work. A02 checks actual installed vendor documentation; A04 executes only
admitted route; A05 controls resource/stop; A06 proposes minimal repair;
A07 verifies, A08 records, A01/A03/A09 retain scientific responsibilities.

For PC10 now: A collect actual FlexNet/native evidence; D reconcile the
original R14/job/history gaps; C obtain actual adoption decision and exact
window and register; A existing run-fixtures then original production with
phase evidence. B only for a demonstrated route fault and eligible scope.
E remains dormant. If actual resource/contract/clock evidence is unavailable,
report the single concrete external decision packet; progress independent
authorized work, never invent the 13 fields. Do not repeat unchanged probes.

## 8. Acceptance and rollback

Use existing offline native-first/continuity and RAR regressions. Field
acceptance: L0 installed, L1 connected, L2 actual licensed solve/save/reopen
and separate owned forced stop, L3 converged, L4 original scientific
criteria, L5 actual autonomous recovery/continuation. Separate each route
and actual deployment identity; CI, old historical success, observation,
adoption or scheduler status cannot replace native acceptance.
After an unsuccessful backup attempt, first reconcile actual original
operation/claim/clock and stop only the owned authorized process when
needed. Preserve original logs, policy, model and results. Revert only
isolated candidate/configuration changes within approval; never restore a
stale copy over a live authoritative clock or Coordinator. Recheck current
resource and original budget before any return to primary. No new version,
main merge, service cutover, third-party installation or solver launch
in this documentation revision.

## Sources and adaptation boundary

- COMSOL installed-version docs, 6.4 example:
  https://doc.comsol.com/6.4/doc/com.comsol.help.comsol/comsol_ref_running.38.31.html
- COMSOL FlexNet usage:
  https://www.comsol.com/support/learning-center/article/how-to-view-comsol-license-usage-135292
- Terraform existing resource import:
  https://developer.hashicorp.com/terraform/cli/import/usage
- Crossplane v2.5 observe-only import (provider-dependent support):
  https://docs.crossplane.io/v2.5/guides/import-existing-resources/
- HTCondor history and job attributes:
  https://htcondor.readthedocs.io/en/26.x/man-pages/condor_history.html
  https://htcondor.readthedocs.io/en/24.0/classad-attributes/job-classad-attributes.html
  https://htcondor.readthedocs.io/en/lts/admin-manual/logging.html
- Existing Paper2Simu: native-first-v066.md, scheduled-connection-recovery.md,
  comsol-resource-adoption-rar-v066.md, execution-contract-ec-v066.md,
  fluent-native-provider-candidate.md, fluent-licensing-preflight.md.

Methods are adapted to Paper2Simu, not claims of direct interoperability or
new installed components. Fluent existing Journal/PyFluent/MCP mechanisms
and route priorities remain unchanged.

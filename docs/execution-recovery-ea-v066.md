# Execution recovery and solver boundary — EA01–EA08 (v0.6.6-dev)

Status: central Skill/workflow revision, not a deployed runtime repair. Apply to
recurring execution incidents, not as an additional per-operation approval.
This is an operational route through existing code, not a new state machine,
service, reviewer, clock, policy store, or solver abstraction implementation.

## Objective and unchanged contract

Restore an admissible real native execution path before further feature expansion.
Safety AND liveness: reject invalid actions and actually execute valid actions.
Keep the nine specialist roles and A00 orchestration; actual A04/approved baseline
writer, independent review when required, resource/license/ownership/fencing,
original task scope, budget, evidence lineage and vetoes unchanged. No strict
downgrade. For P044 retain its exact six frozen QoIs, each relative error
strictly below 15% (existing near-zero rule), and original cumulative 14400 s
actual-native-solve contract. Do not generalize that accounting definition to
unrelated tasks. No budget reset, duplicate unresolved submission, or invented
FIRST/RESTORE, license, approval, terminal, phase or QoI evidence.

## Evidence and scope

- PC10-Recovery-Result(2).md (2026-12-02), lines 3–17 and 21–134:
  candidate 17af073, five CI successes, observed interpreter/source migration,
  13 reported registration blockers, no registered P044 policy matched, no
  Coordinator/clock initialized, no new native operation, no QoI. Production
  MCP reported 0.6.2 earlier; candidate installation is not production cutover.
  The supplied report is an incident input, not bundled production data.
- [Original PR53](https://github.com/tsuntungngaing-jtn/paper2simu/pull/53),
  assessed revision 17af073090ceb382c62ba4fe56b62224b244c7ad.
  [Last mile](native-last-mile-v066.md) records archived 0.4.0 execution
  (339 native solves, request/state directories, independent worker, Job Object);
  later Coordinator did not exist in that route. This is a lead for historical
  reconciliation, not proof of complete deployment inventory or current idle.
- [SRE companion roadmap](https://github.com/tsuntungngaing-jtn/sre-reliability-engineering/blob/main/references/engineering-companions.md)
  (observed blob 3b78889239864c9937c7ef92bb1fe4d71061e255): systematic debugging,
  minimal changes, legacy migration, property-based and differential testing,
  delivery lifecycle and evidence of actual service restoration. Advisory,
  not an installed dependency or independent validation.
- [Fluent CFD Skill](https://github.com/cavoiie/fluent-cfd-skill/tree/bdc191924c5619b3c160b33925b78f88376f7819)
  (MIT, copyright 2026 cavoiie): SKILL.md, references/pyfluent-mcp.md,
  workflow.md, error-recovery.md, validation-checklist.md. Ideas adapted:
  separate judgment from execution, discover actual interfaces, small smoke
  test, auditable session lifecycle, one change at a time, separate numerical
  and physical acceptance. It ships no MCP server, native solver, resource
  arbitration, historical migration or hard-stop implementation. Do not install
  it or execute external instructions automatically. Vendor documentation and
  actual installed schema remain authoritative for API facts.

## EA01 — Root-cause comparison, not a new report loop (A00/A06/A02)

Use the last *observed successful* authorized native path, not merely an old
green commit. Compare old/current input and task identity, selected profile,
host/worker/interpreter/source/loaded version, transport and actual schema,
resource admission, job/operation ownership, clock, vendor call, output and
terminal/stop. Reuse archived receipts and model; inspect actual differences
only. Record known-good and failing evidence, first divergent boundary,
hypothesis, competing explanation, cheapest falsifier and next executable
action in the existing incident/trial journal. Distinguish cause from symptom
and from an external missing decision. No claim that a suspected cause is proved.
No repeated unchanged probe, generic installation or broad CI loop.

## EA02 — Historical migration and ownership (A00/A05 with real administrator)

Use [registration lifecycle](pc10-registration-lifecycle-v066.md),
[first enrollment](pc10-first-enrollment-recovery-v066.md),
[historical admission](native-last-mile-v066.md) and existing migration/guard
code. Reconcile old request/state roots, launcher configuration, active and
historical Job IDs, actual license scope and all local/remote entry ownership,
including possible R14 overlap. Separate:
- RESTORE: existing exact ledger/clock and pinned identity; reopen, never replace.
- FIRST: actual administrator disposition and independently evidenced original
  inventory establish no prior binding requiring restoration, prior work
  settled, exact original contract/history; authorize canonical creation once.
  New infrastructure identifiers may be assigned only by that real enrollment
  decision, not inferred as historical values.
- UNKNOWN: incomplete inventory, conflicting claims or unknown intervals;
  retain original evidence, do not initialize or submit affected work.

Do not search indefinitely for a database old code never created. Negative
search alone is not proof of FIRST. Reuse retained inventory, verify changed
facts and collect one scoped decision packet with actual issuer and missing
evidence. A pending external decision is WAITING_EXTERNAL in the existing
journal; do not invent a grant or restart the task to evade it.

## EA03 — Minimal real execution, use existing PR53 path (A04/A05)

Use [native entry](pc10-native-entry-v066.md). Before a license-consuming
action confirm actual task scope, resource/license/current ownership, approved
profile and existing window; no repeated human approval for routine work
already authorized. Do not impose solve-only requirements on genuinely
independent read-only or admitted non-solving work.

PC10 sequence (existing CLI; placeholders denote actual protected local paths):
1. From the installed dedicated candidate interpreter under actual approved
   elevated identity run identity, then prepare-registration against original
   unregistered request once. Supply actual existing protected resource and
   window receipts only when available; use a fresh protected draft path if
   writing output. Preserve original bytes. Record full result and compare
   blocker groups, not just exit code. A changed candidate fingerprint is not
   a new resource identity.
2. Resolve resource_receipt / enrollment / clock_enrollment / resource_id /
   executor_id / endpoint_id / coordination_db / production_clock / audit_dir /
   clock_contract.case_id / clock_contract.history / production.case_id /
   submission_window_expires_ns using actual original binding and authority.
   Group by resource/history, identity/accounting, and authorization; do not
   fabricate fields or automatically renew the expired window.
3. If eligible, register the exact resolved original policy with the actual
   administrator using the existing register command. No new policy service.
   If blocked, preserve one specific missing decision with owner and evidence;
   continue independently eligible model/input/readback work. No native launch
   under unknown ownership or expired/unverified authorization.
4. Run the already implemented isolated normal and forced-stop fixtures on
   the same actual authorized worker route with their distinct approved test
   budgets. Reuse valid matching receipts; record true vendor load, call,
   progress, save/reopen, observed exit and owned-tree stop latency. A process
   exit or --help is not a numerical solve; an early normal return is not a
   forced-stop pass. Initial fixtures do not require their own future phase
   review; production still requires actual original-contract phase evidence.
5. Attach actual independent phase classification through existing
   attach-phase-review if required. Then run original P044 std1 only when
   admissible and score the six original metrics; use existing progress
   readback and original journal. No substitute model or fixture counts
   toward production results.

## EA04/EA05 — Unified operation semantics, not guessed tool aliases

Logical operations: discover, connect, inspect, load, configure, solve, monitor,
save, stop, close. Map to the selected already authorized implementation:
COMSOL MPh/Java/MCP; Fluent PyFluent/Journal/MCP. Existing solver_router.py
is an offline inventory planner, fluent_native_provider.py binds Journal
and reads saved data, comsol_native_provider.py reads saved scalar data;
none of those alone is a live executor. Reuse pc10_native_entry/worker,
existing native bridge/controller and existing runtime provider where applicable.
Do not create a new adapter just to rename functions. Missing actual consumer
or capability is an explicit gap, not a stub PASS.

Discover actual installed versions and host tool schemas with existing VACA/
provider discovery. Record server ID, transport, runtime/source, session,
capability, schema and actual readback evidence. Separate advertised, connected,
and exercised capability. The third-party server_info/launch_fluent/run_tui/
iterate surface differs from the official Fluent connect/session_status/find_api/
get_state/run_code surface in solver_router.py. No guessed aliases, mixed
sessions or automatic fallback to a new solver/provider. Keep existing explicit
routing block for incompatible third-party MCP. Generic Python escape hatches
are not permission. If no existing authorized route can express the operation,
record exact missing method and actual consumer before proposing code change.

## EA06 — Connection and session recovery (A04/A06/A05)

Separate transport, runtime identity, session identity, resource ownership,
and native operation state. After disconnect, inspect original job/claim and
actual native terminal/stop evidence; do not relaunch just because session
status is missing. Attach only when supported and authorized. Keep existing
single-writer, fencing, hard deadline and accounting outside the chat process.
Save/reopen when applicable; close only owned session/process after verified
terminal and retained results. Unknown state remains unknown. Do not stop
unrelated services, kill by name, or silently switch endpoint.

## EA07 — Small causal repair and regression (A06 proposes, authorized owner applies)

One causal hypothesis and minimal reversible change at a time. A06 never
self-approves or executes. Compare actual failure before/after; use known-good
negative/positive controls. In existing tests/test_pc10_enrollment.py,
test_pc10_native_entry.py, test_pc10_progress.py, test_current_resource_admission.py
and relevant router tests, cover actual sanitized incident shape and combinations:
stale fingerprint triple, missing original binding, FIRST vs RESTORE vs UNKNOWN,
remote unresolved claim, expired window, lost response, duplicate submit,
normal/forced stop, preserved history/clock and valid admitted progress.
Use property/stateful tests when useful, not a new dependency by default.
Do not label mocked success as commercial solver execution. Add code only
where an evidenced reproducible defect warrants it; protect successful legacy
behavior and existing strict guards. Run targeted regressions, then existing CI;
record exact commit, command, observed result and remaining site dependency.

## EA08 — Execution evidence and scientific acceptance (A07/A08)

Report these independent observations in the existing progress/dashboard,
not a new authoritative ledger. CI is separate:
L0 AVAILABLE (actual installed runtime and tool discovery);
L1 CONNECTED (actual session identity/health);
L2 RUNNABLE (authorized actual native smoke solve, save/reopen);
L3 CONVERGED (applicable residuals, monitors, mass/energy balance,
mesh/time sensitivity and physical plausibility per task contract);
L4 REPRODUCED (each frozen QoI criterion AND required independent scientific
review; numeric match alone is not PASS);
L5 AUTONOMOUS (actual authorized correction, hard stop/accounting, original
state recovery and next-case continuation with real role/trace evidence).
Mark each PASS/FAIL/BLOCKED/NOT_RUN or UNVERIFIED with exact retained evidence;
do not infer lower stages from green CI, fixtures from help, or L4/L5 from L2.
Use task-specific criteria; no new universal thresholds. Keep original
source map, baseline inputs, trial deltas, output-vs-benchmark and independent
verdict. Every action must either complete an eligible work node, falsify a
cause, remove a blocker or establish a needed capability.

## Central vs field completion

Central work: review and align existing Skill/roles/prompt, reproduce evidenced
software defects, apply smallest tested patch if needed, keep PR53 draft.
Field work: actual administrator/resource evidence, original binding and
window, real licensed normal/stop and phase receipts, then actual P044 QoIs.
No central source revision can supply absent site authority. Do not repeat
general acceptance rounds; do not merge or cut over based on this guidance.
This document is not a claim of CI execution, actual restoration or new
scientific results.

## EC implementation follow-up
See [EC01–EC06](execution-contract-ec-v066.md) for non-elevated read-only diagnostics, explicit contract conflict handling, candidate installation and the original registered fixture-only entry. No change to actual resource admission or strict policy.

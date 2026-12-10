# DT-020 — scoped native recovery follow-up (2026-12-07)

Baseline: 46cbf3bb306692448f2e2c701ceb71dac9e6e04e (PR #56).
Resume existing DT-020; no new task identifier, no runtime dependency on Trellis.
Relevant: SPEC-006, SPEC-008, SPEC-010, SPEC-011, SPEC-012; ST-003/004/006; RT-003.

## Findings and scope
The reported P044 earliest resource blocker is B01; B13 is the reported expired/invalid submission window. The eight derived fields are not independent faults. Actual field receipt, FIRST/RESTORE, exact candidate fingerprint, and raw preflight/metro remain external evidence. PR #56 does not change this route. ASME MCP configuration is separate.

This PR addresses ordinary metadata identity and registered management window renewal, including effective window in progress and queue validation. Controlled tests exercise positive admission and negative authority, scope, quota, tampering and stale receipt checks. Existing admin requirement remains for protected policy and actual execution.

## Deferred, not solved
Delegated execution must separate administrator-owned grant and receipt/phase/window evidence from executor-writable mutable ledger and runtime evidence. The existing shared audit boundary and SID assumptions in native entry, research, resource admission and clock evidence cannot safely be changed by adding an execution SID to all write ACLs. Do not grant delegate write access to authority records. Design and test a narrowly scoped split, including actual Windows ACL and original clock/evidence provenance. A real pre-approved administrator service is not automatically established. The follow-up fixes the diagnostic check command's FIRST initialization behavior: check cannot initialize or pin a ledger; progress opens existing Coordinator and clock in SQLite read-only mode. Explicit execution retains the original FIRST/RESTORE logic.

Existing policy source fingerprints are immutable: already-registered older-source policies cannot be silently reused by a changed deployment. The reported P044 unregistered draft needs actual deployment verification and registration; do not change original case/operation, clock contract, history, count or 14400 s budget. Do not treat the renewal capability as authorization for any real window. No fixture renewal, strict downgrade, license inference, new resource, broker, agent or database.

## Evidence and handoff
Implementation on a review branch; controlled offline tests only, CI result to be read from the exact PR head. No PC10 changes, field execution, new QoI results or independent scientific PASS. Remaining release gates: delegation/ACL validation, original resource and window evidence, legitimate deployment/registration, real normal and stop fixture observations, original phase review, actual worker progress/settlement and six frozen QoI checks.

## CI regression follow-up
The original PR head failed three CI workflows at the same queue test because its controlled SimpleNamespace lacked the new effective-window interface (825 passed, 1 failed, 22 skipped in verification). The test double now implements the interface, and the regression verifies mismatched effective windows deny dispatch. Added controlled diagnostics test covering missing ledger, missing pin, existing readback, prohibited write, unchanged ledger and zero Worker starts. New head CI must be verified independently; these are not commercial execution results.

### G02 — delegated request of an existing fixed action

For a site with an approved unattended host identity, the resource administrator may enroll one Windows Task Scheduler demand-start action per registered production policy. Its name in the protected Paper2Simu scheduler folder is run-<full policy SHA-256>. The fixed action uses the absolute protected interpreter with Python isolated mode, the installed server.pc10_native_entry module, run-registered, the exact absolute policy path and --policy-sha256 with the same digest. The action has no parameter substitution, user-provided working directory, shell or user-editable environment. Its working directory, interpreter, dependencies, model inputs and launch chain must be protected against replacement. Use the existing policy owner identity and preserve original ledgers and receipts. The enrolled SID gets only read/run access on this one task. It must have no task change/delete, folder create, service identity, administrative grant, ledger, evidence or input write rights. An account already able to alter these objects does not provide this separation. Independently review effective rights including inherited/group rights and parent-directory replacement. Do not provision a task when those boundaries cannot be established.

Daily request: request-run --policy-sha256 <registered digest>. The OS checks the caller's token on the existing task; the caller supplies no action arguments. The trusted service action reloads LocalPolicy, checks the pinned grant and invokes the same production run, preserving vetoes, original operation identity, budget and resource checks. The returned scheduler instance identifies a request only. Use original progress and terminal evidence for execution results. No request can enroll a task or grant its caller elevation.

Field acceptance requires two real ordinary identities, a permitted fixed-action request, an unauthorized request denied by the scheduler, failed attempts to alter the action and authority stores, and original budget readback. Administrator task enrollment and two-principal validation have not been performed on PC10. Never point a privileged task at a developer checkout, a caller-writable venv, or a user-writable module search path.


## 2026-12-11 — minimum Java/MPh field-candidate gate (WP01–WP06)

**Disposition: PRE_FIELD_DEV_OPEN / FIELD_CANDIDATE_NOT_FROZEN.** This is a scoped
development evidence record, not a site approval. No PC9/PC10 execution,
commercial license use, production result or merge to main in this work.

### Classification

| Class | Required disposition |
| --- | --- |
| PRE_FIELD_DEV | Close the staged intake, independent bootstrap producer, autonomous enrolled service adoption/rebinding, original history/target-version recovery, dynamic independent native review, Java/MPh launch/settlement and complete controlled-entry acceptance. |
| FIELD_VERIFY | On the eventual approved candidate, observe actual Windows identities, ACL/role isolation and provider receipts; verify the actual installed vendor methods, original resource and license, native clock, stop/recovery and six original QoI criteria. |
| POST_FIELD_REPAIR | Repair only defects supported by actual field evidence; repeat the affected acceptance gates without resetting identity, history, clock or budget. |
| FUTURE_EXTENSION | Additional Batch/MCP/Fluent native adapters, route optimization and other nonessential provider expansion. No additional route is a prerequisite for the first Java/MPh field run. |

### Retained evidence

- Starting head 4eefa24475b1c2fc4fa95607955650b4716f95cf: four workflows
  passed; verification failed due to an ambiguous mutation anchor.
- 5a1db9762dc2f386f1df512d3f6dbff8be2196bd: repair exact case-level UNKNOWN
  mutation anchor. All five workflows passed; verification run 48669999293:
  1055 passed, 23 skipped, 176 subtests passed, 70 mutants killed.
- 210c770319be60b547fd8072eddc45d5046a5fe3: staged intake /2 produces resource
  request, grant role config, actual signed grant and commissioning through
  existing entries. The controlled test uses an empty project publication
  directory, pre-existing legitimate node delegation, controlled OS isolation
  and AI responses. It does not seed the project grant/commissioning. It does
  not reach native execution from that same empty input. Verification
  48670736508: 1055 passed, 23 skipped, 176 subtests passed, 70 mutants killed.
- c87c578ac77a337b613427c27b08a0f63eceb340: enrolled scheduler service
  lifecycle. Verification 48671298118: 1056 passed, 23 skipped, 176 subtests
  passed, 71 mutants killed.
- a506ba44a0bbb0fb5d8f2dd5981b3afff926f9b4: original signed role isolation
  consumer with separate role evidence index; all five workflows passed.
  Verification 48672093099: 1056 passed, 23 skipped, 176 subtests passed,
  72 mutants killed.
- cc422c34749c52cfd4514bd19cd0ecf1afebd16d: exact operation scheduler locator
  and existing-claim-only entry avoids fresh role bootstrap. Real SQLite
  controlled regression checks unchanged claim and rejects altered run ID.
  Exact-head CI pending at the observation time.

These are GitHub Actions observations on the identified commits, not local
commercial or field results. A green predecessor must not be attributed to a
new head. Code Clinic v0.3.0 FULL_AUDIT/REPAIR and ARE/AR references guide this
targeted review; a comprehensive repository-wide audit is not certified.

### Blocking software gaps (not field observations)

1. Produce independently signed isolation evidence from actual enrolled
   observers; consume dynamic stage role configuration and start/rebind the
   enrolled services without hand-assembled project-specific approval,
   trusted fake evidence or repeated administrator approval. The /2 intake
   correctly stops at AWAITING_INDEPENDENT_ISOLATION until this exists.
   Original node scope/plan bounds remain mandatory.
2. Complete the actual installed scientific live service's independent
   provider receipt/signature provenance, current review, veto, operation
   admission, terminal/reconciliation and handoff decision kinds. The
   current base evaluator returns HOLD for unimplemented kinds. Static
   role isolation and project grant cannot satisfy these.
3. Close actual input-to-prepared-project production and target historical
   deployment/schema compatibility. Manifest rebind and retained receipt
   tests establish limited compatibility, not a migration of arbitrary
   historical databases or actual Windows service state.
4. One continuous controlled test must use the actual registered/service
   entry from an empty new task directory and original node delegation
   through generated grant, commissioning, live decisions, native held
   call, six QoI outputs, terminal accounting and idempotent readback. Only
   OS/vendor/AI external boundaries may be controlled; never preset the
   project approvals. Existing split fixtures are not that acceptance.
   Exercise independent veto, unknown response, interrupted native claim,
   process identity drift and multiple cases. Shared resource fencing
   remains mandatory. Verify unchanged original IDs/history and 14400 s
   per-case cumulative native budget, with no duplicate native launch.

### Field verification plan (not authorized for execution now)

After all PRE_FIELD_DEV blockers close and all five exact-head workflows
pass, record immutable candidate SHA, deployment fingerprints, original
node delegation scope, and the complete controlled test evidence. Keep PR
68 draft until review. The field operator must use the already authorized
local resource host; no remote submission or fresh replacement resource.

| Step | Evidence and stop condition |
| --- | --- |
| 1. Read-only inventory | Record actual package/interpreter/vendor build and retained task/manifest/Coordinator/clock identity and historical receipts. Verify exact originals and remaining budget; incompatible/unknown means stop without reinitialization. |
| 2. Existing authorization | Check original node delegation, resource and actual license status, service definitions and stable account identity. Start only authorized existing service actions; confirm actual live identity independently. |
| 3. Isolation and science | Independently observe effective rights and all required isolation probes; publish actual signed proof and read back original provider decisions. Verify writer cannot produce independent approval. Negative veto/unknown checks must prevent native launch. |
| 4. Fresh task intake | Submit the original approved new task through actual intake/service entry. Observe generated resource, grant, commissioning, live roster and manifest without prepared project-level approvals. Stop on any missing producer, changed identity, or unresolved original state. |
| 5. Java/MPh native execution | Only under existing approval and proven resource admission, record actual worker/native-call boundaries, cumulative clock, original operation ID and terminal evidence; compare the six frozen QoIs with independent review. No substitution of offline or conditional result for scientific acceptance. |
| 6. Recovery/batch | Verify original claim readback, duplicate request, controlled interruption, veto and independent-case progress while respecting shared resource exclusivity. Preserve raw historical evidence and ensure no clock reset, duplicate call or budget overrun. |
| 7. Handoff | Preserve exact logs, evidence digests, clock and QoI comparisons, decision outcomes and unresolved items. Report FIELD_PASS only if the actual full acceptance is established. Otherwise record the earliest causal blocker and POST_FIELD_REPAIR evidence. |

The historical method reference is COMSOL 6.4 build 293 / MPh 1.4.0;
it is not a release whitelist. No field version compatibility is established
without actual matching provider/method evidence. Retain STRICT_MULTI_AGENT,
INDEPENDENT_REQUIRED, AI_ONLY, independent veto, the six original QoIs and
14400 s cumulative native-solve budget. Do not request repeated human
approval for routine recovery. Do not bypass unknown history.

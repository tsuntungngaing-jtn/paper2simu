# DT-020 development goal registry

This record uses the original DT-020 operation and budget. Status describes the whole goal. Tests on controlled records do not certify a Windows principal or license.

| Goal | Status | Dependency and failure evidence | Change scope | Positive / negative acceptance | Verification and remaining work |
|---|---|---|---|---|---|
| G01 CI | IN_PROGRESS | PR 57 head 01bb6c5; prior queue double lacked effective window method | CI/test interfaces | All applicable jobs pass; no newly skipped coverage or relaxed safety tests | Six successful checks at 01bb6c5; repeat after each change |
| G02 Delegation | IMPLEMENTED | LocalPolicy starts with windows_admin; receipt evidence drift after load was accepted | Protected policy, scoped executor and trusted history | Authorized execution with original accounting; others denied writes and execution | Observation drift regression failed before fix, 21 entry tests passed after; pinned service action and scheduler-denial tests passed; actual two-principal ACL verification remains external |
| G03 Resume | VERIFIED | Original B13; policy SHA pins deployment | Attach-window, queue, deployment continuity | Fresh scoped chain preserves counts and history; reject expired grants, replay and cross-scope use | Registered-window suite and queue handoff tests passed; retain pinned runtime for an enrolled operation. Field draft uses reviewed first registration. |
| G04 Diagnostics | VERIFIED | Absent original ledger; protected and public diagnostics differ | Identity, check, progress, preflight, adoption and doctor | Read available metadata; no ledger creation, Worker, license or submission | Ordinary identity, doctor, read-only domain/clock, check, progress, preflight and adoption tests; expired task remains readable without admission. |
| G05 Positive execution | VERIFIED | Requires original operation, scoped resource and budget | Owned Worker, evidence, release and settlement | Complete controlled chain; handle stop, crash, failure, ACK loss and duplicate work | Spawned adapter, owned terminal, original Coordinator and clock exercised through production entry; see coverage below. |
| G06 Baseline | VERIFIED | Prior historical comparison and G05 | Historical worker and current caller differential | Useful execution retained; unsafe histories continue to block | Historical PC10 differential and controlled execution comparisons complete; field equivalence remains unverified. |
| G07 PC10 readiness | BLOCKED_EXTERNAL | Actual resource disposition and applicable window unavailable | Existing DT-020 field handoff | Original model, IDs and 14400s budget; reject invented bindings | Retained preflight and operator readback; authority disposition and registered deployment unresolved |
| G08 Delivery | PENDING | G01â€“G06 and release review | Offline suite, controlled integration, CI and deployment prompt | Verified branch ready for authorized merge; no commercial solve from central tests | Draft PR 57, final regression and merge outstanding |

## Scope of verification

G03¨CG06 VERIFIED denotes central controlled or historical evidence within the stated scope. It does not certify a production deployment. Keep G02 IMPLEMENTED until two real site identities and effective ACLs have been checked.

- G02: An unprivileged caller can request only the existing fixed action named after the immutable policy digest. OS denial propagates without fallback. The trusted host does the original ledger writes. No delegate-writable grants, clock or resource receipts were introduced.
- G03: Tests exercise expiry, scoped renewal, replay denial, altered records, fixtures, task expiry, count retention and two successive renewals. A one-sided renewal during a previous queue run blocks the next dispatch. At reservation the original policy checks the applicable window and count. An existing policy continues on its pinned deployment; see the side-by-side deployment handoff. No in-flight binary migration is claimed.
- G04: Local metadata reads do not start a solver. Protected progress and check use existing read-only Coordinator/clock and original pins. Missing files and an expired grant have explicit negative tests. An expired task still rejects a fresh submission.
- G05: test_spawned_production_protocol_settles_original_persistent_clock runs the production entry after separate controlled fixtures and phase evidence. The spawned adapter, actual host protocol, original operation, saved file/reopen receipt, observed child exit, Coordinator release and verified clock interval are tested in one run. Other tests cover short stop, save error, numerical exception, missing return, lost ACK, restart, exhaustion, conflicting history, multi-process reservation and duplicate suppression. The process harness owns one synthetic child. Windows Job Object and vendor solve field verification remain separate.
- G06: The historical PC10 windows-isolated-deadline-2 patch used Request/State, native Batch, Worker and Job Object. Central v0.4.0 is 6cf6355; 339 archived jobs demonstrate field execution and a retained sample demonstrates reopen. The current RT-003 host uses Java/MPh, a held release barrier, original budget and verified terminal/output receipts. Expired readback and repeated manual privilege coupling had controlled counterexamples and scoped changes. The historical whole-paper verdict was NOT_PASS. No new field equivalence or science verdict is inferred.
- G07: Use [the PC10 deployment and field acceptance prompt](dt-020-pc10-field-handoff.md). B01 and B13 still require actual evidence.
- G08: Verify six CI checks on the exact release head. At 98f2d87 the local Windows suite passed 856 tests and 158 subtests; its single skip required directory symlink privileges. Record final-head evidence in the release handoff. The changes are additive to the existing 0.6.6 baseline, with unchanged original policy and ledger schemas.


## UA-20261208 concentrated development goals (PR #58)

This separate goal scope follows the confirmed UA contract and reuses DT-017/020/021; the earlier DT-020 G01–G08 evidence above is unchanged. Baseline: 73f3d31c71928cea80da08db0259a9f69dcda184. No PC10 change or new commercial execution. SRE v0.2.0: preserve existing authority, use minimal source-backed fixes, distinguish controlled results from service restoration.

| Goal | Status | Evidence / next dependency |
|---|---|---|
| G01 | IN_PROGRESS | Frozen contract and canonical Skill precedence present; actual production entry and loading identity still require review. |
| G02 | IN_PROGRESS | Historical unregistered recovery: adoption plan emits exact commissioning digest; commission-registration consumes reviewed prepared draft through existing administrator registration. No new authority and no native run. Controlled regression checks matching digest, blocked draft, staging and unchanged original; real Windows registration and strict project commissioning remain open. |
| G03 | PENDING | Project-wide scoped receipt composition not established. |
| G04 | PENDING | Existing registered window renewal is not project-cycle authorization. |
| G05 | PENDING | Genuine independent production AI review integration not established; no fixture promotion. |
| G06 | PENDING | Existing bounded research path is not full strict native operations. |
| G07 | IN_PROGRESS | Fix categorical mesh, solver and postprocessing conditional planning in existing controller. Regression covers distinct alternatives, unlisted values, numeric gap rejection, persistence and no native authorization; CI not yet observed at this change. Autonomous evidence acquisition and production review remain open. |
| G08 | PENDING | Existing DT-020 controlled recovery is historical-profile evidence, not strict UA closure. |
| G09 | PENDING | Need nonzero controlled strict end-to-end operations and accounting. |
| G10 | IN_PROGRESS | Baseline five workflows passed; verify new exact head and review before any deployment. |

No new runtime gate, authority store, task identifier, or budget. Categorical candidate expansion is restricted to UA AI_ONLY; legacy model-choice handling stays unchanged. The assignment remains conditional and cannot authorize native execution. Do not dispatch PC10 until actual release gates are satisfied.

Historical recovery commissioning: an actual administrator may run `python -m server.pc10_adoption plan --request <original> --resource-receipt <actual-protected-receipt> --window-receipt <actual-protected-window>` (omit optional receipts only if already bound and applicable). Review the ready draft and its commissioning_sha256. In that same authorized session, use `commission-registration` with the same inputs, `--output <new-protected-policy> --commissioning-sha256 <reviewed-digest> --approve`. A changed draft or absent evidence is rejected. This is a convenience over existing registration only; it does not mint a resource/window receipt, create an executor identity, enroll a task, run fixtures, or start a solver. Existing enrolled policies use their original pinned workflow. No PC10 dispatch from this development record.

## ARC/F00–F06 refactor follow-up

F00: CI exception mismatch (PermissionError versus ValueError) corrected without modifying the authorization gate. F01: extracted the pure acceptance schema and deterministic bounded historical trial planner from runtime controller and historical executor; public aliases remain, operation IDs and numerical limits are unchanged. The policy validator imports the pure planner instead of the executor. Other enrollment/identity coupling still requires review. Exact-head CI remains required. No PC10 action.

F04: workflow snapshots now use an OS-held per-case lock and exact observed-byte comparison before replacing the original; stale writers fail instead of overwriting another controller's update. Nested state returned by the store is detached. Added deterministic stale-writer and spawned-process regressions. This protects scientific snapshot updates, not resource authority or the native clock; a stale controller must reload and reconcile, never auto-reset. CI and actual protected-directory behavior remain to be checked.

F02/F03: extend the existing two-key signer protocol to a separate native-operation signature domain, for finite exact approved solve/replay scopes; bind original native run, capability digest and observed A04 peer. The common native execution bridge consumes the current protected review bundle before reservation, preparation and native start, preserving the Coordinator, resource gate and original clock. Host-side receipt/context verification is still mandatory; no actual issuer or production launcher is provisioned. A controlled integration test uses two real Ed25519 keys, synthetic enrolled identities and adapter callbacks, and nonzero clock settlement. Complete build/mesh/physics, actual independent AI dispatch, dynamic project-wide scope, save/reopen evidence and next-paper acceptance remain open. No commercial solve.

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

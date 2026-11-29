# v0.6.4-dev Round 10 integration candidate

Approved scope R10-01–09; do not deploy, submit native jobs or merge main.
All previous A00 and A01–A09 role authority, unique native writer, original
journal, independent veto, strict <15% per frozen QoI and cumulative 4 h
case deadline remain unchanged.

- R10-01/02: existing owned Windows Batch route remains opt-in. Explicit
  COMSOL_ROOT + COMSOL_VERSION must agree with MPh discovery; 6.3 and 6.4
  are not interchangeable without installed-version evidence. MCP
  capabilities report shared mode and isolated preflight separately.
  Platform preflight is not license, stop, or native verification.
  deployment_identity.verify_live additionally compares an independently
  approved actual runtime/role/skill fingerprint to a verified observation;
  disk matches alone never count as loaded identity.
- R10-03: round10_workflow.dispatch_once invokes an externally enrolled
  read-only host callable only after the existing checkpoint-backed journal
  records a verified intent. Lost replies retain intent; no automatic retry.
  ResearchTransaction.dispatch_readonly is the opt-in entry point. Returned
  host bytes must carry the exact binding and call ID and pass the trusted
  verifier before immutable staging. Approval of the additive index delta
  and a newly pinned authority are still required before ack or output.
  The host must implement real ACL, stable idempotency, actual worker identity
  and independently authenticated receipts. Actual Codex binding remains open.
- R10-04: evaluate the existing reviewed dependency manifest and map invalidated
  artifacts to review nodes. Activate a reviewed revision and dispatch new
  A03 review via existing transaction, never clear veto on new evidence alone.
- R10-05: drain_ready refreshes after each action and detects no progress,
  bounded by action count. Real host must provide current authoritative view
  and use existing guards. It does not run a background scheduler.
- R10-06: cross_host_review preserves original job/operation/case and deadline,
  requires original and target verified observations. Transfer is candidate
  only; remote fencing, distributed single-writer service, and authorized
  ownership transfer remain unimplemented. Never use shared SQLite as a
  distributed lock. Unknown original job blocks any replacement.
- R10-07: opt-in optimization contract freezes objective and gain tolerance,
  compares fresh validated results, rejects no gain despite <15% absolute
  objective error. Additional checks never independently certify reproduction.
  For OPT-44 use 308.97 K and 310.33 K as source-linked candidate values,
  not as a newly authorized scoring contract. Resolve P044/OPT-44 identity.
- R10-08: verify retained actual trace projections and producer bytes via
  trusted verifier, existing same-thread linkage. Cross-thread consumption
  still requires authenticated send/read/review through existing handoff.
- R10-09: offline regressions use synthetic host/authority. Actual native
  and host acceptance remain NOT_RUN. No claim of production readiness.

## Verification ladder
L1 GitHub CI: full Linux/Windows regressions, verification gate, distribution,
version consistency, fault injection for lost reply, duplicate intent, stale
review, unchanged journal, changed deadline, missing/invalid trace, no-gain
optimization. Run tests/test_round10.py in addition to existing suites.
L2 ordinary computer: installed authenticated host read-only fixture; record
actual call and output bytes, negative ACL and duplicate intent, crash
between intent and ack, actual handoff consumption, current deployment
fingerprints. Record each as PASS/FAIL/BLOCKED/NOT_RUN.
L3 separately authorized solver host: same version as selected provider;
license and module, build/readback/save/reopen, owned Batch short normal
solve and deadline termination, verify process tree and original operation
identity; disconnect CLI while watchdog persists, verify no duplicate solve,
same absolute case budget. Use independent test cases not production jobs.
Measure stop request and confirmed stop, never claim timely termination from
request alone. Existing historical unresolved claims stay retained. No
production migration or formal release until independently approved.

The existing isolated supervisor has no new native capability claim here.
Pin actual executable identity and configuration in future native admission,
verify behavior for process creation crash, OS clock change, and stop
confirmation before formal activation.

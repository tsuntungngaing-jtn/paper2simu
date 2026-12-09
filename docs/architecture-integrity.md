# Architecture integrity and unattended execution

> **UA-20261208 precedence:** [latest confirmed user contract](autonomy-contract-ua-v066.md) governs new Skill-managed simulations: strict multi-agent and multiple independent AI reviews are required. Historical baseline/advisory lanes below remain only for already authorized historical work. Human participation is an interaction choice, not a profile downgrade. Project/batch once-only authorization and automatic in-scope review are required targets, not proven production capability. Actual authority, existing vetoes and original accounting remain binding.

Development review contract; never a runtime gate. Source review at 1bcf9fd34d013c53cbd37524ff6ca9157aca2926.
The user-reported PC10 architecture audit (local commit 715bc8c) is not available
on the remote. This central change independently addresses source-visible
issues; do not import or claim its private findings or exact local IDs.

## Review dimensions
- ARC-001: Dependency Graph
- ARC-002: Bootstrap Integrity
- ARC-003: Circular Dependency
- ARC-004: Authority Reachability
- ARC-005: Liveness Verification
- ARC-006: Gate Applicability
- ARC-007: Failure Propagation
- ARC-008: Recovery Reachability
- ARC-009: Deployment Consistency
- ARC-010: Baseline Equivalence
- ARC-011: Unattended Operation
- ARC-012: Architectural Complexity

For a substantive change, select applicable dimensions, record evidence and
review each new dependency's producer, initialization, restoration, operation
scope, failure isolation and terminal state. Distinguish static imports from
operational waits. Routine documentation edits do not require a full audit.

## Source-confirmed defects and limited repair

* comsol_doctor previously went through Runtime.call and shared_guard even
  though its purpose is local installation discovery. The candidate separates
  metadata from native actions and does not inspect a live session. Operator
  role scope, native model reads/writes, resource ownership and solve guards
  are unchanged. Missing configuration remains visible; occupancy and write
  admission remain unknown/not evaluated.
* Coordination.tla ReadyProgress and RunningProgress assert departure, not
  useful submission or verified terminal completion. The bounded Python model
  now reports explicit expiry/disconnect counterexamples and constructive
  submission/completion and recovery witnesses. This corrects the reporting
  and adds regressions, not a proof of universal liveness. The existing TLC
  properties and safety invariants are retained. A stronger model needs
  explicit stable authority/resource/budget assumptions, fairness, durable
  operation identity and terminal evidence, including recovery. Do not count
  timeout, veto or unknown remote state as useful completion.

## Future development acceptance

Every affected route should have both positive allowed and negative denied
scenarios. Separate metadata, native reads, model mutation, solve, scientific
acceptance and service administration. Test no-progress and recovery under
relevant stable assumptions; test safe external blocking when assumptions
fail. Distinguish missing configuration from permission and real external
authority. Prefer restoration of existing approved bindings; never fabricate
ownership, reset original history or bypass a veto. The historical PC10
execution baseline is an execution-equivalence benchmark, not scientific PASS.

Service bootstrap and distinct delegated service identities need a separate
design review and actual approved deployment evidence. Full end-to-end native
execution remains NOT_RUN for this central candidate. A viewer or Trellis
failure must never block admitted execution. No production changes are made.

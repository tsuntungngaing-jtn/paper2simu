# P2S-TRELLIS v1.0 — development governance and execution observability

Status: proposed development-only starter; not a runtime release or an enrolled Trellis installation.
Pinned Paper2Simu base: 2c35260cc4b3a6cb15ec1dd6987edbdc19708efa. Upstream: https://github.com/mindfold-ai/Trellis.
Canonical runtime contract: [SKILL](../../paper2simu/SKILL.md). Preserve it. Do not install any component in a production environment as part of this proposal.

## Boundary
Trellis manages developer tasks, specs, context and journals. SRE supports diagnosis. Paper2Simu owns native execution, resource admission, history, budgets and independent review. Metro is a read-only projection. No new coordinator, runtime gate, credentials, authority issuer, live collector or solver launcher. Failure of the viewer or Trellis must not stop an admitted solver. Never downgrade strict tasks, invent authorization, reset a clock, or duplicate unresolved jobs. No production or license changes.

## Canonical numbering
- A00-A09: existing runtime roles; use agent-knowledge/registry.json without renumbering.
- ST-001...: logical station IDs; RT-001...: route IDs; DT-001...: development task IDs; AC-001...: development acceptance IDs.
- INC-YYYYMMDD-NNN: incident; EV-YYYYMMDD-NNN: evidence index. Uniqueness scoped to repository; private evidence uses opaque references only. Existing B01-B13, AUD01-AUD08, E1-E4, L0-L5, case/operation/job IDs keep original meaning. Record namespace-qualified crosswalk; never reuse retired IDs. Station numbers are identifiers, not compulsory invocation order.
- Version and status are properties, never part of a station ID. Scope by host, actual loaded commit, profile, operation/case, observation time and evidence tier. Never transfer historical success to current production.

## Source precedence and states
Original plan/journal, native receipts, trusted resource/clock and independent review remain authoritative. Reuse scripts/agent_progress.py, server/pc10_progress.py and TRACE; do not create a parallel truth store. Standalone view remains structural only. PASS requires independently verified matching evidence; REPORTED_PASS is an archived report, not current verification. BLOCKED = confirmed unmet required gate; FAIL = observed attempted operation failed; WAITING_EXTERNAL = documented external dependency; NOT_REACHED = downstream of an applicable confirmed gate; NOT_RUN = no test executed; UNKNOWN = insufficient evidence; NOT_APPLICABLE = contract-supported exclusion; STALE = expired/mismatched evidence; RUNNING = current observed activity. Contradictory evidence is UNKNOWN pending reconciliation. Only applicable dependencies propagate blocking; no cross-route propagation from unrelated endpoint. Display source and time; no automatic authorization or scientific verdict.

## Structural map
See registry.json and metro.html. RT-001..003 are COMSOL paths, RT-004..006 Fluent paths. A route is selected by operation and actual capability; Native-first is a selector, not an interface. Shared stations represent dependencies rather than mandatory serial calls. Supervisor and recovery/observation can run concurrently. Acceptance and conditional optimization are independent of execution equivalence. Existing baseline and strict profiles remain distinct; missing optional advisers do not become mandatory. Route color identifies a route; station status color is separate. The demo includes historical reported success, dated incident and unobserved current scope. Imported snapshots are external assertions, never authenticated by HTML. No private evidence or live production data in GitHub.

## Development workflow
Initialize the official upstream in an isolated clone after reviewing a pinned release and license. Official CLI supports Codex (trellis init --codex -u <developer>); review generated files/hook permissions and merge without overwriting existing Codex configurations. Copy this approved spec into the generated .trellis/spec/backend/paper2simu-governance.md (or configured package layer) and link from its generated index. Use official task tooling to create DT-001..008, place each task's PRD, implementation and check context in generated task directories. Use Trellis plan/implement/check/finish workflow; no assumption that Trellis agents are A00-A09. Journals store redacted dev decisions, never raw solver logs, tokens, license files or databases. Keep private runtime snapshots outside Git. No mandatory runtime Trellis dependency.
See [task plan](tasks.md) and [snapshot schema](snapshot-format.md). This starter does not claim upstream CLI initialization, hook validation, actual evidence integration or native acceptance.

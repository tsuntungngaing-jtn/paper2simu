# Development task plan

All tasks are proposed, NOT_RUN. Dependencies are development dependencies, not runtime gates. Use the upstream task generator; do not invent its metadata format. Separate execution-equivalence acceptance from scientific QoI threshold and optimization. Each task records exact base/head, owner, scope, implementation/check context, tests, evidence, unresolved issues and rollback.

| Task | Title | Depends on | Acceptance | Definition of done |
|---|---|---|---|---|
| DT-001 | Bootstrap Trellis on an isolated development checkout | None | AC-001 | Review official pinned version, generated files, and Codex hook behavior; no production installation. |
| DT-002 | Freeze ID registry and crosswalk | DT-001 | AC-002 | IDs unique and immutable; preserve A00-A09 and legacy audit identifiers; no new runtime identity. |
| DT-003 | Historical baseline and divergence inventory | DT-002 | AC-003 | Separate central v0.4.0 from PC10 archived execution; compare exact deployment identities; preserve original history. |
| DT-004 | Read-only evidence adapter | DT-002 | AC-004 | Reuse existing progress/TRACE and verified native receipts; missing/stale evidence never becomes PASS; no raw secrets. |
| DT-005 | Metro view and dependency projection | DT-004 | AC-005 | Six routes, shared stations, route vs node state, first actual failed gate, not reached vs not run, independent evidence scope. |
| DT-006 | Authorized native equivalence regression | DT-003,DT-005 | AC-006 | Actual load, native solve, terminal observation, save/reopen, QoI extraction on applicable approved route; no optimization threshold. |
| DT-007 | Review and regression hardening | DT-005,DT-006 | AC-007 | Independent review, offline tests, live scope separate; tests for stale, missing, contradictory, branch isolation and no viewer authority. |
| DT-008 | Development handoff and journal | DT-007 | AC-008 | Record exact commit, evidence pointers and unresolved blockers; field NOT_RUN remains visible. |

## Context bindings
- DT-003: docs/native-last-mile-v066.md, docs/execution-recovery-ea-v066.md, historical deployment artifacts (private).
- DT-004/005: docs/agent-observability-v065.md, scripts/agent_progress.py, server/pc10_progress.py, paper2simu-execution-trace/SKILL.md.
- DT-006/007: docs/execution-continuity-v066.md, docs/native-first-v066.md, prompts/unified-acceptance.md, original resource/clock contract. Use only actual authorized resource and separate fixture budgets. Do not convert CI into field PASS.

## EDR-006 architecture rehabilitation

Scope covers the DT-003 version comparison and DT-006 recovery contracts. Three coordinated writers now consume the same verified history snapshot. Runtime owns the submission budget calculation. WorkflowStore publishes a case only after its file replacement succeeds. The regression entry points are tests/test_history_admission_architecture.py, tests/test_workflow_publication.py, tests/test_execution_boundaries.py, and tests/test_native_execution_bridge.py. Field acceptance remains with the licensed compute node under its original deadline and scientific contract.

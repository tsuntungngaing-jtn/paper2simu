# Persistent development workflow

Apply these stages to substantive development, debugging, regression, deployment and incident work. Record milestones in Trellis and individual solver events in the original Journal and TRACE.

## 1. Start and restore

Read the canonical `paper2simu/SKILL.md`, the matching task and journal, and applicable specifications. Run `python .trellis/scripts/get_context.py` and `python .trellis/scripts/task.py current --source`. Active pointers can be session-scoped. If empty or unrelated, search current and archived task directories by original operation, case, incident or DT identifier. Follow existing repair and evidence references. Identify central source, installed Skill, active runtime and worker revisions separately.

## 2. Define

Resume the matching DT. When no task matches, allocate an unused DT identifier through the canonical registry and use the upstream task generator. Record the objective, scope, non-objectives, original constraints, dependencies, stations, routes, required evidence, acceptance criteria and unresolved issues in its PRD. Preserve original case, operation and job IDs and the authorized scope.

## 3. Investigate

Use the SRE Reliability Engineering Skill when relevant and record its source or availability. Identify the last verified working condition, first observed divergence, failed operation, first unmet applicable prerequisite, root cause, derived blockers, existing evidence and smallest useful next action. Reuse prior diagnostics when version, operation, route and profile match. Repeat checks when scope or evidence changes.

## 4. Implement

Make evidence-supported changes within the approved scope. Record changed files and commits. Preserve the native execution contract, ownership and budgets. Record checkout implementation, installation and actual field execution separately. Keep development tooling outside resource admission and numerical computation.

For architecture-affecting changes, apply the proportional [ARC review](../architecture-integrity.md). Record initialization and recovery paths, applicable gates, safety and useful progress. Never add a runtime dependency solely for development review.

## 5. Verify

Record unit, regression, integration, actual deployment, native execution and scientific outcomes separately. Compare execution-continuity changes with the observed v0.4.0 baseline using appropriate authorized tests and matching operation boundaries. Preserve original acceptance conditions. Record omitted tests and reasons. Offline tests establish only their observed scope.

## 6. Visualize

Refresh the read-only metro from authoritative evidence. Show working, blocked, failed and unobserved stations, affected routes, first unmet dependency and independently available work. A visualization outage is a reporting defect. Continue admitted native operations under the existing runtime policy.

## 7. Record and hand off

Update the task and workspace journal with progress, evidence, decisions, confirmed findings, rejected hypotheses, tests performed and omitted, remaining blockers and next useful action. Review reusable findings before promotion into specifications. Future sessions start from this record. Keep sensitive evidence in its original storage and publish reviewed redactions only.

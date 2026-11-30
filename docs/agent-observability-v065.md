# v0.6.5-dev — evidence-grounded Agent progress

## Scope and launch

The canonical plan, journal, review authority, receipts, resource ledger, native provider and case clock remain authoritative. This release adds a derived **read-only structural view**, not a second orchestrator, collector, approval system or solver controller. A00 is the parent Orchestrator and A01–A09 are the nine specialist roles. Conditional roles need not run merely to fill a display.

From an approved repository checkout or installed Python package, run:

    python -m scripts.agent_progress /path/to/task-plan.json /path/to/trials/events.jsonl /path/to/new-private-dashboard

Open the generated index.html locally. Add --watch --interval 5 for automatically refreshed snapshots while the explicitly launched local process is alive (Ctrl+C stops only the viewer). The output directory must be new, private and distinct from production sources; no source is modified. The viewer uses no web server, external assets or network. The output is sensitive local metadata; place it in an operator-controlled directory with appropriate ACLs. Do not publish the output to GitHub. Only explicit plan/journal inputs are read; raw prompts, tool arguments, response bodies, private reasoning, credentials and full artifact paths are not rendered. IDs should be redacted by the approved source collector before inclusion.

For strict work-nodes/2 plans, the viewer reuses readonly_dispatch.project with plan/action bindings. It shows planned roles, recorded dispatch/output states, work completion records and structurally matched adoption edges; the latter are not authenticated TRACE USED. It keeps native A04 plan nodes distinct from read-only dispatch. Trial records without explicit verified mappings are displayed as unassigned. Missing records are UNKNOWN, not proof of no activity. The timeline preserves journal ordering and shows only actual recorded offset-aware times; no synthetic durations. The HTML renders per-role record-coverage bars (not measured completion), and a role-lane dot timeline using only recorded offset-aware event timestamps. It displays the latest 200 mapped events, while progress.json contains the full mapped projection. A partial tail, invalid event, inconsistent plan or activation requiring approved revision history yields an unavailable view, not guessed progress. The standalone viewer refuses revision activation. A trusted embedding host can call `read_verified_revision_view` with retained plan history, an independently approved receipt index, ReviewAuthority and an external JournalAnchor. It uses active_segment, verifies current completion receipts and never counts retired work against the current plan. A replay approval does not authenticate live agent activity. On Ctrl+C the watcher publishes STOPPED without page refresh. After an abnormal exit, use the last snapshot time to assess freshness. Restart with the original sources and a new output directory; an existing directory is never overwritten by a new process. Polling is a view, not a heartbeat or native progress observation. The viewer cannot grant authorization, clear claims or reset clocks. The operator must independently authenticate live sources.

## Evidence questions, not a replacement protocol

| Question | P2S-TRACE-1.0 relationship | Required authoritative evidence |
|---|---|---|
| E1 Invoked | L2 | Real Codex host dispatch, thread/turn/worker binding |
| E2 Executed | L3 plus actual tool/native receipts as applicable | MCP result, original artifacts, independent process observations |
| E3 Contributed | L4 | Current producer/consumer identity, hash, explicit ADOPTED and independently reviewed material effect |
| E4 Verified | L5 | Current independent review under the original gate |

L0 REGISTERED and L1 LOADED remain distinct. Recorded dispatch, output or completion cannot assert E1–E4. In v0.6.5-dev's standalone view all E1–E4 are UNKNOWN; authenticated live evidence and actual authority integration are pending. A trustworthy host may later project approved receipts using the existing verifier; never accept a boolean supplied by the worker as independent evidence.

## Six-layer observability contract

| Layer | Existing or intended source | Binding |
|---|---|---|
| Agent | Codex App Server actual schema, Gateway receipts | worker/thread/turn/dispatch |
| Tool | approved MCP provider | tool call, provider, receipt |
| Runtime | journal, coordination, case clock | operation/job/runtime/resource/claim |
| OS | independent process observer, optional Windows ETW | host, PID, process birth, exit |
| Solver | COMSOL/Fluent original readback and log | job, model, result and artifact digest |
| Science | journal, TRACE, independent review, frozen QoI | task/case/revision/artifact/review |

No new collector is shipped here. Exporting OpenTelemetry spans and W3C PROV relations is a future adapter task, not a new source of authority. Pin actual host and provider schemas and do not silently lower permissions. The Stage 8 fixture-only fencing service is not a process launcher. Do not substitute a dummy for comsolbatch.exe. F01–F09 and real host/native/permission/clock tests remain NOT_RUN; production domain clearance remains unresolved until site evidence. Existing A04 sole native writer, independent A05/A07 review, maximum three outstanding specialist dispatches, frozen task criteria, original hard cutoff, and historical sealed jobs remain unchanged.

## Research rationale and evaluation

- PROV-AGENT (https://arxiv.org/abs/2508.02866): link workflow activities, agent identities and artifacts.
- Who&When (https://proceedings.mlr.press/v267/zhang25cq.html): failure attribution at agent and step level; automated labels are hypotheses, not adjudication.
- MAST (https://arxiv.org/abs/2503.13657): distinguish specification, collaboration and verification failures.
- SagaLLM (https://doi.org/10.14778/3750601.3750611): retain transaction identity and reviewed compensation; do not assume native operations can roll back.
- Magentic-One (https://arxiv.org/abs/2411.04468): task/progress ledgers; reuse existing plan and journal.
- AgentSight (https://arxiv.org/abs/2508.02736): independently observe system boundaries; Windows observation remains site-specific.
- OpenTelemetry (https://opentelemetry.io/docs/), W3C PROV-O (https://www.w3.org/TR/prov-o/): optional interoperability mappings; no compliance certification.

Evaluate invocation coverage only against applicable required roles, contribution coverage against required artifact dispositions, trace completeness against predeclared events, and report unknown counts and zero-denominator NOT_APPLICABLE. Do not compute scientific acceptance from dispatch completion. Predeclare root-cause ground truth, false acceptance, duplicate submission, recovery, deadline violation and intervention metrics before controlled experiments. Compare single agent, deterministic checks, multi-agent orchestration, independent review and cross-layer tracing under matched budgets; not an implemented benchmark result.

## Acceptance

Run python -m pytest tests/test_agent_progress.py. The synthetic tests verify structural records, UNKNOWN evidence levels, native-node distinction, source immutability, conflict/revision/partial-tail handling and HTML escaping. Passing these checks is not field validation. Run existing CI and package gates before approval. On a pilot host, prove actual source events, independent receipt verification, revision replay, and authenticated cross-layer mapping before upgrading the display's evidence claims. Keep the current production Runtime and historical resources intact during evaluation.

# Read-only metro snapshots

Open `metro.html` directly. All six views run locally. The initial checkout contains one unobserved scope. The private PC10 edition embeds reviewed references and observations from the migration inventory. Its six views cover interfaces, role evidence, registration conditions, version comparison, tasks and provenance.

## Scope and semantics

Each `p2s-metro-snapshot/2` describes one deployment, route, case, profile and operation. Scope strings are exact, including original operation IDs. Distinguish a cohort label from an operation ID and identify the original job index in the evidence reference. Other routes and absent observations display UNKNOWN. A topology line places logical stations on a route. Only recorded applicable dependencies appear in station details.

A station stores `state`, a plain-text `note`, and an `evidence` array of EV identifiers. Optional fields include `observed_at`, `valid_until`, `upstream`, `task`, `acceptance`, `incident` and `root_cause`. Supply an offset-aware observation timestamp when available. Supply a validity deadline only where the source contract defines one. The report distinguishes archive time, observation time and live freshness. Current PASS is scoped to the recorded instant and source. Contract expiry marks stale evidence. Optional `recorded_scope` fields preserve the original deployment, route, case, profile, operation or runtime. A mismatched binding displays STALE. Keep genuinely unknown source timestamps null.

Preserve explicit failures and explicit unmet conditions separately. A blocked dependency alone cannot prove that a later operation was never reached. Use NOT_REACHED only with a matching historical record. The optional `first` object cites documented station IDs for `failed`, `unmet`, and `not_reached`. An absent ordering remains unknown. The viewer never chooses a first failure by station number.

The optional `incidents` list contains redacted summaries and original condition IDs. The `tasks` list exposes the five acceptance dimensions as a snapshot. The Evidence viewer displays the indexed content digest and reviewed locator. The private edition can include a protected local path and short extract. Keep private bundles outside Git.

## Reviewed offline rendering

Save the approved inputs as an object with a `snapshots` list and optional `initial` selection. Pass that file to the renderer. It writes a new HTML document and refuses to replace an existing destination.

```sh
python docs/trellis/metro_projection.py reviewed-local-bundle.json local-metro.html
```

An optional top-level `tasks_root` points to the official Trellis tasks directory. The builder reads generated task.json files, the PRD acceptance tables and PRD digests to build the project task board.

The renderer can consume explicit, already retained Agent Progress, TRACE and PC10 Progress exports through an optional per-snapshot `bindings` list. Each binding contains `kind`, `file`, `sha256` and a matching indexed `evidence` ID.

- `agent-progress` requires the exact `task_id`, `plan_sha256` and `journal_sha256` from the existing Agent Progress projection. Structural role counts cannot establish actual scientific-agent execution or independence.
- `trace` requires the original `event_id`, `trace_id` and `span_id` and matches the case and operation. Only its redacted locator is rendered.
- `pc10-progress` requires a retained `pc10-production-progress/1` original-ledger readback in historical scope with an exact case and unique operation. Terminal and extraction readbacks remain historical reports. Numerical threshold, submission and independent acceptance are separate questions.

Inspect the retained locator, identity and original bytes before documenting a fact as observed. Hash verification establishes byte identity only. The renderer has no runtime imports, credential access, journal writers, HTTP client, or solver interface.

## Local import

Use a single v2 object from the reviewed bundle for interactive file import. Each evidence object has `title`, `locator`, and an optional SHA-256. The importer indexes only redacted text and renders original scope labels. Imported success, liveness, block, failure, applicability and downstream assertions cannot establish confirmed current field evidence, and historical success remains REPORTED_PASS. V1 input can be inspected in a separate unscoped table. Imported material never changes the embedded snapshots or the source file.

## Controlled browser checks

With Python Playwright installed, set `METRO_BROWSER` to an installed Chromium-family executable and run `python docs/trellis/tests/test_trellis_metro.py -v`. The tests use temporary, explicitly synthetic scopes. Verify delivery separately against the private retained snapshots. Testing the read-only UI does not exercise a native solver.

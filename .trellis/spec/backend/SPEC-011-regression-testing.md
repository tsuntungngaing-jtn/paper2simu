# SPEC-011 Regression Testing

## Purpose and scope

Repeat the smallest applicable regression and record the tested revision. Compare execution-continuity changes to the retained historical route. Apply this specification to ST-003, ST-010, ST-012, ST-014, ST-015 on the operation's applicable routes.

## Existing implementation and authoritative sources

Offline test fixtures exercise reservation, owned execution, duplicate rejection and historical reconciliation. Native receipts have a separate scope.

[docs/verification-driven-v0.6.0.md](../../../docs/verification-driven-v0.6.0.md) · [.github/workflows/isolated-executor.yml](../../../.github/workflows/isolated-executor.yml)

Central source baseline `2c35260cc4b3a6cb15ec1dd6987edbdc19708efa`. Implementation evidence is IMPLEMENTED_OFFLINE for source-backed machinery. The retained PC10 reference is ART-20261207-236. Its observation is HISTORICAL_REPORTED unless backed by a separately scoped original receipt. Current field applicability is UNKNOWN without a matching receipt.

## Required and prohibited behavior

Repeat the smallest applicable regression and record the tested revision. Compare execution-continuity changes to the retained historical route. Do not convert a merged change or passing unit suite into a field acceptance.

## Dependencies and acceptance

Related specifications: SPEC-010, SPEC-015. Run the affected existing tests and inspect each required evidence dimension separately.

For changes to service initialization, routing, authority, coordination or recovery, apply [architecture integrity](../../../docs/architecture-integrity.md). Test both allowed progress and denied operations; departure from readiness/running is not proof of submission/completion.

## Known limitations

Publisher CI and local offline verification can have different dependency sets.

## Related incidents, stations and routes

Incident: No specific incident binding established. Stations: ST-003, ST-010, ST-012, ST-014, ST-015. Routes: RT-001, RT-002, RT-003, RT-004, RT-005, RT-006. Routes identify possible interfaces, subject to the frozen contract.

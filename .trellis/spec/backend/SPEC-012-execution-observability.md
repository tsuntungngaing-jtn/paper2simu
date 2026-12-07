# SPEC-012 Execution Observability

## Purpose and scope

Scope every station to the matched deployment, route, operation and actual observation. Distinguish first failed attempt from first unmet prerequisite. Apply this specification to ST-003, ST-013, ST-014, ST-019 on the operation's applicable routes.

## Existing implementation and authoritative sources

Agent Progress projects original plan and journal events. TRACE binds invocations, outputs, adoption and review. Metro selects a read-only projection.

[docs/agent-observability-v065.md](../../../docs/agent-observability-v065.md) · [scripts/agent_progress.py](../../../scripts/agent_progress.py) · [server/pc10_progress.py](../../../server/pc10_progress.py)

Central source baseline `2c35260cc4b3a6cb15ec1dd6987edbdc19708efa`. Implementation evidence is IMPLEMENTED_OFFLINE for source-backed machinery. The retained PC10 reference is ART-20261207-389. Its observation is HISTORICAL_REPORTED unless backed by a separately scoped original receipt. Current field applicability is UNKNOWN without a matching receipt.

## Required and prohibited behavior

Scope every station to the matched deployment, route, operation and actual observation. Distinguish first failed attempt from first unmet prerequisite. Never synthesize timestamps, route-wide failures or elapsed progress from polling.

## Dependencies and acceptance

Related specifications: SPEC-010, SPEC-013. An archived observation remains historical under deployment selection. Unobserved stations retain their evidence state.

## Known limitations

A report cannot independently authenticate the incident it describes.

## Related incidents, stations and routes

Incident: INC-20261202-001. Stations: ST-003, ST-013, ST-014, ST-019. Routes: RT-001, RT-002, RT-003, RT-004, RT-005, RT-006. Routes identify possible interfaces, subject to the frozen contract.

# SPEC-008 Agent Roles and Authority

## Purpose and scope

Bind role, actual worker and evidence to the operation and approved profile. Apply this specification to ST-001, ST-008, ST-012, ST-017, ST-018 on the operation's applicable routes.

## Existing implementation and authoritative sources

A00 coordinates A01–A09. A04 handles authorized writes. A05 and A07 retain the applicable independent veto and scientific decision.

[agent-knowledge/registry.json](../../../agent-knowledge/registry.json) · [docs/multi-agent-orchestration.md](../../../docs/multi-agent-orchestration.md)

Central source baseline `2c35260cc4b3a6cb15ec1dd6987edbdc19708efa`. Implementation evidence is IMPLEMENTED_OFFLINE for source-backed machinery. The retained PC10 reference is ART-20261207-373. Its observation is HISTORICAL_REPORTED unless backed by a separately scoped original receipt. Current field applicability is UNKNOWN without a matching receipt.

## Required and prohibited behavior

Bind role, actual worker and evidence to the operation and approved profile. Do not treat a role configuration, Trellis task or a different profile as resource permission.

## Dependencies and acceptance

Related specifications: SPEC-001. A strict test must demonstrate the actual writer permitted and an unauthorized writer rejected at the resource.

## Known limitations

Offline role files establish intended responsibilities only.

## Related incidents, stations and routes

Incident: INC-20261202-001. Stations: ST-001, ST-008, ST-012, ST-017, ST-018. Routes: RT-001, RT-002, RT-003, RT-004, RT-005, RT-006. Routes identify possible interfaces, subject to the frozen contract.

## User-confirmed EDR-008 requirement change

[REQ-M0708-Q1–Q8](../../../docs/edr-008-authorization-contract.md) supersede historical design assumptions about repeat operation approvals and version-specific authority. Preserve real external vetoes, operation lineage and trusted execution identity. This is the target contract, not evidence that legacy entry points already implement it. No new runtime gate is introduced by this specification.

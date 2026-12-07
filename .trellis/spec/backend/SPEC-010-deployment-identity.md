# SPEC-010 Deployment Identity

## Purpose and scope

Read the live connector capability response and compare its source digest with the actual loaded tree when accessible. Apply this specification to ST-003, ST-007, ST-009, ST-012 on the operation's applicable routes.

## Existing implementation and authoritative sources

Installed skill bytes, provider-reported build, candidate commit and running Worker are separately identifiable.

[server/deployment_identity.py](../../../server/deployment_identity.py) · [docs/pc10-production-followup-v066.md](../../../docs/pc10-production-followup-v066.md)

Central source baseline `2c35260cc4b3a6cb15ec1dd6987edbdc19708efa`. Implementation evidence is IMPLEMENTED_OFFLINE for source-backed machinery. The retained PC10 reference is ART-20261207-389. Its observation is HISTORICAL_REPORTED unless backed by a separately scoped original receipt. Current field applicability is UNKNOWN without a matching receipt.

## Required and prohibited behavior

Read the live connector capability response and compare its source digest with the actual loaded tree when accessible. Do not infer the active runtime from a package label, checkout, launcher receipt or CI.

## Dependencies and acceptance

Related specifications: SPEC-001. Identify the exact source, installed skill and live endpoint independently. Explicitly record unknown active Worker lineage.

## Known limitations

A loaded connector proves metadata service availability for that observation only.

## Related incidents, stations and routes

Incident: INC-20261202-001. Stations: ST-003, ST-007, ST-009, ST-012. Routes: RT-001, RT-002, RT-003, RT-004, RT-005, RT-006. Routes identify possible interfaces, subject to the frozen contract.

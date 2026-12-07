# SPEC-002 Native Solver Interfaces

## Purpose and scope

Bind each observed interface to the actual build, operation and original native receipt. Apply this specification to ST-009, ST-010, ST-011, ST-020, ST-021, ST-022 on the operation's applicable routes.

## Existing implementation and authoritative sources

MCP request handling, Batch process supervision and Java/MPh method calls can participate in the same operation. Fluent Journal and PyFluent have separate readbacks.

[docs/isolated-executor-v0.6.1.md](../../../docs/isolated-executor-v0.6.1.md) · [docs/fluent-native-provider-candidate.md](../../../docs/fluent-native-provider-candidate.md) · [server/isolated_batch.py](../../../server/isolated_batch.py)

Central source baseline `2c35260cc4b3a6cb15ec1dd6987edbdc19708efa`. Implementation evidence is IMPLEMENTED_OFFLINE for source-backed machinery. The retained PC10 reference is ART-20261207-380. Its observation is HISTORICAL_REPORTED unless backed by a separately scoped original receipt. Current field applicability is UNKNOWN without a matching receipt.

## Required and prohibited behavior

Bind each observed interface to the actual build, operation and original native receipt. Do not promote an installed executable or API signature to successful computation.

## Dependencies and acceptance

Related specifications: SPEC-001. Trace a particular launch or readback from request to the corresponding native artifact.

## Known limitations

Historical P044 MCP-to-Batch evidence establishes no current Fluent availability.

## Related incidents, stations and routes

Incident: No specific incident binding established. Stations: ST-009, ST-010, ST-011, ST-020, ST-021, ST-022. Routes: RT-001, RT-002, RT-003, RT-004, RT-005, RT-006. Routes identify possible interfaces, subject to the frozen contract.

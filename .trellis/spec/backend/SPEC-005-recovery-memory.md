# SPEC-005 Recovery Memory

## Purpose and scope

Before retry, check the existing reservation, failure, changed evidence and original job. Apply this specification to ST-005, ST-007, ST-018 on the operation's applicable routes.

## Existing implementation and authoritative sources

The private recovery database reserves repairs by case, build, model revision and normalized action. The read-only knowledge pack supplies retrieval leads.

[docs/recovery-memory.md](../../../docs/recovery-memory.md) · [scripts/recovery_memory.py](../../../scripts/recovery_memory.py)

Central source baseline `2c35260cc4b3a6cb15ec1dd6987edbdc19708efa`. Implementation evidence is IMPLEMENTED_OFFLINE for source-backed machinery. The retained PC10 reference is ART-20261207-503. Its observation is HISTORICAL_REPORTED unless backed by a separately scoped original receipt. Current field applicability is UNKNOWN without a matching receipt.

## Required and prohibited behavior

Before retry, check the existing reservation, failure, changed evidence and original job. Do not create a timestamp-based repair key or copy private recovery state into Trellis.

## Dependencies and acceptance

Related specifications: SPEC-007. Replaying an unchanged repair finds the earlier attempt. Any new attempt cites the fact that changed.

## Known limitations

Availability and contents of an operator's database require local evidence.

## Related incidents, stations and routes

Incident: No specific incident binding established. Stations: ST-005, ST-007, ST-018. Routes: RT-001, RT-002, RT-003, RT-004, RT-005, RT-006. Routes identify possible interfaces, subject to the frozen contract.

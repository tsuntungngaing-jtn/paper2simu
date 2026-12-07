# SPEC-006 Resource Coordination

## Purpose and scope

Preserve previously enrolled resources. Distinguish the initial enrollment decision from recovery of an existing ledger. Apply this specification to ST-004, ST-005, ST-006 on the operation's applicable routes.

## Existing implementation and authoritative sources

The Coordinator checks the original domain, claims, root participation and operation history under reservation.

[server/coordination.py](../../../server/coordination.py) · [docs/pc10-registration-lifecycle-v066.md](../../../docs/pc10-registration-lifecycle-v066.md)

Central source baseline `2c35260cc4b3a6cb15ec1dd6987edbdc19708efa`. Implementation evidence is IMPLEMENTED_OFFLINE for source-backed machinery. The retained PC10 reference is ART-20261207-501. Its observation is HISTORICAL_REPORTED unless backed by a separately scoped original receipt. Current field applicability is UNKNOWN without a matching receipt.

## Required and prohibited behavior

Preserve previously enrolled resources. Distinguish the initial enrollment decision from recovery of an existing ledger. Do not infer idleness from an empty queue or create a fresh ledger to clear unresolved ownership.

## Dependencies and acceptance

Related specifications: SPEC-001. Two requests for the same reserved operation cannot both launch. A historical audit points to the first unmet binding.

## Known limitations

Pre-Coordinator deployments used a different mechanism. Candidate fixtures have their own domain.

## Related incidents, stations and routes

Incident: INC-20261202-001. Stations: ST-004, ST-005, ST-006. Routes: RT-001, RT-002, RT-003, RT-004, RT-005, RT-006. Routes identify possible interfaces, subject to the frozen contract.

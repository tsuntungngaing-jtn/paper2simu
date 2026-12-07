# SPEC-003 Native-first Routing

## Purpose and scope

Retain case, budget and reservation when evaluating a different lane. Reconcile an ambiguous launch first. Apply this specification to ST-005, ST-007, ST-009, ST-010, ST-011, ST-020, ST-021, ST-022 on the operation's applicable routes.

## Existing implementation and authoritative sources

The selector evaluates the requested operation, current job disposition, verified capabilities and allowed reuse.

[docs/native-first-v066.md](../../../docs/native-first-v066.md) · [server/native_first.py](../../../server/native_first.py)

Central source baseline `2c35260cc4b3a6cb15ec1dd6987edbdc19708efa`. Implementation evidence is IMPLEMENTED_OFFLINE for source-backed machinery. The retained PC10 reference is ART-20261207-380. Its observation is HISTORICAL_REPORTED unless backed by a separately scoped original receipt. Current field applicability is UNKNOWN without a matching receipt.

## Required and prohibited behavior

Retain case, budget and reservation when evaluating a different lane. Reconcile an ambiguous launch first. Do not use an unrelated MCP lookup failure to mark every solver route unavailable.

## Dependencies and acceptance

Related specifications: SPEC-002, SPEC-006, SPEC-007. With an unknown original job, selection refuses a duplicate launch. A route-specific observation leaves other interfaces independent.

## Known limitations

A selector result is advisory. Endpoint enrollment requires field evidence.

## Related incidents, stations and routes

Incident: INC-20261202-001. Stations: ST-005, ST-007, ST-009, ST-010, ST-011, ST-020, ST-021, ST-022. Routes: RT-001, RT-002, RT-003, RT-004, RT-005, RT-006. Routes identify possible interfaces, subject to the frozen contract.

# SPEC-007 Historical Reconciliation

## Purpose and scope

Retain the original IDs, resource scope, consumed time and scientific verdict. Apply this specification to ST-004, ST-005, ST-014 on the operation's applicable routes.

## Existing implementation and authoritative sources

A reviewed disposition binds the old manifest, claim and evidence to a specific original job. Under the confirmed DT-020 target, routine in-scope recovery uses trustworthy native evidence and existing authority, without repeated human signatures. Exceptional signed disposition remains for ambiguous legacy evidence or formally registered strict policies until authorized migration. See [requirements traceability](../../../docs/trellis/dt-020-requirements-alignment.md).

[docs/historical-ledger.md](../../../docs/historical-ledger.md) · [server/historical_ledger.py](../../../server/historical_ledger.py)

Central source baseline `2c35260cc4b3a6cb15ec1dd6987edbdc19708efa`. Implementation evidence is IMPLEMENTED_OFFLINE for source-backed machinery. The retained PC10 reference is ART-20261207-498. Its observation is HISTORICAL_REPORTED unless backed by a separately scoped original receipt. Current field applicability is UNKNOWN without a matching receipt.

## Required and prohibited behavior

Retain the original IDs, resource scope, consumed time and scientific verdict. Never edit a historical manifest, fabricate a release or count metadata retrieval as a fresh solve.

## Dependencies and acceptance

Related specifications: SPEC-006. Look up the original job and verify the approved disposition against its digest before any new launch.

## Known limitations

An archived terminal record does not identify every other outstanding claim.

## Related incidents, stations and routes

Incident: INC-20261202-001. Stations: ST-004, ST-005, ST-014. Routes: RT-001, RT-002, RT-003, RT-004, RT-005, RT-006. Routes identify possible interfaces, subject to the frozen contract.

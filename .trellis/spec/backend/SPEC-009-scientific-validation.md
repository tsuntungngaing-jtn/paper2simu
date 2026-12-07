# SPEC-009 Scientific Validation

## Purpose and scope

For P044 apply the original strict per-item threshold and frozen near-zero rule. Preserve calibration and held-out labels. Apply this specification to ST-002, ST-015, ST-016, ST-017, ST-018 on the operation's applicable routes.

## Existing implementation and authoritative sources

The paper contract freezes cases, QoIs, units, extraction windows, comparison and independent acceptance. The P044 scope retained six QoIs.

[prompts/paper-reproduction-task.md](../../../prompts/paper-reproduction-task.md) · [server/optimization_contract.py](../../../server/optimization_contract.py)

Central source baseline `2c35260cc4b3a6cb15ec1dd6987edbdc19708efa`. Implementation evidence is IMPLEMENTED_OFFLINE for source-backed machinery. The retained PC10 reference is ART-20261207-214. Its observation is HISTORICAL_REPORTED unless backed by a separately scoped original receipt. Current field applicability is UNKNOWN without a matching receipt.

## Required and prohibited behavior

For P044 apply the original strict per-item threshold and frozen near-zero rule. Preserve calibration and held-out labels. Do not average away a failing case or treat native completion as scientific acceptance.

## Dependencies and acceptance

Related specifications: SPEC-008, SPEC-013. Recover original metric and comparison window, original verdict and every designated result. Leave an unavailable item unresolved.

## Known limitations

A historical conditional pass applies only to the original contract and subset.

## Related incidents, stations and routes

Incident: No specific incident binding established. Stations: ST-002, ST-015, ST-016, ST-017, ST-018. Routes: RT-001, RT-002, RT-003, RT-004, RT-005, RT-006. Routes identify possible interfaces, subject to the frozen contract.

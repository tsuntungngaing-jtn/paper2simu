# SPEC-013 Evidence and Provenance

## Purpose and scope

Preserve source digest, case, operation, observation date and evidence tier. Keep conflicts in the index. Apply this specification to ST-002, ST-005, ST-017, ST-019 on the operation's applicable routes.

## Existing implementation and authoritative sources

TRACE L0–L5 and E1–E4 describe different provenance questions. Original journals and artifacts bind native and scientific claims.

[paper2simu-execution-trace/SKILL.md](../../../paper2simu-execution-trace/SKILL.md) · [docs/agent-observability-v065.md](../../../docs/agent-observability-v065.md)

Central source baseline `2c35260cc4b3a6cb15ec1dd6987edbdc19708efa`. Implementation evidence is IMPLEMENTED_OFFLINE for source-backed machinery. The retained PC10 reference is ART-20261207-392. Its observation is HISTORICAL_REPORTED unless backed by a separately scoped original receipt. Current field applicability is UNKNOWN without a matching receipt.

## Required and prohibited behavior

Preserve source digest, case, operation, observation date and evidence tier. Keep conflicts in the index. Do not rewrite evidence or reuse an evidence ID for different content.

## Dependencies and acceptance

Related specifications: SPEC-001. Resolve an opaque reference locally and compare the retained SHA-256 with the indexed original bytes.

## Known limitations

A digest identifies bytes. It does not establish custody, authorship or correctness.

## Related incidents, stations and routes

Incident: INC-20261202-001. Stations: ST-002, ST-005, ST-017, ST-019. Routes: RT-001, RT-002, RT-003, RT-004, RT-005, RT-006. Routes identify possible interfaces, subject to the frozen contract.

# SPEC-016 Security and Confidentiality

## Purpose and scope

Publish reviewed summaries with opaque references. Inspect staged names and bytes and verify the release exclusion for development data. Apply this specification to ST-003, ST-008, ST-019 on the operation's applicable routes.

## Existing implementation and authoritative sources

The publication allowlist separates public development material from private runtime, models, paths, identities and license data.

[docs/trellis/snapshot-format.md](../../../docs/trellis/snapshot-format.md) · [scripts/release.py](../../../scripts/release.py)

Central source baseline `2c35260cc4b3a6cb15ec1dd6987edbdc19708efa`. Implementation evidence is IMPLEMENTED_OFFLINE for source-backed machinery. The retained PC10 reference is ART-20261207-501. Its observation is HISTORICAL_REPORTED unless backed by a separately scoped original receipt. Current field applicability is UNKNOWN without a matching receipt.

## Required and prohibited behavior

Publish reviewed summaries with opaque references. Inspect staged names and bytes and verify the release exclusion for development data. Do not upload license records, authentication material, raw logs, Coordinator state or original model files.

## Dependencies and acceptance

Related specifications: SPEC-013. Public staged files match the reviewed allowlist. Exported skill archives omit the private index and dashboard snapshots.

## Known limitations

File-name checks alone cannot establish redaction. Review content and ownership as well.

## Related incidents, stations and routes

Incident: No specific incident binding established. Stations: ST-003, ST-008, ST-019. Routes: RT-001, RT-002, RT-003, RT-004, RT-005, RT-006. Routes identify possible interfaces, subject to the frozen contract.

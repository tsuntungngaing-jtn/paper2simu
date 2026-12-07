# SPEC-004 Worker and Process Supervision

## Purpose and scope

Retain process-birth identity, terminal observation and unrelated-process survival evidence for the actual stop claim. Apply this specification to ST-010, ST-012, ST-013, ST-014 on the operation's applicable routes.

## Existing implementation and authoritative sources

The isolated executor separates submission from an owned process tree. The Windows Job Object provides an ownership boundary for termination.

[docs/isolated-executor-v0.6.1.md](../../../docs/isolated-executor-v0.6.1.md) · [server/isolated_worker.py](../../../server/isolated_worker.py) · [server/windows_job.py](../../../server/windows_job.py) · [server/native_owned_controller.py](../../../server/native_owned_controller.py)

Central source baseline `2c35260cc4b3a6cb15ec1dd6987edbdc19708efa`. Implementation evidence is IMPLEMENTED_OFFLINE for source-backed machinery. The retained PC10 reference is ART-20261207-214. Its observation is HISTORICAL_REPORTED unless backed by a separately scoped original receipt. Current field applicability is UNKNOWN without a matching receipt.

## Required and prohibited behavior

Retain process-birth identity, terminal observation and unrelated-process survival evidence for the actual stop claim. Never use global process termination or infer solver success from a supervisor exit code.

## Dependencies and acceptance

Related specifications: SPEC-002. Bind start/stop and terminal state to the same owned run. A successful stop and a normal solve need separate receipts.

## Known limitations

The historical Windows worker and a current candidate share a design without establishing deployment equivalence.

## Related incidents, stations and routes

Incident: INC-20261202-001. Stations: ST-010, ST-012, ST-013, ST-014. Routes: RT-002, RT-003. Routes identify possible interfaces, subject to the frozen contract.

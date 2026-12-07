# SPEC-014 Development Workflow

## Purpose and scope

Resume the same task across sessions. Record objective, scope, verification dimensions, first divergence and smallest useful action. Apply this specification to ST-001, ST-019 on the operation's applicable routes.

## Existing implementation and authoritative sources

Trellis holds project specifications, development tasks, decisions and milestone journals. SRE investigations consult existing repair records.

[docs/trellis/README.md](../../../docs/trellis/README.md) · [docs/trellis/tasks.md](../../../docs/trellis/tasks.md)

Central source baseline `2c35260cc4b3a6cb15ec1dd6987edbdc19708efa`. Implementation evidence is DESIGN_ONLY in PR #54, followed by isolated development integration in DT-022. The retained PC10 reference is ART-20261207-237. Its observation is HISTORICAL_REPORTED unless backed by a separately scoped original receipt. Current field applicability is UNKNOWN without a matching receipt.

## Required and prohibited behavior

Resume the same task across sessions. Record objective, scope, verification dimensions, first divergence and smallest useful action. Do not create a task per solver iteration or make a Trellis journal a launch prerequisite.

## Dependencies and acceptance

Related specifications: SPEC-001, SPEC-012. A new development session retrieves the active task, incident and journal without repeating a diagnostic.

## Known limitations

A fresh machine must initialize the pinned developer tools and obtain its authorized private evidence separately.

## Related incidents, stations and routes

Incident: No specific incident binding established. Stations: ST-001, ST-019. Routes: RT-001, RT-002, RT-003, RT-004, RT-005, RT-006. Routes identify possible interfaces, subject to the frozen contract.

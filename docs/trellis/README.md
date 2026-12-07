# Paper2Simu development records and execution metro

The project instructions are in [AGENTS.md](../../AGENTS.md). The canonical [Paper2Simu skill](../../paper2simu/SKILL.md) governs simulation. Development records use [Trellis 0.6.17](https://github.com/mindfold-ai/Trellis/releases/tag/v0.6.17) in an isolated checkout.

| Development operation | Entry point |
| --- | --- |
| Initialize a development checkout | [Installation and handoff restoration](install.md) |
| Resume an investigation | [Development workflow](development-workflow.md) and [specification index](../../.trellis/spec/backend/index.md) |
| Report progress | [Nine-section report](progress-report.md) |
| Look up an identifier | [Canonical registry](registry.json) and [the proposal's original task plan](tasks.md) |
| Inspect observations | [Local metro viewer](metro.html) and [snapshot format](snapshot-format.md) |

For architecture-affecting changes use [ARC-001–ARC-012](../architecture-integrity.md).

## Identifier allocation

Before allocating an identifier, fetch the target development base and search the registry for an existing function or prior incident. Use the next available sequence in the namespace, or the next sequence for the allocation date for ART, EV, INC and DEC. Preserve retired entries permanently. Within a concurrent change, check the registry again against the actual integration base before merging. DT is permanent development work and TR is this migration program. Add references and development dependencies to the same reviewed change.

The stable identity consists of an ID, its original function and, for private records, a content commitment. Original private paths and case/operation/job IDs can be resolved only using the protected inventory and crosswalk. The public registry allocates opaque private references. Two retained originals with identical contents may have different artifact IDs.

With a trusted base commit containing the registry run:

```sh
python docs/trellis/check_registry.py --base <previous-reviewed-commit>
python -m pytest -q docs/trellis/tests/test_trellis_registry.py
```

Use a trusted prior commit for deletion and reassignment checks. A registry compared with itself only verifies internal consistency. The original proposal has 22 stations, six interface routes and eight development tasks. Development dependencies in the registry do not define solver gates.

## Observation scope

Journal, TRACE, native receipts, the original Coordinator and independent review retain their existing roles. The viewer reads scoped exports and reviewed historical references. An unavailable viewer or development journal has no effect on execution. The public viewer opens without private PC10 observations. The authorized local delivery includes the scoped snapshots and their provenance.

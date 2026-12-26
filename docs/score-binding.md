# Single-case Fluent scoring

Use inline task metrics or explicitly select a local file before the first submission. A neighboring file is never selected by name alone. Keep cross-case ratios on the paired route.

## Task preparation

For a separate file put the following field in the task, with the SHA-256 of the exact bytes. Set round_evidence.metrics_source to the filename when using round evidence. Keep any inline metrics identical or omit them. Conflicts require review.

```json
{"score_binding": {"file": "scores.json", "sha256": "<64 hex digits>"}}
```

Example scores.json for a synthetic study. Replace the identities, asset digest, report names, selections, scales, references and sources with reviewed values. Set the plan version explicitly to 23.1, 23.1.0 or 24.2. The reports list must match the plan in order. Native report names alone cannot establish selection, averaging method or physical units. Verify them against the prepared case and keep the evidence with the task.

```json
{
  "paper": "example", "case_id": "a", "operation_id": "op",
  "case_sha256": "<prepared case SHA-256>",
  "reports": ["wall_avg", "bulk", "p1", "p2"],
  "metrics": {
    "Nu": {
      "formula": "nu_wall_bulk", "unit": "1", "reference": 10,
      "source": "synthetic table", "definition": "scale_K / (wall - fluid)",
      "scale_K": 120, "scale_source": "synthetic q_flux * Dh / k",
      "inputs": {
        "wall": {"report":"wall_avg","unit":"K","selection":"heated contact area mean"},
        "fluid": {"report":"bulk","unit":"K","selection":"channel volume mean"}
      }
    },
    "Tf": {
      "formula":"fluid_temperature","unit":"K","reference":300,
      "source":"synthetic table","definition":"channel volume mean",
      "inputs":{"fluid":{"report":"bulk","unit":"K","selection":"channel volume mean"}}
    },
    "f": {
      "formula":"darcy_pressure","unit":"1","reference":0.2,
      "source":"synthetic table","definition":"scale_per_Pa * (inlet - outlet)",
      "scale_per_Pa":0.00002, "scale_source":"synthetic 2 Dh / (rho U^2 L)",
      "inputs":{
        "inlet":{"report":"p1","unit":"Pa","selection":"inlet area mean static pressure"},
        "outlet":{"report":"p2","unit":"Pa","selection":"outlet area mean static pressure"}
      }
    }
  }
}
```

These fixed reductions require positive physical scales and differences. Use them only where the paper supports those definitions and all scale inputs stay constant across the authorized trials. A change in velocity, properties, effective area or hydraulic diameter that changes the scale requires a separately validated route. Never infer coefficients from reference values. For direct quantities use the existing key, unit, definition, source and reference fields. Unknown formulas and missing reports fail preflight. No expressions are executed.

## Workflow

Run `python scripts/case_flow.py new TASK` without the execution flag. The ordinary workflow resolves the binding, verifies identity, asset, declared reports, metric definitions and units, and writes a content-addressed sibling. Inspect effective_task and all outstanding readiness issues. A preflight exit code alone is insufficient. For standalone compilation use `python -m server.score_binding TASK` from the repository root. Neither invocation authorizes a solve. Keep the original binding, task and prepared case together.

Use the final effective task for the normal policy compilation, signed review, enrollment and authorized execution. If policy compilation creates another task, review and enroll that final file. The original task and existing ledgers remain intact. A score file cannot confer revision authorization. Existing snapshots cannot be retrofitted.

File-bound scores check the baseline identity, original asset, solver version and reader PID. A revision must carry the same frozen scope, the original parent, and the current authorized input digest. The three routes above require confirmed convergence and an unchanged zero-iteration reopen. Native integrity checks and declared diagnostic findings remain in force. A missing or ambiguous report yields MISSING. Each nonzero reference uses strict relative error below 15 percent. Eligible out-of-tolerance cases continue via the existing response policy with unchanged metrics and original deadline. Missing approvals, evidence or feasible trials still require diagnosis. No solver or host changes are required for report renaming.

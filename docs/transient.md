# Transient runs under the ordinary case clock

For each transient paper, extract the method and numerical study before authoring the model. Save the page or table, tested steps, adopted step and its meaning, output times, initial and maximum steps, integration formula and order, coupling, nonlinear method/damping/iterations, relative and absolute tolerances, mesh counts, quality distribution and locations. Record unknowns as null. Keep the author's choice separate from the implemented setting. A paper step without a stated mode does not establish a fixed step. Explain any software translation. Compare prior successful cases by physical regime, units, version, geometry, mesh, BCs and solver settings. A shorter run only supports its observed window.

## Opt-in COMSOL worker

Set analysis_type to transient in the science task. Include the following transient object in the selected ordinary COMSOL plan before building. Use the normal task, enrollment, case_flow and revision routes. This synthetic example illustrates field names only.

    {
      "method": "bdf", "mode": "maximum", "internal_s": 0.2,
      "output_s": 2, "target_s": 60, "checkpoint_s": 10,
      "wall_checkpoint_s": 300, "resume_from_point": false,
      "context": "same geometry, mesh, boundary conditions and material revision A",
      "mapping": "Author reports an upper bound. Use adaptive BDF with that bound.",
      "physics": ["phase_change", "natural_convection", "cht"],
      "paper": {
        "source": "Synthetic sensitivity table", "chosen_s": 0.2,
        "tested_s": [0.1, 0.2, 0.4], "initial_s": null, "maximum_s": 0.2,
        "output_s": null, "method": "BDF", "coupling": null,
        "nonlinear": null, "tolerances": null, "mesh": null
      }
    }

Use a case-specific context fingerprint, identical only for comparable cases. The report lists time_history from matching sealed local ledgers with matching MPH digests. Select a compatible receipt with reuse_sha256 to reuse the documented mode and step. Other machines or older unsealed runs require original evidence and explicit mapping. Never use a prior field as an independent result. The paper takes priority. Explain a changed step in deviation. Additional axes are transient_flow, steady_flow and two_phase.

This implementation covers one zero-based, uniform-output, seconds-based COMSOL BDF time sequence. Align target and checkpoint intervals with output. For mode manual also align with the internal step. The reviewed recipe owns all other settings. Do not map generalized alpha, parametric sweeps, simultaneous studies, or a Fluent transient onto this worker. Existing steady plans do not opt in. An absent analysis_type cannot detect a misclassified paper.

## During and after a run

Inspect the worker's transient.jsonl and point-N.json next to progress.log. Rates are physical seconds per wall second. ETA is a local linear extrapolation. Unknown rejected counts stay null. Tfail and NLfail alone do not establish a rejection fraction. A shrinking-step alert is diagnostic, never a universal pass criterion. Look for poor elements near phase fronts and interfaces. Verify scales, buoyancy, continuity and time discretization before changing physical assumptions.

Every segment boundary saves a distinct MPH, loads a copy and compares the time grid and final solution vector. The optional wall cadence is a forecast based on measured throughput. On budget risk or repeated shrinkage, request the next output boundary. No asynchronous save is attempted during a blocking native call. A stall in the first segment can still leave no point. Choose the first interval conservatively. The worker adjusts checkpoint spacing only. No hidden change to solver physics, damping, mesh or time-step acceptance is permitted.

By default continue the live sequence. With resume_from_point true, continue the verified in-Job copy and check the previous boundary vector after continuation. Never accept a filename from another Job. A discontinuity, missing time window or failed readback leaves only diagnostic evidence. Independent final reopens remain required by the existing execution route. No cross-process restart, budget reset or new approval is implied. Use DIAGNOSE and last_partial for incomplete runs. Only a verified complete window can feed ordinary scoring and continuous physical optimization.

The native branch requires fixture testing on the target solver version before production use. Compilation and synthetic pipe tests do not verify solver continuation or native log format.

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

Every segment boundary saves a distinct MPH, loads a copy and compares the time grid and final solution vector. The optional wall cadence is a forecast based on measured throughput. On budget risk or repeated shrinkage, request the next output boundary. No asynchronous save is attempted during a blocking native call. A stall in the first segment can still leave no point. Choose the first interval conservatively. Only explicit correction envelopes permit a step-cap trial. No change to physical parameters, damping or mesh is inferred.

The worker restarts BDF from the previous solution vector at its physical time. It copies the solution, binds the last state as initial values, checks the new segment start and concatenates the solutions. A duplicate boundary is removed only after checking the two vectors. With resume_from_point true the next segment uses the verified MPH copy in the same Job. This transfers the field, not the BDF multistep history. Never accept a filename from another Job. A discontinuity, missing time window or failed readback leaves only diagnostic evidence. Independent final reopens remain required by the existing execution route. No cross-process restart, budget reset or new approval is implied. Use DIAGNOSE and last_partial for incomplete runs. Only a verified complete window can feed ordinary scoring and continuous physical optimization.

## Numerical controls

Use mode auto with internal_s null for the automatic BDF ceiling. Optional strict=true forces landing at output times. An observed maximum is not an explicit ceiling. initial_s and order select the initial step and maximum BDF order. Set restart_consistent only with a documented restart_basis. The default keeps the solver setting. Never apply the differential-only example's off setting to a DAE by analogy. The boundary check uses 64 floating-point spacings at the larger of unity and each component magnitude. The archived vector is checked exactly against the reopened copy. This route assumes a fixed real-valued system with one time sequence. Avoid arbitrary restarts for history-dependent or constrained systems.

The separate server/numerical.py controller has no solver launch capability. A maximum-mode case may add a correction object with min_s, tfail and basis. At a verified segment boundary it may halve the cap within that envelope if native Tfail reaches the case threshold and the pessimistic forecast fits the remaining budget. It keeps a trial only if failures per physical second decrease and the forecast fits. Otherwise it restores the previous cap for subsequent segments and excludes the rejected setting. This does not undo integrated time or change the paper metric. Noncomparable regimes require scientific review. No log, manual mode or absent envelope means no automatic cap trial.

## Portable numerical evidence

On the source, take a receipt hash from time_history in the workflow report. The source model stays local. Transfer the resulting JSON with its separately recorded packet digest. On the destination, leave only the settings to be filled absent. Use a fresh output path.

    python scripts/numerical_profile.py PLAN PROFILE --export-receipt RECEIPT_SHA256
    python scripts/numerical_profile.py DRAFT CANDIDATE --import-profile PROFILE --expected PACKET_SHA256

The import creates a candidate plan before ordinary selection. It checks paper, solver version, physics, context and explicit target settings. A packet digest checks integrity, not authorship. Use a trusted source. Only BDF setup is transferable. Do not import paths, execution authority, scores, solver fields or deadlines. Older raw logs are evidence for manual mapping only.

## Native scope

COMSOL 6.4 on Windows ran a scalar diffusion-decay test with uniform initial value 1, zero flux and unit decay. Five 2 s segments produced eleven outputs through 10 s. The native cap changed from 0.16 to 0.08 s after a time failure and reverted to 0.16 s when the failure rate did not improve. The final mean was 4.539780764861199e-5 versus exp(-10), also read from the reopened MPH. A separate strict second-order test used automatic maximum step selection. These tests do not validate a multiphysics DAE, an older solver or a second machine. Validate resource usage before enabling frequent checkpoints on large models.

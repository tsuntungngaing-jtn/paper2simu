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

The default path covers one zero-based, uniform-output, seconds-based COMSOL BDF time sequence. Align target and checkpoint intervals with output. For mode manual also align with the internal step. The reviewed recipe owns all other settings. Do not map generalized alpha, parametric sweeps, simultaneous studies, or a Fluent transient onto this worker. Existing steady plans do not opt in. An absent analysis_type cannot detect a misclassified paper.

## During and after a run

Inspect the worker's transient.jsonl and point-N.json next to progress.log. Rates are physical seconds per wall second. ETA is a local linear extrapolation. Unknown rejected counts stay null. Tfail and NLfail alone do not establish a rejection fraction. A shrinking-step alert is diagnostic, never a universal pass criterion. Look for poor elements near phase fronts and interfaces. Verify scales, buoyancy, continuity and time discretization before changing physical assumptions.

Every segment boundary saves a distinct MPH, loads a copy and compares the time grid and final solution vector. The optional wall cadence is a forecast based on measured throughput. On budget risk or repeated shrinkage, request the next output boundary. No asynchronous save is attempted during a blocking native call. A stall in the first segment can still leave no point. Choose the first interval conservatively. Only explicit correction envelopes permit a step-cap trial. No change to physical parameters, damping or mesh is inferred.

The worker restarts BDF from the previous solution vector at its physical time. It copies the solution, binds the last state as initial values, checks the new segment start and concatenates the solutions. A duplicate boundary is removed only after checking the two vectors. With resume_from_point true the next segment uses the verified MPH copy in the same Job. This transfers the field, not the BDF multistep history. For this same-Job option never accept a filename from another Job. The separate phase input described below carries its own provenance checks. A discontinuity, missing time window or failed readback leaves only diagnostic evidence. Independent final reopens remain required by the existing execution route. No cross-process restart, budget reset or new approval is implied. Use DIAGNOSE and last_partial for incomplete runs. Only a verified complete window can feed ordinary scoring and continuous physical optimization.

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

## In-segment numerical recovery

Use the normal COMSOL transient plan with mode `maximum`. Opt in with one predeclared hypothesis inside `transient`. For example, a synthetic task might include

    "in_segment": {
      "collapse_s": 0.000001,
      "retry_initial_s": 0.01,
      "basis": "A previously observed startup collapse recovered with lower BDF order."
    }

Choose values from the case history and paper. A threshold above a legitimate startup step, event landing or output alignment step can cause a false trigger. Keep it below the expected smallest physical step. Do not combine this policy with cap adaptation, manual stepping or a second recovery policy.

COMSOL evaluates the named StopCondition after an accepted step. Only a partial native return with that condition in the current log can consume the declared trial. The worker clears the failed segment, retains its initial source, and tries BDF order one with the specified initial step under the same Job and deadline. A second collapse or an unconfirmed interruption leaves the last verified point intact. The trial log and point receipt distinguish numerical action from a monitor warning. Tfail and NLfail remain separate from rejection rates. This cannot interrupt a hung linear solve, an iteration with no accepted steps, a license error or a process crash. The independent Guard remains active.

## A subsequent physical phase from a local checkpoint

Use a separately authorized physical stage in its own task directory. A phase source transfers fields only. It cannot extend an expired operation or authorize a submission. Keep the paper, case, solver build, physical context and physics set fixed and identify the new operation explicitly. Use the original approved entry point. Do not copy a history packet into the field input.

For a synthetic stage spanning 10 to 30 seconds use mode `maximum`, strict BDF, internal_s 0.5, output_s 0.5, target_s 30, checkpoint_s 20 and the following object in `transient` instead of `in_segment`. Use actual file hashes. Each output window gives the absolute end and output spacing. Breaks are optional native save/reopen boundaries on that grid.

    "phase": {
      "file": "<absolute local path to the original point-N.mph>",
      "sha256": "<original point SHA-256>",
      "receipt_sha256": "<original point-N.json SHA-256>",
      "study": "std1",
      "start_s": 10,
      "outputs": [[15,0.5],[30,1]],
      "breaks_s": [15],
      "continuous_fields": {"comp1.T": 0.01},
      "maxsegiter": 30,
      "collapse_s": 0.000001,
      "retry_initial_s": 0.01,
      "basis": "Describe the original settings, actual failure evidence and falsifier."
    }

The input must be an original ledger-linked point under a completed or timed-out, fully stopped local run or revision. A timeout remains a timeout. Retain the original terminal receipt, paper and input bindings. The worker holds a deny-write lock, rehashes the original, loads a copy and verifies the source study endpoint. The new recipe receives this populated model. Its build method applies only the declared phase changes and creates an empty transient study with a fresh tag. Never run the source study. Set maxsegiter to zero to preserve default solver coupling. A positive value requires a single segregated node. Automatic BDF sequences for subsequent breaks use the same physics and previous study's last field. No remeshing or mapping between different DOF spaces is supported.

Declare differential fields and absolute continuity tolerances in their native units before execution. Exclude algebraic variables that must reproject. Verify case-specific observables on both sides of a transition. An optional recipe callback registered with `NativeComsol.observer = NativeRecipe::inspect` receives the reopened model, one-based segment number and output directory. It may export read-only diagnostics. The final recipe must gather all relevant time windows, remove duplicate endpoints only after checking continuity, and report the original physical times. The first study uses the recipe tag, later studies use p2sPhase2, p2sPhase3 and so on. Keep adequate disk and wall budget for MPH writes, hashing, result generation and final reopen. A verified checkpoint can exist without a successful final delivery.

### Native regression evidence and limits

An isolated Windows COMSOL 6.4 scalar PDE fixture used a deliberately high numerical floor to exercise recovery. A separate new phase loaded its verified endpoint at 1 s. The two output windows ended at 1.4 and 2 s. Both triggered the named condition, retried from the stage source and reached their targets in a single release. The final saved model reopened, the last study showed four output times, and both seams checked 667 field entries. The stop threshold and test equation are synthetic. This does not establish numerical accuracy for arbitrary models. Test each recipe with its actual field names, mesh, tolerances and material laws.

The native condition runs at accepted steps. The Python monitor records the solver counters as diagnostics. A lower order trial can still fail. No logic here authorizes a change in physical inputs, a second submission on the same receipt or an extension of an operation deadline. The standard save and final result checks can outlast a long computation. Keep the separate checkpoint records even if delivery times out.

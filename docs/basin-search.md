# Budgeted basin search

## Activation and scope

Use `autonomy.trial_policy = "basin-v1"` when authoring a new ordinary task with existing same-case optimization authority. Confirm the compiled `improvement.trial_policy` before the first submission. Existing explicit settings win. Use the usual workflow, original plan, source, revision authority, budget and shutdown evidence described in [response-v1](response-policy.md). Never relabel an old submission. No change to native authorization, commercial connectors, protected cases or eligibility for acceptance.

The selector runs only after source recovery and higher-priority implementation controls. It needs comparable scored checkpoints and bounded assumption fields. It supports up to six real axes and the existing four material profiles. Other discrete model choices require separate evidence and routing. Inputs absent from the bounds stay fixed. Inspect conflicting definitions, reversed structural trends and suspect fields before interpreting a numerical minimum. New entries in the decision record include planning_budget and response_policy. A later reviewed agent proposal may differ from the initial recommendation. Always check the actual point and method.

## Planning

1. Use finished job durations including failures, from start to finish or from first submission for the baseline. Forecast one job by the greater of the observed maximum and 115% of the last three jobs' mean (use available history). Subtract the original reserve and limit by remaining revisions. The estimate cannot guarantee completion. Existing time and independent stop checks still apply.
2. Freeze the decision-time remainder per contract and attempt prefix for replay. After interruption a previously planned point keeps its original allocation estimate. The live remaining-time check can still stop the job. No new clock or authorization is created.
3. Compare signed residuals in frozen tolerance units. Explore with deterministic Halton candidates and maximum separation. With one real dimension and a usable sign change prefer interpolation or bisection. With only one observation and few slots, probe a separated point.
4. Use an RBF Gaussian process with fixed length scale 0.32 in normalized space and a diagonal regularizer of 0.0001. Bound the fit to up to 128 observations, combining recent and promising rows. Use separate output means with shared covariance, one-hot material coordinates and a penalty for predicted loss of passing metrics. Model scores and uncertainty are selection heuristics only.
5. Generate axial and diagonal probes around up to three separated centers. Prioritize a local neighborhood with two slots or fewer. Periodically expand globally or restart after stagnation when budget permits. The center separation, spacing, cadence and uncertainty weights are engineering heuristics. A flat response can redirect to a read-only definition check. Directions may expose a descent path around a saddle but cannot certify a stationary point or guarantee global convergence.
6. Filter previously tried points including failures. Default separation is 0.1% of each prior range. When multiple nearby observations show variation, allow 0.001% within a local radius of 5%. Respect the larger explicit per-axis resolution, in the physical unit. A candidate must be distinguishable on at least one axis. Keep the original per-metric evaluation, loss protection, real checkpoint and reopen requirements. Never count surrogate results as simulations.

## Reproducible offline checks

Run from the repository root. The first two commands require local read-only archives that are excluded from the PR.

- `python -m benchmarks.replay_024 RUN21` reads the archived improvement log and SQLite ledger. It checks 39 asset bindings, filters repeated coordinates to the first attempt, and compares the same 34-point catalogue under equal native-time caps. The selector sees the coordinates, not their scores or costs before selection. Candidate availability leaks the old optimizer's sampling preferences. Historical order and random order are finite-pool controls. These cannot evaluate arbitrary new points or reproduce historical human and setup delays. The data helped tune spacing and are not independent validation.
- `python -m benchmarks.basin_costs RUN21 PC10_OUTPUTS` compares duration estimates within case, including failed attempts. CSV schemas are archive-specific. Time coverage does not measure simulation accuracy.
- `python -m benchmarks.basin_toys` compares the ordinary response-v1 and basin-v1 proposal functions under identical synthetic objectives, nine starts each and sixteen total evaluations including baseline. Toy success requires a normalized loss below 1.
- Run pytest on test_basin_search, test_adaptive_repair, test_response_policy, test_campaign, test_improve_case, test_science_workflow, test_pareto21 and test_study_loop. Synthetic workers only.

## Research context

The implementation uses ideas from [TuRBO](https://arxiv.org/abs/1910.01739), [cost-constrained BO](https://proceedings.mlr.press/v161/lee21a.html), and [zeroth-order saddle escape](https://proceedings.mlr.press/v202/ren23b.html). Further study includes [LAGO](https://arxiv.org/abs/2603.02970) and [best-arm selection for multimodal functions](https://arxiv.org/abs/2605.31050). These papers motivate design choices. The code does not implement their full algorithms or inherit their guarantees.

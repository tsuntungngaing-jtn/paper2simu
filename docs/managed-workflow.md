# Host-enrolled ordinary workflows

Use this optional Windows stdio service when the host requires an approved MCP route. Keep existing native routes, site assignments, approval rules and solver environments. Each service owns one reviewed case. Enrollment is data, never a shell command or a new source of scientific authority. Check the installed Skill and MCP revisions separately.

## Before release

1. Use the ordinary campaign to prepare the task and plan. For authorized optimization confirm the **compiled** task has `revision.authorized=true`, its reason, `revision.stop_receipt`, and `improvement.trial_policy=response-v1`. Check the original metric scope, units and source, permitted changes, bounds, hypothesis, falsifier and budget. Do not retrofit an old snapshot or grant missing permissions.
2. Complete the normal built-input checkpoint. Keep R4 on when required. Resolve independent review and signed BUILD before enrollment. Keep each case in its own directory. Do not enroll strict or coordinated operations.
3. From the reviewed checkout, use the host interpreter to prepare a proposed JSON file **outside** the task directory. Use only the printed digest from a successful command. Review the file, dependencies, recipe, solver installation, account, original ledger and service code before host registration. Keep profiles local.

```text
python -m server.managed_workflow TASK_JSON NEW_PROFILE
python -m server.managed_workflow MEMBER_TASK NEW_PROFILE --peer OTHER_MEMBER_TASK
python -m server.managed_workflow TASK_JSON NEW_PROFILE --original PRIOR_S09_PROFILE
```

Choose one form per profile. The last form requires the exact prior profile, original artifact roots and a matching sealed parent. It can only resume. An older S09-only registration cannot authorize this service. Obtain host approval for the continuation. Preserve the same operator, solver, parent and absolute clock. Missing or ambiguous ledger evidence requires reconciliation.

Add `--drill` only when a disposable independent stop test is authorized on the original route and needed. The standard path is `stop-drill/stop.json`. A clean parent exit of 0 never substitutes for observed stop exit 124. A different missing receipt path requires review. R4 requires separate signatures for SOLVE, STOP_DRILL and REVISION as applicable.

## Register and operate

Use the host's approved stdio registration with the reviewed Python interpreter, MCP SDK and absolute script path to `scripts/managed_stdio.py`. Bind `P2S_ENROLLMENT` to the absolute profile path and `P2S_ENROLLMENT_SHA256` to its reviewed SHA-256. Retain the existing R4 and solver environment. No caller-supplied command, path, trial input or clock is accepted.

Call `workflow_run(operation_id, enrollment_sha256)` using the exact profile values. Poll `workflow_status` with the same arguments. QUEUED_ONLY and IN_PROGRESS describe the service. NO_LOCAL_REQUEST is an empty process cache. Check the ledger before acting. After a missing signature is supplied, repeat workflow_run on HOLD_APPROVAL. On HOLD_RECONCILE inspect the underlying records. Never delete the ledger or restart a baseline to recover. Reopening the service with the same enrollment revalidates history. The ordinary improvement engine selects or requests evidence for a trial, checks remaining budget, submits through the existing revision transaction, reopens saved results and retains or rejects the change. Preserve the history and best valid result. A conditional fit remains calibration.

## Stopping work

Use only the original four-hour clock per case, beginning at first actual submission. Research, proposals and independent review share that deadline after submission. Before submission they have no separate research countdown. Runtime estimates inform trial selection. They do not create additional case deadlines. Keep the independent safety guard and disposable stop test.

End owned work when the conversation ends. Closing the dedicated stdio transport signals the service to stop its owned work and reject new requests. A persistent shared server cannot infer a chat ending from silence or a status poll. The host must deliver the shutdown signal. Do not arrange unattended continuation.

## Clock continuity

An approved `workflow_run` request automatically reconciles the enrolled task. Polling cannot launch work. After a Windows restart the host must be available and invoke the same approved request. The service installs no startup hook and makes no changes to host permissions.

For ordinary managed COMSOL, the service checks the sealed baseline and every revision, Job closure and guard receipts, independent JVM readback, solver route, operator, pinned inputs and original clock. An incomplete release or a job spanning kernel startup requires reconciliation. Only a previously closed parent can be resumed. This includes eligible original S09 profiles via the resume-only registration described above. The service never resubmits the baseline.

- Within one boot both original deadlines still apply. Across boots the original absolute deadline remains first submission plus four hours, including downtime. The old monotonic reading stays in the parent ledger. A new boot-specific record limits the current monotonic budget to the earlier of the UTC remainder and the conservative remainder estimated from kernel startup plus system uptime. Repeated requests reuse that ceiling. Missing or inconsistent evidence holds work. An expired budget cannot be renewed.
- The original task must permit a viable trial, response-v1 and the standard stop path. An approved `--drill` enrollment is required. The independent stop test runs in a separate boot-specific directory. The worker must demonstrate advancing steps, an observed guard cutoff, exit 124 and no remaining members. Recheck the protected drill evidence before releasing a revision. Old drill receipts and interrupted drills cannot authorize the new boot. R4 signatures bind the recovery clock and revision approval also binds the drill digest.
- The service returns `clock=RECONCILED_AFTER_BOOT` for a reconciled review. Inspect the resulting scientific state and new submission count. No parameter authorization, geometry assumption or pressure definition is added by reconciling the clock. Fluent keeps its existing cross-boot hold.

## Paired Fluent results

Use the exact two-member example in `tests/test_paired_nu.py` and signed flow in `tests/test_pair_r4.py`. Both tasks must freeze the same contract and separate reviewed setup exports before submission. R4 checks each role, native selections and source. Prepare both profiles with reciprocal peers. Each authorized request runs only its own member. The second successful member evaluates the pair. A missing peer stays PAIR_PENDING. Recheck read-only with `python -m server.paired_nu H0_TASK SMOOTH_TASK`.

The implemented definition covers Fig16a at U=1 m/s and Re=129.75. Compute each Nu with its own one-sided contact area, using heated-area mean Tw and fluid-volume mean Tf. Compare H0/smooth with 0.93 and require strict relative error below 15%. PAIR_SCORED reports a measurement. Inspect metric_status. It does not grant a cross-geometry revision or resolve pressure definitions. Other paper definitions require validated measurement support.

## Rollback

Wait for supervised work to settle. Disable this service registration and restore the prior approved host configuration. Preserve the ledger, frozen inputs, original clocks, signatures and readbacks. Do not transfer a managed revision to an unregistered worker.

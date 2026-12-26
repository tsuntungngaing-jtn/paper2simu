# Host-enrolled ordinary workflows

Use this optional Windows stdio service when the host requires an approved MCP route. Keep existing native routes, site assignments, approval rules and solver environments. Each service owns one reviewed case. Enrollment is data, never a shell command or a new source of scientific authority. Check the installed Skill and MCP revisions separately.

## Interrupted revisions

From the isolated reviewed checkout on the enrolled host, supply every host-approved profile
and its independently reviewed digest. Preserve the original order in fyp.json. Example for five cases

```text
python scripts/managed_queue.py --status-only --profile P300 H300 --profile P100 H100 --profile P500 H500 --profile P800 H800 --profile P1000 H1000
```

This calls only workflow_status through scripts/managed_stdio.py. Check head, cases, observation,
reconciliation, deadline_ns and case_complete. Exit 3 indicates a hold. Other errors also block execution.
An unsubmitted future case should have no new deadline. Status never constitutes approval.
In a separate host-approved session, the same profile pairs without --status-only drive workflow_run
serially. Do not use --once for inspection. It can submit.

| Evidence | Decision |
|---|---|
| Verified supervisor and matching recorded worker during preparation | Observe the original request |
| Bound active release and original boot/clock | Observe the running Job |
| Missing supervisor, PID mismatch, changed boot, unbound release or missing terminal | HOLD_RECONCILE. Recover original owner, Job and receipt evidence |
| PREPARING and a conflicting release or terminal | Preserve both, investigate ordering or stale ledgers, never retry |
| Expired managed COMSOL revision with the new durable NOT_STARTED marker, absent supervisor and verified parent | workflow_run can journal EXPIRED_UNMET after full FYP checks. Preserve the original child and pin its digest separately |
| CREATE_INTENT, unknown constructor outcome, legacy PREPARING or any observed child PID | No pre-create exemption. Missing release files alone cannot establish non-release |
| Verified original closure or validated deadline termination with zero residue | Follow the normal score and expiry checks |

The revision writer commits CREATE_INTENT before entering the Job constructor. The worker waits
for release.json. The supervisor commits SUBMITTED before publishing that file. A reservation can
therefore outlive its publisher. Never count it as independently observed solver execution.
The stdio disconnect drains accepted work. An abrupt process loss can prevent final persistence.
Guard termination requests alone do not certify exit or independent reopen.
Copied receipts support diagnosis only. Inspect a standalone consistent export via
`python -m server.clinic_reconcile DB_COPY REVISION_FOLDER_COPY --identity PAPER CASE --operation OP --revision INPUT_SHA256`.
Never substitute copied evidence for a production owner.

For a new approved series set improvement.series_review to true with response-v1,
physics-discovery-v1 and until_deadline. Keep the original grant, fixed_fields, source and
stop-drill requirements. The agent receives earlier completed case observations for diagnosis,
including failed points when available. Verify comparable definitions before interpreting trends.
For friction, compare four stations, extension losses, pressure type and weighting, geometry,
hydraulic diameter, reference velocity, length, Re and flow regime. Preserve Darcy versus Fanning.
Only supported native fields can be changed. Empty trials request read-only evidence review.
No automatic new authority, additional time or post-expiry run is granted. Inspect conditional_cases
and direct_reproduction_pass separately from scientific_pass and workflow_complete.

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

Call `workflow_run(operation_id, enrollment_sha256)` using the exact profile values. Poll `workflow_status` with the same arguments. QUEUED_ONLY and IN_PROGRESS describe the service. NO_MANAGED_REQUEST means no managed receipt was observed here. With existing rows, reconcile the enrolled operation. Check the ledger before acting. After a missing signature is supplied, repeat workflow_run on HOLD_APPROVAL. On HOLD_RECONCILE inspect the underlying records. Never delete the ledger or restart a baseline to recover. Reopening the service with the same enrollment revalidates history. The ordinary improvement engine selects or requests evidence for a trial, checks remaining budget, submits through the existing revision transaction, reopens saved results and retains or rejects the change. Preserve the history and best valid result. A conditional fit remains calibration.

## Stopping work

Use only the original four-hour clock per case, beginning at first actual submission. Research, proposals and independent review share that deadline after submission. Before submission they have no separate research countdown. Runtime estimates inform trial selection. They do not create additional case deadlines. Keep the independent safety guard and disposable stop test.

End owned work when the conversation ends. Graceful shutdown of the dedicated stdio transport signals the service to stop its owned work and reject new requests. A persistent shared server cannot infer a chat ending from silence or a status poll. The host must deliver the shutdown signal. Do not arrange unattended continuation.

## Clock continuity

An approved `workflow_run` request automatically reconciles the enrolled task. Polling cannot launch work. After a Windows restart the host must be available and invoke the same approved request. The service installs no startup hook and makes no changes to host permissions.

For ordinary managed COMSOL, the service checks the sealed baseline and every revision, Job closure and guard receipts, independent JVM readback, solver route, operator, pinned inputs and original clock. An incomplete release or a job spanning kernel startup requires reconciliation. Only a previously closed parent can be resumed. This includes eligible original S09 profiles via the resume-only registration described above. The service never resubmits the baseline.

- Within one boot both original deadlines still apply. Across boots the original absolute deadline remains first submission plus four hours, including downtime. The old monotonic reading stays in the parent ledger. A new boot-specific record limits the current monotonic budget to the earlier of the UTC remainder and the conservative remainder estimated from kernel startup plus system uptime. Repeated requests reuse that ceiling. Missing or inconsistent evidence holds work. An expired budget cannot be renewed.
- The original task must permit a viable trial, response-v1 and the standard stop path. An approved `--drill` enrollment is required. The independent stop test runs in a separate boot-specific directory. The worker must demonstrate advancing steps, an observed guard cutoff, exit 124 and no remaining members. Recheck the protected drill evidence before releasing a revision. Old drill receipts and interrupted drills cannot authorize the new boot. R4 signatures bind the recovery clock and revision approval also binds the drill digest.
- The service returns `clock=RECONCILED_AFTER_BOOT` for a reconciled review. Inspect the resulting scientific state and new submission count. No parameter authorization, geometry assumption or pressure definition is added by reconciling the clock. Fluent keeps its existing cross-boot hold.

## Paired Fluent results

Use the exact two-member example in `tests/test_paired_nu.py` and signed flow in `tests/test_pair_r4.py`. Both tasks must freeze the same contract and separate reviewed setup exports before submission. R4 checks each role, native selections and source. Prepare both profiles with reciprocal peers. Each authorized request runs only its own member. The second successful member evaluates the pair. A missing peer stays PAIR_PENDING. Recheck read-only with `python -m server.paired_nu H0_TASK SMOOTH_TASK`.

The implemented definition covers Fig16a at U=1 m/s and Re=129.75. Compute each Nu with its own one-sided contact area, using heated-area mean Tw and fluid-volume mean Tf. Compare H0/smooth with 0.93 and require strict relative error below 15%. PAIR_SCORED reports a measurement. Inspect metric_status. It does not grant a cross-geometry revision or resolve pressure definitions. Other paper definitions require validated measurement support.

## Explicit stop and loss of the supervising process

Default registrations retain the two original tools. A trusted host may opt into a third tool with `P2S_SCOPED_STOP=1` at registration. Restrict access to the authorized caller. The accepted `workflow_run` reply carries a fresh bearer capability. Keep it private and exclude tool payloads from shared logs. On explicit user instruction or a trusted host action call `workflow_stop(operation_id, enrollment_sha256, stop_token)` on that same service. A status poll cannot recover the token. No PID, command, path or purported archive event is accepted. Poll `workflow_status` after STOP_REQUESTED. Cancellation takes effect at managed checkpoints. OPERATION_STOPPED requires the current interrupted Job, terminal digest and zero active members. STOPPED_BEFORE_RUN precedes execution. Reconcile uncertain outcomes without replay.

The stdio server does not receive authenticated desktop thread lifecycle notifications. A trusted host would need to bind the originating thread to the accepted request and deliver the stop before tearing down transport. Ordinary turn completion, interruption and idle time provide no such authority. No session timer is used.

If the supervisor dies while the independent guard survives, the guard terminates only its inherited Job and records a separate empty observation. Run `python -m server.clinic_reconcile ROW_COPY RUN_FOLDER_COPY` on trusted copies. OWNER_LOST_JOB_EMPTY describes process cleanup only and retains a non-success exit. It cannot establish an archive, scientific completion or permission to retry. If the host kills both processes, missing evidence remains unresolved. Exit code 1 alone proves no cleanup. Unmanaged launches are outside this interface.

## Rollback

Wait for supervised work to settle. Disable this service registration and restore the prior approved host configuration. Preserve the ledger, frozen inputs, original clocks, signatures and readbacks. Do not transfer a managed revision to an unregistered worker.

## Trusted app-server clients

An embedding client that owns both the original Codex app-server notification
stream and the specific managed request can use server.host_archive.bind_archive.
Pass its private subscription function, the originating thread ID, operation ID,
enrollment digest, original accepted response and a function that calls workflow_stop
on the same service and returns its decoded result. Retain the unsubscribe handle
and detach at terminal status. Keep the service alive through cleanup and poll
workflow_status for confirmed termination. A stop request alone proves no cleanup.

Only connect the authenticated app-server stream. Never expose the callback to
tool arguments, transcript text, arbitrary input or a shared event bus. The
binding filters thread/archived and thread/deleted by exact thread ID. SessionEnd
can also occur on idle cleanup. Turn completion, cancellation, transport exit
and inactivity cannot establish an explicit archive. The ordinary case preflight
has no Desktop lifecycle condition. A stock stdio server cannot subscribe to
the original Desktop client by itself. A separate server instance cannot observe
another client's archive. Do not advertise automatic Desktop stop without a
verified host integration. The scoped manual workflow_stop route remains available
for an enrolled request with its original capability.

On Windows with the Codex CLI installed, set P2S_TEST_LOCAL_ARCHIVE=1 for
tests/test_managed_workflow.py::test_loop[archive]. This optional integration
uses two temporary threads in a private app-server home, no model turns, a real
Windows Job, synthetic children and an in-process MCP SDK call.

## Uncertain paired ledger

From a consistent standalone ledger export and its corresponding copied Job
folder, run the following read-only check. Add --revision INPUT_SHA256 only
for a specific revision. Supply the original operation ID.

    python -m server.clinic_reconcile COPY_DB COPY_FOLDER --identity PAPER CASE --operation OP

The operation check binds the unique original case, revision parent, Job and
absolute deadline. Missing processes or elapsed time cannot establish a terminal
state. Review the independent guard, terminal, saved data and reopen evidence.
Never edit the ledger or use this report to authorize another submission.

## Direct native history

When the original run used direct Java, use the host's existing evidence instead of probing a nonexistent migration database. Keep the profile and new receipt together outside the evidence directory. Run the following command on the original host with the reviewed profile hash.

```text
python scripts/managed_queue.py --history PROFILE.json SHA256 REVIEW.json
```

This mode routes workflow_run and workflow_status through a separate analysis-only MCP service. It cannot dispatch a vendor process. The history identifier is derived from the profile hash and never used as a solver operation. Source scripts are hashed as data. No historical file or registration is edited. A repeated request verifies the same evidence and receipt. Changed evidence, missing phases, residue or a changed clock require reconciliation. Keep earlier snapshots when updating evidence.

The direct-java-history-v1 JSON profile contains host, paper, absolute root, index CSV filename, reference filename, sources (filename to SHA-256), optional launch_sources, cases (one entry per exact CSV id), and clocks (case_id to original path and sha256). Each case has case_id, ordered journals and readback. Each journal alternates time/pid/deadline/mode/cmd with time/exit/active. The .clock in the model directory's parent records original epoch seconds. The exact deadline is shared by every trial of that case. Keep all retries. See tests/test_native_history.py for an executable minimal fixture.

* For kind outer-port, use id, path, sha256, pid, read_pid, Q and ref columns with a JSON reference map. Supply solve_log and any failed_readbacks in order when available. The adapter checks external sensible heat and records internal section diagnostics separately.
* For kind parallel-plate, use id, model, sha256, pid, exit, Darcy, Nu, dp and Re columns. Include each reader_source and freeze reference_quotes and parameters (height_m, length_m, rho, mu, flux, k, Nu, Darcy) against the original record. This adapter assumes Dh=2H, line-mean pressure and velocity-weighted bulk temperature. Never substitute the alternate pressure extraction for scoring.

Optionally supply comparable_heat_sets as arrays of exact trial IDs at distinct operating points sharing one geometry and definition. The service intersects the strict open 15% bands for a common heat loss and, when available, a common fraction of heat outside the internal sections. For pressure traces with extrema, it bounds any normalized nonnegative weighting on the same two sections. An empty intersection rules out that explanation. An overlap never authorizes a correction. Scores remain frozen.

A successful analysis returns HISTORY_ANALYZED and no scientific verdict. Compare response changes with the remaining target gap. Preserve unsuccessful solves as diagnostic only. An archive cannot substantiate Job membership or sign a missing release. Use existing original enrollment and owner evidence for any still-live work. Never restart an expired operation.

### Straight-tube input

Run `python -m server.tube_input ABSOLUTE_SPEC_JSON SHA256 NEW_FOLDER` for an offline 3D water-tube mesh and velocity table. Bind frozen_csv (absolute path with a Re column), frozen_sha256, length_m, diameter_m, rho, mu, core, rings, axial and first_layer_m. Retain thermal and turbulence settings in the specification. Inspect inlet, outlet, heated and liquid zones and near-wall resolution on the authorized host. This step never checks out a license, configures a solver or claims a prepared Case. Validate vendor import, material, boundary values, wall treatment and report definitions before any release.

## First managed admission

Use the reviewed interpreter on the assigned Windows host. Run `python scripts/project_cli.py native connect` without `--open` for inventory. On a previously unmapped machine, DISCOVERED reports local candidates. Discovery grants no access and never opens a session. Existing site assignments retain their routes. An empty Fluent plugin inventory does not determine whether a COMSOL enrollment exists. Pin the selected installation in the plan. Never switch versions on a frozen case.

For an authorized new operation with no prior submission, prepare the task, plan, native input and built checkpoint in its own clean case directory as above. In the existing host-approved ordered selection JSON use these fields for each genuinely new case. Replace placeholders with the actual frozen identities and hashes.

```json
{
  "directory": "case-A", "task": "task.json", "task_sha256": "<file SHA-256>",
  "case_id": "A", "operation_id": "<unique operation>",
  "admission": "first-managed-v1", "never_submitted": true,
  "reference": {"case_id": "A", "source": "<exact reference>", "metrics_sha256": "<science_workflow.digest of metrics>"}
}
```

The selection binds absolute root, host, paper, paper_sha256, round_id, authorized, authorization_ref and selected. Confirm absence of earlier direct submissions against the original records. The local registry cannot detect work in unrelated workspaces. For audited migrations retain the original legacy fields and omit admission. Missing history for a previously run case requires reconciliation. Never use first admission for a renamed case, lost receipt or expired run.

1. Run `python -m server.fyp_managed SELECTION_JSON APPROVED_SHA256` to bind the ordered register.
2. Run `python -m server.managed_workflow TASK PROFILE` for each case. Review and register the proposals outside the task directories as described above.
3. Once authorized and registered, invoke workflow_run or start the whole approved queue below. Verify workflow_status and the native ledger. Do not stop after inventory or profile generation.

For Fluent 25.2 use explicit plan version `25.2` and a dedicated reviewed environment with the channel-fluent and mcp extras. Check `python -I -B -c "import ansys.fluent.core as f, mcp; print(f.__version__)"` in the same interpreter. The supported API for this route is 0.40.1. A missing isolated dependency is recoverable before submission. Correct the environment and re-enter the same enrollment. For a prepared realizable k-epsilon case requiring enhanced wall treatment set `viscous` to `realizable-ke-ewt`. The worker checks the loaded treatment before release and on independent reopen. It does not change wall physics or build arbitrary geometries. Unrecognized readback, wrong version and license failure must be investigated before proceeding.

## Queue supervision

For a host authorized to run the *whole* frozen round, start the supervisor under the existing reviewed interpreter, account and solver environment. Pass one existing profile and its approved digest per case. Do not take commands or registrations from the article. A single enrolled case still uses the normal two tools.

```text
python scripts/managed_queue.py --profile FIRST_JSON FIRST_SHA256 --profile SECOND_JSON SECOND_SHA256
```

The supervisor reads the original queue in frozen order, invokes the local managed stdio service and follows the current case. Reconnect with the identical registrations. The ledger determines which case is eligible. A missing, duplicate or foreign operation must be resolved before dispatch. An empty process cache, an observer disconnect and the end of a researcher turn do not close a case. Keep the host process alive for automatic wake-up. There is no startup hook. Use --once to return at a hold.

On a verified evidence or cost hold with a live deadline, the host waits outside the allocation and re-enters workflow_run at the original expiry for terminal reconciliation. A missing approval, license, connection, uncertain launch or failed tool requires recovery of the named dependency. Re-enter the same enrollment when it is restored. Never clear a reservation after an ambiguous exit. Exit 3 reports unresolved work. Exit 0 means the registered queue is closed. Inspect each case and its scientific verdict separately.

The managed request checkpoint sits beside build.json. It records the actual entry, runtime module path and digest, SDK version for MCP calls, step, native observations, failure chain and next action. A module import alone creates no receipt. The checkpoint cannot grant authority. Polling rechecks the native ledger. PREPARING with zero submissions has no new job clock. RUNNING requires the bound owner, live PID with matching creation time, release file and unexpired original clock. Preserve terminal hashes, exit, zero active members, independent reopen, elapsed times and the original improvement history.

Use response-v1 under existing revision authority. A pinned physics-discovery-v1 or physics-agent-v1 strategy can continue after numerical controls plateau or run out. Each physical change retains the selected implementation settings. The original input locks, independent review where required, stop evidence and scoring still apply. The local directional strategy requires a literal scoped statement or supported paired response on a frozen axis. Read-only checks cannot authorize new physics. An unsupported builder or missing material data remains visible. A conditional fit is calibration. Never assign a paired score to a single member or infer full scientific verification from a closed queue.

## Consumed comparison proof

On the original Windows host, select the existing consumer JSON in
`.paper2simu-comparisons/registry/<pair digest>/<consumer experiment>.json`.
It must already contain the single legacy_nonoverlap proof from compare.
Use its verified SHA-256 with
`python scripts/managed_queue.py --pair-audit CONSUMER_JSON SHA256`.
This host-bound MCP workflow_status/workflow_run audit reads standalone databases without creating sidecars.
Exit 0 reports LEGACY_NONOVERLAP_ONLY. Exit 3 reports HOLD_RECONCILE and the dependency.
Use the original authorized host account when System event access or original files are unavailable.
Do not change ownership, manufacture a receipt, infer closure from an empty process list or reset a clock.

The campaign gate rechecks the same registry, authorization, original parent, siblings, revisions,
legacy plan, release, ready, native input, transcript, recorded boot, current kernel and PID identities.
The consumer must be independently closed and empty. The expired sibling remains SUBMITTED with unknown exit.
The campaign saves a separate nonoverlap entry and never dispatches this sibling.
A changed proof stops replay. A successful scheduling audit grants no launch authority, migration,
scientific score or new comparison. An enrolled FYP round still needs its own original registrations and terminal chains.

## Frozen version comparisons

A host-authorized independent version experiment lives in its original project's
`.paper2simu-comparisons/<experiment_id>` with a task-keyed local fyp.json.
Its local selection is separate from a directory-keyed parent FYP enrollment.
Keep the exact frozen case, operation, metric digest, order, model inputs and parent Job.
A version package must match the active checkout. Never update a digest to make an
old grant look current. For an authorized new version, preserve the old package,
selection and evidence, and bind the matching package to the independently selected
unsubmitted experiment. Keep every prepared candidate bound to its parent SHA and source.
Do not relabel a completed or ambiguous experiment.

Use `python scripts/case_flow.py compare TASK` to check the original grant.
COMPARISON_READY has no clock. With execution authority, use one route:

* The case CLI uses `python scripts/case_flow.py compare TASK --execute`.
  Re-enter this same command for the original comparison. Execution verifies the frozen
  reference and selection, version archive, parent, siblings and unique asset. The first
  launch enters the native supervisor. Authorized revisions run after the pair lock releases.
* For the enrolled host use the existing reviewed build and
  `python -m server.managed_workflow TASK PROFILE` outside the experiment for PROFILE.
  Include --drill only for an already authorized stop drill. The host pins local fyp.json
  and the build. Run `python scripts/managed_queue.py --profile PROFILE SHA256` with
  this single comparison enrollment. The same workflow_run and workflow_status tools
  own subsequent recovery. Do not switch an existing Job between owners.

A previous BLOCKED_REVIEW before reservation does not start a clock. A registry without
its submitted native ledger must be reconciled. A completed comparison cannot launch again.
Inspect the journal and native terminal evidence for the original release, exit, independent
reopen, scoring and KEEP/REVERT decisions. An outstanding review, active Job or missing
evidence keeps the point pending. The next selected experiment retains its own grant.

## Personal research workstations

The host can register new ordinary FYP selections with `governance` set to `personal-v1`.
Review the selection digest and user authorization scope. Pass `--personal` when preparing
each corresponding server.managed_workflow profile and register the exact output pins.
Use the existing independent physics review, ownership, solver resource checks and hard clocks.
Ordinary progress, KEEP, REVERT and a next unsubmitted case require no incident decision.

For an expired interrupted revision, use the original host checks below. After
`--incident-review DIRECTORY`, compare the returned request_sha256 with the exact
user-authorized incident. The original host operator can invoke
`--personal-archive DIRECTORY REQUEST_SHA256 USER_DECISION_REF` with the complete profile set.
Use a nonsecret reference to the actual user decision. Only the host launches this scope.
No task field, MCP tool parameter, missing key or trust diagnostic grants that action.
Protect access to the host command as for registration. The reference is an audit label.
An existing ordinary non-R4 enrollment can migrate this one incident without changing its
profile or granting a new study. Any signed decision, strict enrollment or R4 evidence
retains the signed path. Never convert a contract requiring independent administrative approval.

Acceptance checks the current evidence again under exclusive ownership. It atomically adds
one account-protected decision alongside the original request. Windows user data protection
requires no operator-managed key or second account. It cannot defend against hostile code
running with the same user's privileges. Keep the original Windows profile and enrollment.
Later reads check the original decision, account, pinned history and files. A later boot
does not replace the observed boot. Missing or conflicting proof blocks progress.
Use `--status-only` and check ADMIN_ARCHIVED_UNMET and the next head. The raw record can
still show HOLD_RECONCILE. The archive never authorizes a retry, solver use or scientific
pass. Keep all receipts when reverting versions. Older readers must remain on hold.

## Signed incident review

Use the original host and all original --profile PATH SHA256 pairs with scripts/managed_queue.py.
Start with --status-only. For an expired managed COMSOL revision with an existing Job,
PREPARING and zero recorded submissions, use --incident-review DIRECTORY. This dedicated
workflow_reconcile service cannot launch. Preserve the complete interrupted directory.
A live or reused PID, partial Guard data, changed recipe or conflicting release evidence blocks review.
Require the matching inherited Guard termination and zero-member receipt or an independently
verified later Windows kernel start after expiry with corroborating uptime. Never force a restart.

For signed disposition the host administrator must explicitly delegate IncidentReviewerSID to the distinct ClinicC2
ReviewerSID in the same machine trust key. The executor cannot sign. Have that reviewer verify
the original evidence, scope, missing facts and resource proof locally. Sign the clinic_approval
canonical {request, expires_ns} bytes with the delegated Ed25519 key. Store request, expires_ns
and hex signature in approval-<same stem>.json beside the request under .fyp-incidents/DIRECTORY.
Use --incident-accept DIRECTORY with the identical profile set. Preserve accepted records.
Recheck --status-only. Only ADMIN_ARCHIVED_UNMET with the verified next head permits normal
queue operation under existing grants. Original status remains visible. Changed evidence or stale
authority blocks advancement. Renew review if required. Never edit the old journal, infer release,
reuse the clock or submit a replacement. Missing phase observations remain unknown.

Repeat --incident-review to check trust and the expected approval filename without accepting.
REVIEW_REQUIRED can coexist with HOLD_TRUST. On the original host the 64-bit HKLM key
SOFTWARE\Paper2Simu\ClinicC2 must be administrator-controlled. Use REG_SZ PublicKeyHex
(the independent reviewer's raw 32-byte Ed25519 public key as 64 hex digits), ReviewerSID,
ExecutorSID and IncidentReviewerSID. Resolve identities locally. Never copy machine-local
identities from another host. CONFIGURED checks the executor and delegation only.
PRESENT_UNVERIFIED still requires --incident-accept. Use approval_file exactly as returned.
request_sha256 hashes the canonical request bytes. The filename stem hashes an indented
serialization. Neither value replaces the signed request.

license_sources reports only inherited variable names and default license/license.dat presence.
It does not identify the effective license or check out a seat. Confirm the installation and
license mode with its administrator. For a served configuration use the installed pinned
license/win64/lmutil.exe with lmstat -a -c and the actual approved server target.
Never select the first .dat. FlexNet -13 means the queried file lacks SERVER lines.
For an unserved license omit lmstat. Confirm the local entitlement through vendor records
and retain the actual authorized worker's checkout result or first vendor error.
No probe grants resource admission or substitutes for the host mutex.

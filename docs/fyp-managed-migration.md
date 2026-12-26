# Original-host audit and a new enrolled Java round

This route accepts standalone COMSOL Java ledgers from one host. It does not import results, grant submission permission or repair old data. Use the same approved workspace for every new round. Never copy a ledger to another host for admission. Keep the operator, approved MCP interpreter and solver environment. Check the checkout and running MCP revision separately.

## Read-only audit

From the isolated checkout run `python -B -m server.fyp_legacy ABSOLUTE_OLD_TASK_JSON ...` on the original host. Supply the actual task files, in selected order. Require exit 0 and inspect every returned Job. No commercial call is made. If a WAL, missing timing, changed receipt, unknown PID, unavailable file or unresolved Job prevents verification, keep HOLD and preserve the evidence. A live matching root requires observation. Do not change timestamps, force a checkpoint, remove sidecars or recreate historical evidence.

Some historical ledgers put only revisions in case_timings. For a missing baseline timing alone the audit uses the original report.json native_events.job_key under the case's canonical science directory. It checks the sealed submitted.json digest, report binding, task digest, case, operation, input, deadline and original host identity. The compiler pins the verified report digest in the register. Never regenerate an old report to make a case admissible. Missing revision evidence and conflicting rows remain blocking.

For the historical 55e98b9 ordinary route, prefer the original task.json. Passing its immutable ordinary-<digest prefix>.json directly also requires the original sibling task.json. Audit projects the old defaults without running a compiler, reads only the exact derived filename and checks all compiled bytes. After verifying the submitted snapshot against the sealed baseline, the report must match the selected document digest or the original replay digest after merging only frozen diagnostic_readbacks in memory. An empty object is significant. The audit returns task_proof with both names and hashes. The new register pins that proof for compiled cases. Preserve the original files and the audited selection path, and never synthesize a missing document.

The audit compares the original terminal bytes with the SQLite digest and the decoded row, host-bound timing keys, worker release, guard and native exit. A legacy close also requires the actual recipe, saved MPH, edit copy, CSV and consistent computed/reopened values. A recorded zero member count and a current PID identity probe corroborate termination. Missing empty observation times remain null. This does not attest an independent Java reader or scientific success for an old run. An elapsed timeout additionally needs a successful deadline guard, native exit 124 and a bound zero-member observation. A stop request alone cannot release a resource. The ordinary copied-record reconciler stays conservative.

## Interrupted history

Retain the original round, all five host profiles and their pins, both FYP databases,
native ledgers, original outputs, reader records and worker directories. Use the
[read-only queue check](managed-workflow.md#interrupted-revisions) before considering migration.
Never add a launch marker retroactively. Legacy SUBMITTED and PREPARING rows with incomplete
evidence remain unresolved. An expired clock cannot certify an empty Job.

If evidence is irretrievable, request an administrative incident record outside the scientific
ledger from the authorized host administrator. Preserve the original ledger and artifact digests,
paper, round, operation, enrollment, original clock, last verified results, missing facts, risks,
independent host clearance evidence, approver, decision, scope and UTC time. Use append-only
superseding decisions with the prior record digest. Follow the [signed incident procedure](managed-workflow.md#signed-incident-review)
or the specifically authorized [personal procedure](managed-workflow.md#personal-research-workstations).
Neither certifies exit or success. The next unsubmitted case remains in its original round.

## Independent managed successor

Finish the entire original selection first. In a fresh sibling root use a new round ID, reviewed
authorization_ref and fresh operation per selected case. Preserve each directory name, paper,
case ID and metric digest. Freeze new task, plan and reviewed recipe bytes (case_sha256), with
no old submissions. Set admission to managed-successor-v1, previous_register to the absolute
original fyp.json and previous_sha256 to its original pin on each selected entry. Only expired
unmet or administratively archived unmet predecessors qualify. Do not mark them never_submitted.
Run `python -B -m server.fyp_managed ABSOLUTE_SELECTION_JSON REVIEWED_SHA256`.
For a personal study use a separately authorized selection with top-level
`"governance": "personal-v1"` and a distinct authorization_ref. Register the reviewed output
with `--personal` in each new managed profile. The register binds each study to its original
history, new case, build and plan. No incident reviewer is needed. Retain signed treatment
for signed predecessors, R4 and strict profiles.

For each pending signed INDEPENDENT_MANAGED_STUDY_V1 request obtain a separate signed approval
in the new root and repeat with unchanged arguments. Register the resulting pin in fresh
managed profiles before execution. The shared owner registry permits one successor per
predecessor and case. No clock starts during selection or approval.

For a later independently approved study, audit each eligible sealed predecessor as below.
Keep new operations, new build hashes and new round ID under the same owner registry. Never
use first-managed admission for previously submitted cases. Unresolved predecessors cannot migrate.
Verify source hashes before and after. Preserve conflicting and failed results as history.
To roll back stop the new observer after work drains and reconnect the prior isolated service
to its original enrollment. Never restore older database copies over live state. An older service
may not understand an interrupted-child journal. Keep that round read-only until reconciled.

## Prepare the selected round

Use a new directory per authorized round under one controlled parent. Put each compiled task in its own direct child directory. Keep the original paper, case IDs and complete metric definitions. Assign fresh unique operations. Freeze the same paper bytes. Prepare new authorized inputs and build checkpoints following [managed workflow](managed-workflow.md). Do not copy a submitted snapshot, Job folder or ledger into the new directory. For authorized open physical hypothesis discovery set `improvement.trial_policy` to `response-v1`, `improvement.pivot_strategy` to `physics-discovery-v1`, and retain the revision grant and original safety requirements. No adjustable scalar is required for discovery. Do not authorize a trial on unavailable evidence.

Prepare a reviewed selection JSON before enrollment. The following shape uses placeholders. Repeat the item in the exact authorized order. Keep the selection and reviewed digest outside the task directories. The host registration and independent authorization are the trust boundary. A self-declared boolean or a hash alone is not approval.

```json
{
  "root": "D:/approved/round",
  "host": "<socket.gethostname()>",
  "paper": "<original paper identity>",
  "paper_sha256": "<audited paper digest>",
  "round_id": "<new authorized round>",
  "authorized": true,
  "authorization_ref": "<independent grant reference>",
  "selected": [{
    "directory": "<case directory>",
    "task": "task.json",
    "task_sha256": "<compiled task file SHA256>",
    "case_id": "<original case>",
    "operation_id": "<new operation>",
    "legacy_task": "<absolute original task path>",
    "legacy_task_sha256": "<audit result>",
    "ledger_sha256": "<audit result>",
    "reference": {
      "case_id": "<same case>",
      "source": "<exact paper location>",
      "metrics_sha256": "<audit result for original metrics>"
    }
  }]
}
```

On Windows use the canonical root string returned by `str(Path(root).resolve())` with JSON escaping. Use the original metrics digest from the audit, not a hash of reformatted JSON. Check the reference against the actual paper. Missing references are blocking.

1. Run `python -B -m server.fyp_managed ABSOLUTE_SELECTION_JSON REVIEWED_SELECTION_SHA256`. This validates all historical records and exclusively writes the ordered fyp.json. Existing files are never overwritten.
2. Run `python -B -m server.managed_workflow ABSOLUTE_NEW_TASK_JSON ABSOLUTE_NEW_PROFILE` per case. Supply `--drill` only under the original authorized stop-drill rules. Verify the profile pins the shared fyp.json and the reviewed artifacts. Register the isolated checkout's absolute scripts/managed_stdio.py with P2S_ENROLLMENT and P2S_ENROLLMENT_SHA256 per the host procedure.
3. Invoke `workflow_run(operation_id, enrollment_sha256)` for the current selected case and poll `workflow_status`. Each enrolled service owns one case. The shared journal selects the next eligible operation. Continue in order, with the same enrollment on reconnect. A status poll never submits. BLOCKED_REDIAGNOSE requires the agent to examine the returned evidence and seek a supported next trial in the same clock. Reinvoke workflow_run on that enrollment when evidence permits. Do not resubmit a baseline or advance on a hold. After a process loss with reservation but no verifiable ledger, reconcile before further action.
4. Retain .fyp-owners.sqlite3 in the stable parent and .fyp.sqlite3 in the round directory with every case ledger. The host mutex and current owner are checked before native work. Changing roots, deleting state or duplicating a workspace defeats local continuity and is prohibited. Independent readers are required on new Java closes. A verified expiry can complete a case with physical_pass false. Check remaining, workflow_complete and scientific_pass separately. Label conditional calibration.

Closing the stdio observer drains accepted work. The original explicit host shutdown, scoped stop, native guard and deadline still apply. A hard supervisor loss must be reconciled. No daemon or startup hook is installed.

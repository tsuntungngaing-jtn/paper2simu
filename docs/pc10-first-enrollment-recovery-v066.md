# PC10 first enrollment recovery (v0.6.6-dev)

Field report PC10-Recovery-Result.md after b3d09455: candidate installed;
actual elevated identity read back; no protected applicable policy found;
six draft bindings absent (resource_id, executor_id, coordination_db,
resource_receipt, production_clock, phase_review). Production MCP still
0.6.2; ordinary submission window expired. No native job or clock opened.
Latest reported balance 0 used/14400 remaining is historical, not verified
current clock. Do not repeat installation diagnostics or broad CI on PC10.

## Repair the registration boundary, not the science policy

Use the already approved original local baseline lane (never strict downgrade).
From the actual elevated dedicated installed worker interpreter:

    python -I -m server.pc10_native_entry prepare-registration --request <actual original draft> [--resource-receipt <existing protected receipt>]

This read-only call fills missing observable host/token/interpreter/source
fields, and binds resource_id from the actual protected resource receipt.
It returns all unresolved binding fields and window status, a draft and
their actual source, not just the first schema error. Save only the draft
object as the new unregistered request if its actual contract matches.
A previous non-null field must match; correct a stale unregistered draft
from actual new candidate identity, never silently modify a registered
policy. No coordinator or clock created; no resource reservation.
An expired ordinary window is not proof that a separate actual candidate
authorization is valid. Recover the applicable real window and original
submission count, never renew using this helper.

If the resource disposition already has the exact original binding, reuse it.
The optional enrollment_binding object in the SAME protected administrator
resource_receipt supplies executor_id, endpoint_id, coordination_db,
production_clock, audit_dir, enrollment (FIRST/RESTORE), clock_enrollment
(FIRST/RESTORE), case_id, clock_contract_sha256 (content_digest of the exact
original clock_contract), and original_inventory (nonempty original
protected {path,sha256} evidence). This is not another approval service:
the authorized administrator binds the actual physical resource, exact
original state and retained evidence once. FIRST requires evidence of actual
authorized first enrollment, no existing original binding/ledger that must
be restored. RESTORE uses the actual original path and identity, never an
alternate state directory. Where inventory or authority is missing, remain
blocked; no guessed identifiers, no artificial independence by output path.
An empty search alone cannot prove original absence. If no actual resource
receipt exists, use the already required genuine resource/license/entry
control disposition; no new synthetic receipt or automatic exclusivity from
elevation. Keep R14 possible overlap, original FAILED and all controls.

Once actual draft fields are resolved:

    python -I -m server.pc10_native_entry register --request <resolved draft> --policy <original protected policy path> --approve
    python -I -m server.pc10_native_entry run --policy <original protected policy path>

Register checks original ledger paths, pinned identities and all actual
LocalPolicy conditions before publishing; rejected policies no longer
strand an invalid permanent file. Existing exact policy must not be
overwritten. Register itself never creates Coordinator or clock.
A null phase_review is intentionally allowed at first registration. Do
not require future fixture proof to start an admitted initial fixture.
Reuse applicable completed fixture receipts; only obtain missing necessary
actual normal/owned-stop and native phase observations on authorized scope.
After actual reviewed classification, the original immutable policy can
consume it without a replacement policy or changed hash:

    python -I -m server.pc10_native_entry attach-phase-review --policy <original protected policy> --phase-review <actual reviewed evidence JSON> --approve
    python -I -m server.pc10_native_entry run --policy <original protected policy>

Attachment reads the original domain, original two completed fixture receipts,
actual phase review and its artifact hashes. It persists only a policy-bound
reference, not a generated approval, and cannot override an existing
reference or change the original clock/contract. It is idempotent for
identical evidence. Existing strict/mandatory reviewers remain required.

## Scope of actual recovery
Existing operation-level current admission, original history, license and
all-entry controls, owned Worker and clock are unchanged. Missing real
resource evidence cannot be solved centrally by a new default. In particular
P033/P005 local identity and R14 remote overlap remain site questions;
actual license scope unknown, production MCP not changed. No broad new
acceptance loop; recover the actual missing prerequisites and proceed with
P044 if admissible. No new version, no new PR. All six QoIs and original
14,400-second cumulative actual solve contract retained.


## R06–R10 lifecycle integration (supersedes the first-error draft preparation)
See [registration lifecycle repair](pc10-registration-lifecycle-v066.md). The original unregistered draft is preserved while all three actual deployment fingerprints are migrated together. Known nested gaps, original mode evidence and expired window are reported together. New registration requires the actual retained original enrollment binding; incomplete history is never defaulted to zero. An applicable actual protected management window may be consumed only for a new unregistered draft. Use read-only progress to distinguish actual native evidence from CI and independent scientific acceptance.

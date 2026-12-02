# RAR01–RAR06 — COMSOL-native resource adoption and recovery (v0.6.6-dev)

Aim: stop producing identical 0/13 reports; collect native evidence and
materialize the existing enrollment receipt from an actual approved decision.
Based on PC10 EC report and existing PR53. No new agent, authority, scheduler,
state store, commercial runtime or production deployment. Keep nine specialist
roles and original P044 contract, 14400 s cumulative actual native solve time,
six frozen QoIs and strict <15% relative error (original near-zero rule).

## Fluent comparison (reviewed source 3798ac5)
- docs/fluent-licensing-preflight.md: actual launch identity, vendor licensing
  logs, write-permission and checkout/release evidence; do not infer from a port.
- docs/fluent-windows-mpi-preflight.md: single-process baseline, isolate license,
  native startup and gRPC, small controlled change; do not retry foreign jobs.
- docs/fluent-native-provider-candidate.md: historical P087/P071 Journal/Batch,
  case/data save and zero-iteration reopen; P004 offline archive extraction.
  Current central Fluent native launch, nested MPI containment and actual
  hard-stop are still not verified. Do not claim it is fully solved.
- Existing server/isolated_batch.py supplies COMSOL command binding and durable
  state/owned process observation; server/comsol_native_provider.py evaluates
  stored solution scalar through an already enrolled empty MPh client.
  Existing pc10_native_entry.py provides actual candidate Worker and native
  clock. Reuse those mechanisms; no second launch path or guessed API.

## RAR01/02 — vendor-native observation
Official version-matched references (6.4 examples, not a fixed version requirement):
https://www.comsol.com/support/learning-center/article/how-to-view-comsol-license-usage-135292
https://doc.comsol.com/6.4/doc/com.comsol.help.comsol/comsol_ref_running.38.31.html
https://doc.comsol.com/6.4/doc/com.comsol.help.comsol/comsol_ref_environment.18.22.html
https://doc.comsol.com/6.4/doc/com.comsol.help.comsol/comsol_api_general.47.15.html

Use the new read-only module with the exact existing artifact paths:
    python -I -m server.comsol_native_observe --job-dir ORIGINAL_JOB --artifact ORIGINAL_LOG --artifact ORIGINAL_STATUS
For a confirmed actual FlexNet configuration, optionally supply all three:
    --comsol-root ACTUAL_MULTIPHYSICS_ROOT --lmutil-sha256 TRUSTED_INSTALLED_UTILITY_HASH --license-target ACTUAL_PORT_AT_HOST_OR_LICENSE_DAT
It calls only the documented installed Windows lmutil lmstat -a -c query,
with bounded timeout, no shell, no checkout and no license-file alteration.
Root, executable identity and actual target must come from trusted installed
configuration. Never guess license server, probe unrelated hosts or use this
for node-locked license inference. Retain raw query output privately; redact
names, host details, credentials or license information before exporting.
Native artifacts are hashed, never interpreted as automatic terminal or
time proof. Use existing isolated_batch.status for selected original jobs;
cross-check exact operation, host, process identity and raw vendor logs.
A recovery file is not permission to rerun; recovery/attach only via actual
authorized original provider and matching documented version. No native
interval inference from batch wall time or file timestamps.

## RAR03/04 — actual resource adoption rather than another blank receipt
Inspiration (methods only; no installation):
https://developer.hashicorp.com/terraform/cli/import/usage
https://docs.crossplane.io/latest/guides/import-existing-resources/
Observe, reconcile, obtain the existing actual administrator decision,
materialize existing resource receipt, then prepare/register. If no such
decision exists, prepare one scoped packet for its actual issuer; do not
have an agent fabricate the decision. Genuine original resource ownership,
license allocation, all-entry coverage and R14 disposition remain required.
An empty queue, zero license use, an old FAILED status or negative search
does not confer ownership.

New elevated local-administrator command:
    python -I -m server.pc10_adoption materialize-resource --request ORIGINAL_DRAFT --decision ACTUAL_PROTECTED_DECISION --output NEW_PROTECTED_RECEIPT --approve
The decision is created/confirmed by the real authorized resource administrator,
not a synthetic fixture or approval flag. Exact schema pc10-adoption-decision/1:
schema, request_sha256 (exact original draft bytes), host, administrator_sid,
resource_id, roots (complete original roots), disposition (EXCLUSIVE_ADMITTED
only on actual verified exclusive allocation), observations (actual retained
resource/license/all-entry evidence refs), allocation (executor_id, endpoint_id,
coordination_db, production_clock, audit_dir, enrollment, clock_enrollment),
original_inventory (actual original historical evidence refs),
clock_contract_ref (protected exact original clock contract JSON).
Optional current_admission and excluded_local_ports are existing resource
receipt fields, not new exemption mechanisms. All references use path/sha256;
clock object has original case_id, budget_seconds, contract_sha256, history.
For FIRST the actual administrator assigns new infrastructure identities/paths
only after complete original inventory confirms first enrollment and historical
disposition; never invent historical case ID or intervals. RESTORE must reuse
actual existing paths. UNKNOWN cannot materialize. Known original non-null
bindings and budget/history cannot change. Existing receipts are reused,
not replaced. Uses existing resolve_binding and verify_enrollment_paths,
retains source decision/contract references, writes one new protected receipt
only; no ledger or policy initialized. Registration revalidates the evidence.
No new approval layer: same actual resource administrator's existing decision.

## RAR05 — window scope and real continuation
    python -I -m server.pc10_adoption plan --request ORIGINAL_DRAFT --resource-receipt ACTUAL_RECEIPT
This uses existing prepare_registration, reports remaining blockers, and
produces the exact existing window_scope hash and previous expiry only after
other reported blockers are clear. The window request is explicitly incomplete:
expiry, authorization timestamp and observations are not generated. The real
authorized manager supplies the existing pc10-submission-window/1 receipt.
Use plan again with --window-receipt ACTUAL_WINDOW, then original register
using the actual resolved draft and protected target. No auto-renewal, no
automatic registration or launch, no reset of quota or time.

## RAR06 — minimal native execution
Retain existing run-fixtures for registered policies, then attach actual
native phase review and use original run/progress. For an actually separate
authorized capability-only task, consider existing admitted COMSOL Batch
route with its own legitimate test scope and wall-clock contract; never
substitute this for P044 actual-phase contract, share unresolved resource,
or bypass any existing history/admission guard. No new independently
admitted fixture policy schema/launch route is implemented here: it needs
actual site resource allocation and original scope evidence. No extra
commercial runs just to create proof. Use one normal/stop pair and reuse
matching receipts. Fluent remains unchanged; reuse its staged evidence
discipline and existing provider/Journal methods when actually authorized.

## Acceptance
Offline tests exercise fixed lmstat argv (mock), native artifact observations,
adoption conflicts and existing registration. The controlled end-to-end
regression materializes the original receipt from administrator-shaped fixture
evidence, resolves the twelve non-window gaps, reports the one remaining
window dependency, then consumes an explicitly supplied scoped test window.
It asserts no new clock/Coordinator, no original draft overwrite, no reset
of historical submission count, and no native execution authorization. The
controlled test is not a claim of any PC10 field gaps being resolved. Actual licensed query, resource
administrator decision, native artifact identity/phase, receipt issuance,
registration, fixture and production require PC10 evidence. Neither code nor
CI resolves the 13 fields without the actual site inputs. Do not count a
materialized receipt or prepared draft as native compute or scientific PASS.

## Contingency follow-up
Use [COMSOL native-first backup and recovery plan](comsol-native-backup-plan-v066.md) for fault-specific A–E routing. Existing native interfaces remain primary; C/D are adoption/observation methods, E is a deferred scheduler study. No change to existing admission or clock.

### Independently allocated capability tests

A resource owner can approve a normal and a stop fixture on a genuinely independent allocation. Confirm the actual license scope, running and unresolved jobs on all participating hosts, the complete coordinator/root set and fencing for other submission entrances. Confirm the two non-production models, operation IDs, safety caps, cumulative submission allowance and time-limited test authority. An unknown overlap keeps this route blocked. Production registration and the production native clock keep their original contract.

The grant uses schema `pc10-independent-fixtures/1`. It contains the common policy fields and the two fixture operations from `pc10-native-policy/1`. It omits `production_clock`, `clock_enrollment`, `clock_contract`, `production`, and `phase_review`. Both the task authorization and submission window must have real expiry times. It retains the existing advisory baseline rules. Every fixture has a distinct operation ID, run ID and fresh outputs, a fixture case ID, and an independent cap of at most 1,800 seconds. The stop fixture also has its shorter deadline.

In the usual protected allocator resource receipt include `independent_fixture_binding` with `allocation` equal to `INDEPENDENT_FIXTURES_ONLY` and `scope_sha256` from `server.pc10_native_policy.fixture_grant_digest(grant)`. Bind each of `resource_inventory`, `fencing_evidence` and `test_authority` to its actual nonempty list of protected path/SHA-256 references. The grant binds the completed resource receipt by path and digest. Each authorization is scoped to the exact test grant and its real resource coordinator. The receipt cannot borrow production per-job history exceptions. Use RESTORE for any existing domain and FIRST only for an actually authorized first allocation.

The authorized administrator uses the existing protected `register --request REQUEST --policy POLICY --approve` entry, then `check --policy POLICY --operation-id OPERATION` for the authorized operation and `run-fixtures --policy POLICY`. Each command uses the installed candidate interpreter with `-I -m server.pc10_native_entry`. Production submission and research-phase review are outside this grant. A repeated call can reuse a released fixture only with the same policy, operation, coordinator and retained artifact checks. Independent tests provide evidence only for the actual allocator, model, version and route tested.

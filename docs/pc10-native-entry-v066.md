# Concrete local native entry (PR53 candidate)

Based on the installed PC10 handoff (12 retained file hashes checked) and
main 238c8486. No production change or commercial execution is claimed.
This candidate fixes the missing caller: a real local administrator starts
a bounded standalone COMSOL worker through a fixed command. It does not
start a strict A04/Gateway service or generate independent reviewer
signatures. Existing strict endpoints and the old MCP are unchanged.

## One entry, not another unimplemented callback

Use the dedicated installed interpreter that can import the exact central
candidate under -I. From the actual elevated Windows administrator process:

    & $WorkerPython -I -m server.pc10_native_entry identity
    & $WorkerPython -I -m server.pc10_native_entry register --request $ActualRequest --policy $ActualProtectedPolicy --approve
    & $WorkerPython -I -m server.pc10_native_entry run --policy $ActualProtectedPolicy

identity reports actual SID/PID/birth and source fingerprint. register
records the explicit actual elevated local administrator approval of an
exact request, in an existing protected directory, without overwriting an
old policy. It does not sign independent scientific evidence. Reuse an
already applicable registered policy. run checks
the existing protected task policy, opens/restores the real Coordinator
(or explicitly first-enrolls it if authorized), invokes the normal and
deadline fixtures, retains real receipts, and submits the saved model only
if the existing phase/clock contract is admissible. check is a domain
preflight; it may initialize a specifically approved FIRST ledger. Neither
check nor run replaces an existing database.

The policy is created by the actual local administrator from the retained
PC10 resource/clock/model/approval records, outside all output roots, in an
ACL-protected directory. See examples/pc10-native-policy.example.json for
the exact shape; it is deliberately not a production grant or deployable
PC10 configuration. Fill actual values, do not use placeholders or
fabricate verified flags. No fixed appointment: execute when the actual
resource is admitted and the existing operational window permits new work.
authorization_expires_ns can be null if no real expiry was imposed.
submission_window_expires_ns is the existing real operational limit, not
a new requested time slot. Renewal uses the actual management procedure.

resource_receipt is an actual administrator-protected JSON disposition:
host, administrator_sid, resource_id, roots, disposition EXCLUSIVE_ADMITTED,
observations [{path,sha256}], optional excluded_local_ports. Retain original
license/seat assignment, other submission entry controls, and prior job
dispositions in the observations. Only cooperating clients share the
Coordinator; the actual resource administrator must implement and maintain
exclusion for any nonparticipating endpoint. A zero queue or a negative
database search is not proof. The port negative controls are supplemental.
The CLI never stops unrelated services, clears historical claims, invents
license authority, or creates a parallel resource to avoid old work.
The actual administrator/pinned trusted worker share a local trust boundary;
this is not OS isolation against the administrator or that trusted code.
Strict tasks and mandatory independent review remain on their existing
authorized route. Do not change their approved profile to pass this CLI.

An old history still blocked by shared_guard.check_history must use the
existing verified historical/legacy receipts. Preserve all original roots,
dispositions, original operational count and time budget. The policy
counted_job_ids lists the canonical IDs already included in the actual
historical_submission_count; subsequent actual jobs count additionally.
The first fixtures are separate models/cases and independent test budgets;
do not use the P044 input as a fixture and move its work off its clock.

## What actually runs

Worker standalone MPh Client(host="localhost", port=None, ...), locked
input, prepared single solver sequence, vendor progress log, ready nonce,
host watchdog arm, release, observed call start/return, native save and
reopen. The Job Object handle stops only the owned process tree. Retain raw
worker replies, real host PID/birth/SID, actual worker identity, stop
request and terminal observations, saved result hashes and progress log.
The fixture call clock is persisted in its own audit directory. A normal
early return is NOT a forced-stop pass. No arbitrary code/MCP tool is
exposed. Lost/unknown operations are not replayed. Reuse successful fixture
receipts on subsequent invocation for the exact same operation and source.

The host uses a protected policy for local authority rather than the
unimplemented native_first_fixture_grant callback. Production
PersistentNativeClock receives a concrete ReviewAuthority whose
initialization is the exact immutable locally approved contract and whose
events must have matching retained host evidence. Other authority kinds
are rejected. The direct baseline host uses the same Coordinator,
history checks, native clock, and owned-stop core; it does not invoke
NativeExecutionBridge's strict/external-review lifecycle or change it.
The clock is initialized only once on actual FIRST enrollment with the
original history, otherwise restored. Its existing unknown attempts remain
blocked. An older clock using another verifier may need its original
trusted evidence path; never rewrite it to fit this implementation.

## Scientific phase boundary remains a real field requirement

COMSOL documents that runAll runs the solver sequence; it can include
discretization/internal preparation. The worker's ready/release and call
timestamps do not by themselves prove the exact numerical solve interval.
The host retains raw ModelUtil.showProgress(filename) output and actual
call/stop observations. A short deadline process exit is evidence of
owned process stop, not proof that numerical solving was active at that
instant or that all call time is chargeable. The phase_review reference,
when present, must be an actual retained independent classification
against the original frozen scientific contract, with method
COMSOL_RUNALL_CALL, decision ORIGINAL_CONTRACT_PHASE_VERIFIED, contract
and production model hashes, actual source/interpreter fingerprints,
fixture_digests (canonical content_digest of normal then stop summaries),
actual vendor_build, production_solver_tag, reviewer, and phase_observations [{path,sha256}]. Only accept if actual
observations support that this invocation interval is the originally
authorized chargeable phase. Do not approve a different accounting
contract or invent a raw observation. If the installed method cannot
establish the required exact boundary, report that specific gap; do not
claim production success. No source-level code can certify that boundary
without the actual model and vendor run. This implementation records real
call-return timestamps when available and leaves a production interrupted
interval without real end evidence unresolved. The stop watchdog uses a
conservative earlier barrier deadline, not a claim of zero stop latency.
Observe actual stop latency and phase evidence in the field. No 4 h result
or QoI value is implied by successful software tests.

References: COMSOL 6.4 SolverSequence and ModelUtil official API:
https://doc.comsol.com/6.4/doc/com.comsol.help.comsol/api/com/comsol/model/SolverSequence.html
https://doc.comsol.com/6.4/doc/com.comsol.help.comsol/api/com/comsol/model/util/ModelUtil.html
MPh 1.4 Client: https://mph.readthedocs.io/en/stable/api/mph.Client.html

## Acceptance and next action

CI checks bounded policy, the worker barrier, clock/evidence separation
and existing regression tests. Actual Windows pipe, MPh standalone
license checkout, normal COMSOL saved/reopened solution, forced stop and
native phase evidence are site acceptance, not offline claims. Do not
repeat general multi-agent experiments. Use the original verified P044
MPH as the production input and original 14400 s case budget. Extract
and compare the six frozen QoIs from the actual saved solution with the
existing score contract; no scientific PASS from this launcher alone.

The original domain and production clock file identities are pinned in the private audit directory after first verification. A missing or replaced ledger is not automatically initialized again. Before model load, the child reports its actual source/interpreter fingerprint. Deadline timers run separately from the policy/disk observer.

Controlled runner regressions exercise the actual entry, real Coordinator and PersistentNativeClock with noncommercial doubles; they prove first-fixture replay and distinct production accounting logic, not a COMSOL result. The production worker verifies the reviewed actual solver/build after loading and before release.


## Operation-specific admission (MA-07)
See [WP1](hybrid-autonomous-research-v066.md#wp1-current-operationresource-admission). Domain opening checks identity, not the history of an unspecified operation. History and current-state evidence are evaluated in the original reservation; check with an exact --operation-id is diagnostic only. Existing strict and signed historical paths remain unchanged. No local boot or same-root lock alone clears remote uncertainty.


## First enrollment recovery
See [actual staged registration and phase attachment](pc10-first-enrollment-recovery-v066.md). Prepare the original draft from observed identities and actual protected binding; preserve the submission window, first/restore distinction and native resource guards. Register validates prior to publication. Phase evidence can be attached after actual completed fixtures to the same immutable registered policy. No inferred approval or replacement ledger.

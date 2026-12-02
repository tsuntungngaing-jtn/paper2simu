# EC01–EC06: execution-contract and liveness revision (v0.6.6-dev)

Based on PC10-EA-eb6a551-evidence.zip, 2026-12-02:
PC10-EA-Unified-Acceptance.md, Resource-Enrollment-Evidence.json,
Native-Execution-Evidence.json, Central-Revision-Proposals.md.
The field report establishes two candidate installation fixes, non-elevated
CLI rejection, unverified historical/resource binding, expired window,
a draft BASELINE/ADVISORY versus a reported strict requirement, no new native
job or QoI. It does NOT establish a new solver code defect or the authoritative
current profile. Retain both claims and original evidence.

## EC01: explicit dimensions and conflict resolution
Scientific collaboration, native write authority, per-operation review, final
scientific acceptance and execution mode are distinct. Existing policy flags
retain their semantics; do not interpret a report's generic phrase "strict
scientific review" as strict resource-side signature authority, nor infer an
advisory policy from multi-agent participation. Compare the exact frozen
contract and current actual endpoint separately. The new ordinary-permission
diagnostic reports incompatible declared fields; never changes the contract.
A00 routes the one unresolved authorization decision to its actual issuer.
A07 still evaluates the original scientific requirements independently.
No change to validate_policy, strict resource-side guards or veto semantics.

## EC02: non-elevated diagnostic before existing elevated preflight
From a dedicated candidate interpreter, with explicitly readable copies:
    python -I -m server.pc10_preflight --request ORIGINAL_DRAFT --contract-copy RETAINED_CONTRACT_COPY --skill INSTALLED_SKILL
Omit optional inputs when unavailable. This command uses package metadata,
module discoverability and explicit input bytes only; it never reads paths
referenced by those JSON objects, writes files, launches the vendor, changes
ACL, obtains elevation or authenticates authority. A successful diagnostic is
not admission. It lists all 13 reported binding groups even without elevation.
Contract copy is a flat projection of the six original policy declarations,
not a new authorized contract or grant. Do not manufacture that copy if
unknown. Follow the existing elevated identity and prepare-registration path
with actual retained receipts, then register only if eligible.

## EC03: historical field classification
Optional repeated --legacy-record reads one retained request/state JSON at
a time (max 32). Fields present are observed/unverified; missing are not
observed. Neither implies NOT_APPLICABLE until the exact archived schema
is independently demonstrated. Compare the archived 0.4.0 schema and
request/state, actual terminal receipt, resource/license/remote disposition
and phase accounting. Existing legacy_isolated_migration remains the only
applicable signed import route; keep FIRST/RESTORE/UNKNOWN rules. The
diagnostic never imports records, synthesizes missing identity, declares
release, converts wall clock into native time or initializes a ledger.

## EC04: fixture-only execution without production submission
The existing elevated registered baseline entry now also supports:
    python -I -m server.pc10_native_entry run-fixtures --policy ORIGINAL_REGISTERED_POLICY
It uses the same LocalPolicy, open_domain, run_one and reserve/history/window
checks as run; no extra authority or new ledger. Only the two original
normal/stop fixtures run (matching completed receipts reused), no production
clock is opened and no production operation or QoI is executed. This is a
scope separation, not an independent admission path: it still requires a
valid registered policy and the original shared resource. An unrelated
independently authorized test on another actual resource is a separate
task/contract, not a way to evade unresolved shared ownership. Creating a
separate resource/fixture policy format is intentionally deferred until
there is actual approved evidence and a real consumer.

## EC05: reproducible candidate install
Use scripts/install.ps1 -Python <base Python> -PC10CandidateDir <new absolute
candidate directory> for a fresh isolated candidate venv; defaults unchanged.
It installs the declared isolated extra through normal PEP517 build isolation,
runs pip check and unprivileged discovery with --require-discovery (nonzero
if required modules or entry are missing), without starting MCP or solver.
The report hashes the running interpreter, diagnostic module and native
entry bytes on disk; the optional Skill hash is the explicitly supplied file,
not proof of active Skill loading. Discovery is not successful import or
a live commercial connection.
Requires available package sources/wheels and a writable new directory.
Use exact checkout, record actual module/Skill hashes using existing identity
readback and actual runtime deployment procedure. No production cutover.

## EC06: safety AND conditional liveness
Targeted tests include sanitized 13-field incident, conflicting contract,
unknown history and diagnostic immutability; controlled fixture-only execution
uses original resource checks, reuses results and never opens production clock.
A staged continuity regression verifies that an unresolved job, resource,
clock or hard-stop observation keeps a solve blocked and that only all
reported prerequisites allow a candidate; even then it is not authorization.
A new veto re-blocks the operation.
Extend existing Coordination.tla with weak fairness of Submit and Complete.
Properties assert that a ready submit does not remain indefinitely enabled,
and RUNNING eventually exits under fairness (or a competing transition).
This is a bounded model of scheduling progress or readiness revocation,
not unconditional solver completion or proof of real deadline latency.
Keep original safety invariants and no-budget-reset property; no new scheduler.
Existing actual execution-continuity planner remains advisory; re-evaluate
changed evidence only, resume original eligible work, do not re-probe
unchanged external blockers.

## Verification boundary
These are candidate code changes with offline regressions and formal model
checks to be run by CI. No PC10 field execution, authority, license, clock,
native phase or scientific PASS is implied. A full independent fixture
admission design and historical schema-specific signed migration still depend
on real resource and archived original evidence. No new version or main merge.

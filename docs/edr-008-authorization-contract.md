# EDR-008 — User-confirmed authorization simplification

Decision DEC-20261210-001; DT-020; base b2ac6d8725b53b92de9ff55b132b26e62dea9163. Target requirements, not a new authority or production gate.

| Requirement | User-confirmed target | Source-confirmed legacy conflict | Current increment / remaining |
|---|---|---|---|
| REQ-M0708-Q1 | Standing node delegation for legal scientific work | LocalPolicy loads an elevated administrator policy and exclusive receipt | Not implemented; retain real issuer, node, account, resource and revocation constraints |
| REQ-M0708-Q2 | AI plans new experiments within delegated scope | current_resource_admission._controls enumerates operation_ids; pc10_research.planned_trials bounds candidates | Variable fixture shape and explicit task-scoped resource admission implemented; standing node delegation and dynamic operation binding pending |
| REQ-M0708-Q3 | Schedule or queue according to actual license, capacity, model and conflicts | current_resource_admission._controls uses exclusive allocation and host-wide process exclusion | Preserve existing Coordinator; scoped capacity and queue progress pending |
| REQ-M0708-Q4 | Automatic recovery under valid authority and adequate evidence | historical risk gates and protected recovery paths | PR61/62 retained; PR59 standing recovery selective integration pending |
| REQ-M0708-Q5 | AI scientific review without duplicate resource approval | phase_reference / production_phase_review and protected attachment | Separate method evidence from authorization; implementation pending |
| REQ-M0708-Q6 | Authorization covers approved research lifecycle | LocalPolicy.check_submission separate submission-window expiry and renewal | Real external expiry stays; internal redundant window migration pending |
| REQ-M0708-Q7 | Versions inherit applicable permission | LocalPolicy.__init__ requires source/interpreter pins; fixture_grant_digest binds policy | Separate trusted deployment identity and grant scope, never trust arbitrary code; pending |
| REQ-M0708-Q8 | Only associated real risk blocks work | Exclusive current observation and historical checks | PR61 associated claim recovery retained; further resource-scoped verification pending |

## Classification and dependencies (source review, not full AST/DSM)

USER_REQUIRED: original 14400-second cumulative case deadline; original QoI/threshold, pause, explicit veto and audit lineage. EXTERNAL_REQUIRED: actual license rights, resource owner delegation and OS permissions. TECHNICALLY_REQUIRED: immutable operation identity, live process/pipe identity, model write exclusion, original Coordinator and Native Clock, genuine evidence. LEGACY_ASSUMPTION: exact two-fixture cardinality; version as authority identity; host-wide exclusion as universal resource conflict; explicit per-operation allowlist as universal delegation. UNKNOWN until issuer evidence: whether any particular old submission window or exact-operation restriction was externally mandated. Do not expand it; do not silently delete actual narrow grant restrictions.

Observed path: enrollment -> validate_policy -> LocalPolicy -> protected resource receipt -> current admission -> Coordinator -> owned Worker -> Native Clock / evidence -> scientific review. Old fixture binding includes the exact policy digest. A new list shape is not a new grant. Old signed/protected inputs remain immutable.

## Increment A: remove fixed fixture cardinality

One shared shape predicate replaces duplicated exact-count assumptions. Standalone fixture plans may contain any nonempty normal/stop list; production-linked plans still need both evidence modes. Existing operation/run/output uniqueness, cap, isolation, exact grant digest, submission limit, production clock and resource gates remain. The native entry now rejects unlisted fixture operations even on the production-linked policy. Existing execution loop already handles arbitrary list lengths and returns normal results before stop results.

Tests added in test_pc10_enrollment.py and test_pc10_native_entry.py: three-operation enrollment, actual controlled native entry and Coordinator replay, invalid modes and duplicate identities, unlisted operation denied before reservation. Controlled Worker is not a commercial solver. Test results not asserted here. T03 is partial until a genuine delegated task can express the plan. T01–T20 overall remain unverified. No claim of formal/mutation or Windows commercial validation.

## Increment B: task-scoped current resource disposition

An explicit protected current-resource-admission/task/1 receipt can cover the already enrolled task rather than duplicate the operation ID list. It consumes the original enrollment binding (case and complete clock contract digest) as its single scope identity and the existing protected policy/candidate planner as its operation selector. The old /1 shape still requires the original exact operation allowlist; no inferred migration or authority expansion. Actual license/coverage/exclusion observations, Coordinator reservation, original historical proof, existing policy expiry and all native protections remain unchanged. The issuer must explicitly select the task-scoped form in a genuine protected decision. This is not a node-level grant, does not enable arbitrary operations or remove protected task registration, and does not establish new concurrent allocation. Tests exercise actual current-record evaluation and Coordinator reservations under one controlled task receipt, legacy narrow denial, unlisted operation denial, wrong case and ambiguous receipt shape. Results are not asserted here.

## Increment C: one issuer-defined task lifetime (Q6)

A protected task/1 current-admission receipt may explicitly include authorization_expires_ns, equal to the registered task's original authorization expiry (null only if the real issuer explicitly chose no expiry). The policy must explicitly declare submission_window_expires_ns null, with no separate window authorization. No inference from absent or expired old windows, no automatic renewal and no change to original grant bytes. Legacy receipts and independent fixtures retain their old windows. Enrollment, registration, submission and read-only progress consume the same lifetime decision; the existing task-expiry watchdog and submission count stay in force. This removes the separate time gate for explicitly issued task-lifetime policies, not standing node delegation or migration of legacy grants. Tests cover real controlled registration and submission, expired/missing/mismatched grants, original quota, and rejection of unnecessary renewal. Actual commercial field evidence remains pending.

## Increment D: independent task expiries and read-only historical deployment separation

A queue of explicit task-lifetime policies may contain independently issued expiry times; legacy common-window queues retain their original consistency checks. Each task still rechecks its own expiry and integrity before dispatch. LocalPolicy separates observed current interpreter/source identity from immutable historical pins for observation-only access. A mismatch reports a technical deployment issue, not a permission error; read-only history remains available, while writable domain opening, native execution and submission still reject incompatible or observation-only execution handles. This is not yet cross-version runnable inheritance: a trusted deployment replacement contract and phase qualification are still needed without resource reapproval. No live Worker peer checks were weakened.

## Remaining integration

Use actual protected existing grant or one genuine new standing delegation if scope is narrower; do not migrate an expired or fixed grant by inference. Reuse Coordinator and original Native Clock, not a new authority store. Deployment change is technical evidence; preserve trusted execution provenance and OS checks. Resource conflict analysis must use actual allocation; no invented resource IDs. Reuse PR64/65 measured-call/release contracts and PR59 verified recovery where compatible, not entire stacked branches. Issue #63 interpreter redirector is a deployment issue, not missing permission. B01 remains NOT_RUN; later use genuine approved test scope, two normals and one stop, save/reopen and QoI readback, original evidence. NATIVE_VERIFICATION_PENDING.

# DT-020 — confirmed recovery requirements and traceability (2026-12-09)

## Constitution / confirmed decisions

The user confirmed Q1–Q6: automatic normal recovery within existing valid administrator authority; release after proven native termination even if science failed; actively seek evidence for unknown execution and isolate only its resource; permit removing redundant code; prioritize real execution with necessary safety; migrate registered strict historical policy only through formal authorization. No new authority, ledger, signature service or per-run development gate. Preserve original operation/claim IDs, raw history, independent scientific review, multi-agent, cumulative native-solve budget and 14,400-second hard cutoff.

This records the confirmed requirement, not site enrollment, a policy migration or a new grant. Existing registered constraints remain until formally migrated. No PC10 action.

## RTM (source baseline dc05e9a; incomplete historical sweep)

| User decision | Production boundary | Conflict / acceptance | Current work |
|---|---|---|---|
| Q1 | Runtime._queue_job, _finished, Coordinator.release, native_execution_bridge.reconcile_reserved | Never-started local evidence plus fenced original launcher allows next authorized operation without repeated human action | Immediate executor failure and transient cancellation repair; native launching recovery primitive with existing authority; automatic trusted observation of orphaned reserved claims still open |
| Q2 | shared_guard.check_history, NativeExecutionBridge.finalize, persistent_native_clock | Scientific FAIL independent of verified native termination and clock settlement | Linked historical claims already use ledger; generic unlinked failure cannot prove termination; actual terminal evidence acquisition remains open |
| Q3 | Coordinator single_claim and registered roots, current_resource_admission | Unknown cannot release; unrelated resources proceed | Existing per-domain ledger retained; cross-root legacy attribution not yet remediated |
| Q4 | canonical Skill, SPEC-007, historical recovery CLI | No per-job human signature by default; no silent downgrade | Development contract changed, existing strict production policy not migrated |
| Q5 | verification model and controlled/native acceptance | Positive next operation, not departure/expiry/CI alone | Controlled regression added; formal and field acceptance separate |
| Q6 | pc10_native_entry.recover_native_operation, original recovery trust | Existing policy migration must use actual authorized owner and immutable original bindings | Not implemented; no fabricated migration |

## BDD acceptance scenarios

- Given an admitted shared reservation and executor rejection before worker admission, when scheduling returns an error, then preserve original failed manifest and release the reserved claim; a new operation can reserve.
- Given cancelled Future and one transient manifest failure, when cancel returns, then persist cancellation and release once; repeated readback preserves original history.
- Given an original native launching claim, matching reserve clock event, an authenticated phase-bound never-started observation, zero surviving owned processes and fenced original launcher, when the existing recovery authority settles it, then retain original launching history, append never_started and release; zero solve time is derived from the evidence, not a reset. Identical recovery is idempotent.
- Given no trusted phase evidence, running or remote unknown, mismatched claim/run/phase or unfenced launcher, then retain claim and reject conflict.
- Given a registered strict policy, ordinary recovery changes must not silently relax its original authority. Formally authorize a replacement policy against the same original state first.
- Given actual native termination and failed QoI, then resource release and science FAIL are separate; no approval merely for the failed science. Requires trusted terminal and clock evidence, not a failed status string.
- Given a different independent resource, old failure must not obstruct unrelated admission; verify with separate real resource scopes, not a reset ledger.

## Development method

Spec Kit-style constitution/specification/plan, Trellis Brainstorm confirmed answers, bidirectional RTM, BDD and SRE toil analysis are applied as development methods, not installed or invoked third-party CLIs. Each new guard needs a user decision or demonstrated essential invariant and a positive progress test plus negative safety test. Compare v0.4.0 (6cf6355), v0.6.2 and PR58 source/actual traces before claiming equivalence. Do not infer v0.4.0 safety from higher field throughput. The complete PR36–58 provenance audit and production call graph remain open.

The current model ReadyProgress and RunningProgress only prove state departure. No stronger universal liveness or live native success is claimed. Candidate tests are not Windows process observations or live authorization.


## Additional controlled recovery model

RecoveryLifecycle.tla / .cfg are an abstract one-claim model of pre-start fencing, actual native start, unknown execution, observed terminal evidence, clock settlement, release and subsequent authorized submission. The existing verification release gate invokes TLC for both models. Conditional recovery progress assumes the original trusted observation is available and the modeled settlement/release action is weakly fair. A permanently unknown process need not progress. Continued next-operation admission assumes authorization and budget remain valid. This is not a refinement proof of Windows code, not a claim of real observation or policy migration.

The scheduling admission latch prevents a worker queued before submit() raises from entering native execution. Controlled regression calls that stranded callback after the failure and requires zero native invocations and preserved release evidence.

CI on 1120bda found a cancellation test fixture without the original runtime_id; the coordinated readback correctly rejected that identity mismatch. The fixture now supplies the production binding, and coordinated readback separately reports original failed status, native lifecycle and released resource. A failed scientific/operational record remains failed. No relaxation of the existing history or identity checks.


## Local OS-backed pre-launch recovery

Ordinary trusted shared Runtime admission now captures a host-scoped process birth identity in its original Coordinator request. It observes original process exit at the next admission and releases only a still-reserved ordinary shared claim using the existing transaction. No startup or metadata-read release, no additional approvals, and no new database. The transaction rejects a competing launching transition; the original launcher cannot later enter native execution through a released claim. The original manifest is not rewritten. The next operation still passes the original history, resource and budget gates. Legacy unbound identity, live/remote/unknown process, any launched phase, and existing strict policies stay unresolved. Windows machine identity assumes the existing enrolled cooperating local domain has unique actual host identity; Linux is same boot and PID namespace only. An actual subprocess regression exercises the real queue entry and OS readback, not a synthesized termination verdict. No claim about strict production Native Clock recovery, old unbound jobs, or commercial solver field acceptance.

## EDR-002 — already-released history and new-case admission

The ordinary Runtime used to stop at `UNRESOLVED_RECOVERY_JOBS` when an older case's manifest restored as pending even though its original shared claim already carried a terminal release. A real child process and a temporary SQLite Coordinator reproduced the block at the queue entry. Reuse the PR59 exact release association for this terminal case and verify it again inside actual reservation. The original request, owner, root, job, operation, and case must agree. The original manifest and in-memory status are retained. Missing evidence, same or unknown case, drift before reservation, and enrolled strict policy remain fenced. A separate enrolled resource can admit and run its own callback while the first resource keeps an active claim. This verifies Q2, Q3, and Q5 at the controlled Runtime boundary. No new proof or authorization is issued, and ordinary work cannot settle a native claim on a callback result. Commercial validation and identification of the PC10 incident producer remain separate.

The strict path also had a restart gap after a complete terminal clock commit but before the final Coordinator release. The PR59 implementation (02942a2, 7a4a7cf) and restart regression (35ed003) are carried onto this candidate. Injecting a failure at the actual SQLite release boundary leaves the original claim and its settled forty-second interval. A fresh Runtime verifies the original terminal proof, protected summary and reopened artifacts, then finishes the same release through the existing terminal verifier without opening new reviewers or launching another worker. Replaying the recovered state is idempotent. A changed summary still fails verification. In a controlled save-error case with a solver return but no authenticated terminal event or protected summary, restart still reports `HOLD_ORIGINAL_NATIVE_OPERATION`; this replay does not settle that distinct case or produce a comparable result.

## EDR-002 — saving failure after a confirmed solver return

The strict owned Worker adapter previously raised from save before consuming owned Job Object terminal proof, even after recording the original solver end. Preserve the save error and stop only the original owned run. The existing bridge now consumes the actual terminal proof and existing independent verifier for the failed-save path, then appends the terminal phase and releases the same claim. The protected summary explicitly contains the failure, zero comparable artifacts, and no QoI. Readback archives one failed run with blocked numeric acceptance. A lost release after the failed-save terminal commit can use the same replay, and a denied terminal verification or missing solver end remains held. Existing normal saved summaries retain their shape. Site acceptance of the failure summary by the enrolled live verifier and actual COMSOL failure recovery require field evidence.

The additive project integration regression exercises this through the controlled independently signed service boundary: the first candidate fails to save, the second approved candidate takes the same Native Clock and completes, and the two original releases consume eighty seconds in total. Original failure and second result stay distinct on readback. This does not validate a production verifier deployment or a vendor process.

The same settlement path also handles an explicit failed solver return. The worker sends the original nonce and start/end evidence with the failed return phase. The host emits a distinct solver-return exception only after observing that frame and passing its return observation to the bridge. No save is attempted on a failed solve. An owned exit and the original terminal verifier are still required; missing replies, mismatched identities, or a missing end do not become a settled run. Solver failures and save failures remain distinct in the archive and readback, with no comparable artifacts or QoI.

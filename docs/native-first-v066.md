# v0.6.6-dev Native-first execution candidate

Status: offline route selection implemented; all new native deployment, adapter execution, hard-stop and scientific verification NOT_RUN. This contract changes route preference, not the authorization model. No production migration, solver launch, or automatic merge.

## Route selection and historical reuse

A00 freezes the original task, solver, input ledger, requested operation, QoI, case clock, approved plan and artifact identities. A01–A03 review paper inputs, installed-version documentation and physics; A04 is sole native writer for strict multi-agent tasks; the approved baseline has a single actual executor; A05 monitors actual job/process state; A06 proposes bounded repairs; A07 independently accepts; A08 records original artifacts and TRACE; A09 designs experiments. Existing independent vetoes, resource guard, original journal, cross-host fencing and cumulative four-hour hard cutoff (when required) remain in force. No duplicate journal or parallel authority.

| Operation | Fluent preference | COMSOL preference |
|---|---|---|
| Saved solution readback | Matching case/data plus extraction recipe | Matching MPH plus extraction recipe |
| New build through solve and extraction | Direct PyFluent | [Official Java lifecycle](comsol-editable-native.md), then other verified native providers |
| Fresh replay / batch solve | Journal/Batch, then direct PyFluent | Existing admitted Batch or MPh replay |
| Build/inspect or dynamic editing | Direct PyFluent | Direct Java/MPh |
| Fallback | Official PyFluent MCP | Existing Paper2Simu COMSOL MCP |

Selection is task-specific, not an obligation to try every route. An approved fresh replay cannot be replaced by old figures. Archive restore, zero-iteration readback, fresh replay and scientific verdict are separate. Hash original bytes, verify actual solution/dataset identity and extraction definition; never infer a passed paper metric from a file or exit code. A08 keeps original run, paper/case, solver build, recipe and extraction hashes, dependency manifest, job identities, output and log hashes; A07 checks source and actual QoI.

## Candidate interface

Run `python -m server.native_first INPUT.json` using host-observed inventory. See `tests/test_native_first.py` for synthetic examples. Report selected solver, operation, A04 writer, original job state, independent veto status, persistent Case Clock phase and remaining seconds, hard-deadline requirement, and route observations (state, exact operation set, evidence SHA-256, actual isolated hard-stop capability). For saved solution, supply allow_reuse and expected/observed input, recipe, solution, extraction SHA-256 and solver build. A route switch requires review and verified released original job. A planner candidate is NOT an authenticated receipt or launch permission; CLI cannot execute a solver.

## Native host adapter enrollment (required before live use)

- Fluent: obtain installed-version documentation, actual licensed executable/environment, Journal syntax and dimension/precision/parallel settings, and direct PyFluent API/schema. A04 retains the reviewed Journal or Python source, immutable input copy, exact argv/working directory/environment fingerprint, actual PID/creation identity, session, job receipt, raw logs, case/data and postprocess receipts. No shell expansion or arbitrary script from a paper or untrusted file. Existing local fluent-2022r1-autonomy is a potential implementation source, not bundled or approved; acquire and review original files first.
- COMSOL: retain existing isolated Batch implementation (server/isolated_batch.py, server/isolated_runtime.py) and MPh/Java API patterns. Direct native integration must use the same admitted original Case Clock, immutable MPH snapshot, job identity, resource claims and independent verification, not simply invoke the executable outside that protocol. Reuse established isolated executor only in its verified deployment scope. Do not confuse shared JVM with a verified isolated stop route.
- For either family the operator verifies applicable executable/API version and method evidence, actual sole writer and resource domain, immutable recipe and input bytes. New strict routes require dedicated A04 OS identity/ACL and independent authority; a compatible approved baseline retains its existing actual provider authorization. Check vendor licensing and actual preflight. Require original operation reservation before invocation, actual native receipt afterward, independent stop/ownership evidence and new result hashes. Integrate with existing ReviewAuthority, journal and fencing rather than inventing a new launch permission. The host must verify these facts independently; JSON flags are not proof.

MCP is fallback only. Absence of MCP catalog does not block an independently enrolled native route. If a launch may have occurred, HOLD and reconcile original operation/PID/session/job before considering another lane. No fallback on a running/unknown job, independent veto, scientific mismatch, exhausted clock or missing license shared by both paths. No GUI or sandbox bypass, global kill, budget reset or unapproved new solver.

## Acceptance plan

L1: offline routing, malformed/mixed solver inventory, stale historical identity, unknown jobs, veto, hard-stop absence, switch review and no false native claims. L2: ordinary host actual identity, adapter enrollment, canonical journal and provider evidence. L3: isolated licensed Fluent and COMSOL fixtures: saved solution readback with zero solves, fresh replay, dynamic modification/readback, process-tree deadline stop and restart/reconciliation. XH: original clock and resource fencing across hosts; no duplicate launch. Retain actual reports and distinguish NOT_RUN from FAIL. Include R9 archived evidence as historical only. Do not claim RM11 tool migration until its source and replay tests are available.

Controlled comparison: same frozen paper/case/version/resource/time and held-out plan; compare raw Codex vs Skill and no-history vs history, independently judge QoI error, time, intervention and evidence completeness. Preserve existing acceptance thresholds as specified by the reproduction task.

## RM11 intake increment

See [RM11-derived Fluent and COMSOL replay intake](fluent-native-provider-candidate.md). The archived HDF read and fixed Journal binding are implemented; the shared dependency manifest checks named bytes for both solver families. COMSOL candidate binding calls the existing command builder. No new launch authority or claim of actual new-solver execution follows. Historical RM11 native runs are method evidence only; do not relabel them as v0.6.6 native acceptance.

COMSOL direct saved-scalar candidate is now implemented using MPh on an independently enrolled dedicated client; no fresh solve or save, explicit solution/dataset identity, reviewed expression and unit. Native validation remains NOT_RUN.

## PC10 contract differences

See [production follow-up](pc10-production-followup-v066.md). Native and MCP lanes share actual applicable writer permission, original resource/history and immutable case-budget requirements; A04 isolation is mandatory on selected strict endpoints. An elapsed-wall-time route is not automatically compatible with a native-solve-time contract. Offline projections do not satisfy production hard-stop gates.

S04–S07: [PC10 production infrastructure candidates](pc10-s04-s07-integration.md) add a common trusted-host endpoint and Native Solve Clock. Route planning must explicitly declare NATIVE_SOLVE_TIME and verified persistent phase stop; no implicit production enrollment.


## Execution continuity clarification (S15–S21)

See [execution continuity](execution-continuity-v066.md). Strict independent-signature/host infrastructure applies to selected strict tasks and endpoints, not every explicitly authorized compatible baseline single-executor task. Ordinary baseline operations can use the established provider without the experimental reviewer service; real read-only specialist advice is optional unless required by contract. Never downgrade a strict task on failure, disable a resource guard, disregard a veto or hold, duplicate an unresolved job or relax a required deadline. Separate build/readback from solve-only gates. The new continuity planner and worker preflight are diagnostic/advisory only; no new production approval or native solve adapter.

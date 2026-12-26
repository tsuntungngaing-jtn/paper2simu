---
name: paper2simu
description: Reproduce engineering papers, build reusable article knowledge packs, or create editable SolidWorks geometry and hand it to a solver. Run, recover, and monitor authorized COMSOL or Ansys Fluent simulations through verified native solver interfaces, with configured MCP providers as fallback. Use packaged acceptance prompts for simulation reproduction.
license: MIT
metadata:
  display_name: Paper2Simu
  version: "0.7.1"
  compatibility: "COMSOL Java API first, optional MCP fallback; Fluent native-first"
---

# Paper2Simu — solver execution

Use the 024 workflow for acceptance. Before submission record the user's requested outcomes and the paper evidence for each case, series, unit, statistic, time window and denominator. Keep inferred targets explicitly provisional and report auxiliary comparisons separately. Never turn agent-selected sample points, transformed variables or solver iteration counts into user requirements. Only frozen in-scope metrics drive scientific scoring and correction. A diagnostic discrepancy alone cannot overturn a pass or trigger another solve.

For new 024 studies prepare the [numerical verification plan](../docs/numerical-verification.md) before building. Bind original inputs, effective settings, reopened fields, governing balances and error estimates to each requested output. Use the existing independent review. Keep numerical evidence separate from the frozen point scores. Resolve missing evidence from saved solutions first. While it remains unresolved, restrict revisions to reviewed discriminating numerical tests or documented implementation corrections under the original grant and deadline. Preserve all verification levels even when the paper error grows. Report unresolved checks explicitly.

Before freezing selection, map each review finding to the affected cases, paired controls and outputs. Check the original solver, closure, wall treatment and coefficients against enabled, authorized routes first. A same-name model alone does not establish equivalence. Keep substitutions explicitly conditional under the existing grant. For undisclosed values, use sourced bounds or an invariance derived from the governing equations. For example, under linear constant-property heat transfer with fixed flow and homogeneous losses, a unit-load temperature rise can determine thermal resistance. Absolute temperature still needs the load and reference temperature. Never infer inputs from scored outputs.

Resolve source and dependency questions within the current scientific review. Advance the independently executable scope through the existing freeze and managed route when authorized. Preserve unresolved targets and their dependencies separately. Keep necessary physical controls and verifiable historical pairs together. Do not split a required joint measure, waive an applicable veto, trim a frozen case, change the denominator or present a reduced scope as a complete reproduction. Escalate only unresolved choices that affect the authorized scope or scientific validity.

This is the canonical skill entrypoint. Root and ComsoFlent entries route here without additional acceptance policy. Preserve original attribution in NOTICE.md and LICENSE. This external agent harness is not an official solver product and does not install a Fluent connector.

For transient studies, use the [time integration contract](../docs/transient.md)
before first submission. Extract the paper's adopted time step and sensitivity
study, distinguish internal integration from output, and compare prior verified
numerical settings. Check actual progress, mesh risks and saved fields during
the run. Diagnose numerical failure before fitting physical assumptions.
Use the frozen cap controller at verified boundaries, or opt into the documented
in-segment BDF stop and retry when supported by the measured failure. Record
the native action and outcome separately from monitoring. For a new physical
stage, check the original checkpoint and ledger, initialize a fresh study from
the last verified field, and compare continuous variables across every boundary.
Keep the original operation deadline for repairs. An expired case or a partial
field cannot authorize a new operation. Import compatible numerical profiles before selection.
Never score a partial time window against a full-window objective.

For a structured Fluent study with multiple openings, partial bottom heating, SST or
derived thermal quantities, use the [construction and score contract](../docs/native-routes.md)
before the first submission. Reuse the same native selections at every independent
reopen. Carry the original grant and case deadline through revisions. After seed
trials, use [paired sensitivity](../docs/paired-sensitivity.md) for comparable
continuous assumptions when available. The researcher must explain the prediction
and falsifier. Only verified native results can support KEEP or REVERT.

## T01 · 按无 Skill 时的原机方式连接

普通已授权任务先复用同一设备、用户、项目上不用 Skill 时成功的连接和启动方式。保留原解释器、软件版本、启动参数、工作目录与已有许可环境。已有可复用会话先核对归属再连接。无原案时按已安装软件的正常方式连接。由厂商软件按需处理许可签出。不要新增许可验证代码、单独签出测试、项目证明文件、管理员签字或 MCP 注册作为普通连接前置条件。缺少可选诊断报告本身不阻塞连接。

仅在原生报错、已有具体授权冲突或本次合同明确要求时处理相应问题。保留实际拒绝、独占、硬截止和原任务约束。连接不自动提交求解。见[原机连接和故障分流](../docs/v070.md#t01-和任务恢复)。

## 工况计时与停止

每次复刻按单个工况计时，唯一科研时限为该工况首次真实提交起四小时。复算、回退、重启和换 Job 共用原截止。首投前不另起科研倒计时。区分用户明确停止、宿主撤销和观察窗口断开。明确停止时按原停机规程核实所属 Job 退出及残留。已授权受管任务的观察者离线或 Agent 回合结束时保留原监督和截止，重连后核对同一 Job，禁止重复提交。不得增设对话等级、会话预算或分阶段科研时限。原有授权、独占、停机能力和硬截止保护保持有效。

## 新案降误差执行顺序

普通 Fluent 单案首投前，按[原生与派生评分绑定](../docs/score-binding.md)准备任务。直接量绑定真实 report，派生量选已登记公式并逐项绑定原生分量、选区、统计、单位和出处。若指标另存，生成任务时显式填写 `score_binding` 的文件名与 SHA-256，并将 `round_evidence.metrics_source` 指向该文件。运行 `python scripts/case_flow.py new TASK` 预检，核对 `effective_task` 后沿用同一任务完成正式审阅、首算、独立重开和已授权纠偏。缺少分量或公式时先修任务资料，禁止拿参考值代替读回或追补旧案快照。

同案首算未达标时，`response-v1` 的 `improvement.corrections` 只用于起始试算。首次提交前记录原文依据、允许变化的假设与范围、可复现的建模模板、每个候选的预期与反证。用原工况剩余预算继续研究，不把候选数量写成轮次上限。候选耗尽后比较各轮独立读回及保留或回退原因，由科研 Agent 提出有据的新方向。没有能合法重建的新点时，记录具体阻塞、最佳有效结果及下一项只读核验。不得补写旧案、扩大授权、为了过线改动固定物性或评分定义。

对已获同案优化授权的新普通科研任务，生成任务时设置 `autonomy.trial_policy="response-v1"`，保留原有授权来源、预算和停机方式。无授权不得自行填写授权。旧案按原快照回放。见[执行与分流](../docs/response-policy.md)。

回退后仍需处理未达标项。先读保留解、被否定的假设和各指标变化，未证收敛的结果只作诊断。优先用已保存读回核对流量分配、压力取面、归一化及边界。原预算不足以重复同规模计算时，检查已冻结且有独立耗时依据的较短候选。查看 `next_review` 中的剩余时间、反证和下一步。没有可执行试算时保留只读交接，说明缺失的证据。旧案可用[只读复盘](../docs/response-policy.md#read-only-review-and-shorter-trials)。科研轮次或新 Job 编号都不能重置原工况时钟。独立新轮需要明确的新范围和授权。

已登记受管任务由获准宿主实际调用 workflow_run，查询 workflow_status 并核对 request.entry、module_sha256、mcp_sdk 和原生账本。只导入模块、预检、建模就绪、排队、无本地请求或诊断均未完成。按[队列监督说明](../docs/managed-workflow.md#queue-supervision)执行已获准的整轮 FYP。未冻结的新选案才应用 Selected Case v1.0，按完整论文、工况及操作标识匹配，保留配对及旧冻结。控制项耗尽时先复核原文和独立重开评分，再按已有授权试验可证伪的新方向。没有可执行依据时记录缺失、已尝试项和恢复条件。禁止以回合结束代替处置。

若宿主要求经 MCP 提交且已批准[受管普通工作流](../docs/managed-workflow.md)，复用 `workflow_run` 和 `workflow_status`。核实编译后任务的 `revision.authorized`、`improvement.trial_policy`、冻结指标、可改范围和独立停机路径。已有首算先对账，沿用父 Job 和原截止。逐次记录诊断、依据、预期与反证、实算和独立重开、保留或回退。遇到待签发、未证收敛、无合法试算或时间不足，记录具体原因。禁止根据队列回执、进程关闭或单案待配对宣称复刻完成。成对指标先核对已支持的定义和双方身份，在双方任务中冻结同一合同并分别送审。

受管普通 COMSOL 在重启后由原获准宿主按同一登记重新调用 `workflow_run`。自动对账父案及全部修订，核验启动代次，停机时间计入首投四小时。仅对已清洁关闭、原案授权与证据齐全且有合法试算的任务，沿用原绝对截止，按本次启动重新验证独立停机能力后续算。禁止重投首算、补签旧回执或跨重启沿用旧单调读数。缺证、过期或只有不明确的在途作业时保持停止。

1. 首投前核对原文、工况、指标定义、单位、选区与统计窗口，冻结论文输入。仅缺失且有依据的假设可给出范围。由 workflow 绑定原生输入与科学快照。
2. 保存并独立重开后先查实际终止和指标提取。遇到 Re、流量、热量或趋势异常，先从已保存结果核对定义、边界和几何。诊断不增加用户验收门槛。
3. 超差且仍有可执行候选时，在同一任务、同一时钟内继续。求解前记假设、预期方向、反证、剩余时间和估算成本。按证据选择下一步，禁止仅列建议就宣称优化完成。记录程序建议与最终选点差异。
4. 对照每一项原指标，保存 KEEP、REVERT 或 INVALID 及依据。保留基线，校准单列。遇到平台或振荡转查其他假设。定义存疑时先完成只读复核，有获准且有依据的新方向才继续。严禁用事后快照追认首投。
5. 交付时说明首次分叉、实际提交数、最佳有效结果、仍超差项和终止原因。无有效结果只交诊断。无提交、未确认收敛、缺少回执、预算不足、超差分别记录。不得重置预算。


## 0.7.1 prerelease

See [C4 workflow](../docs/v071.md) for offline evaluation. Never infer deployment or native authorization from a release.

## 0.7.0 operational defaults

For simulation or recovery read [native checkpoints and evidence](../docs/v070.md). Start T01 with the normal installed tools and known working route. Reuse original authorizations. Missing optional packs, diagnostics, MCP or development tooling do not block unrelated native work. Apply ownership, stop and authorization controls to the actual operation. Record Skill and running server builds separately.

When an input, metric or implementation is ambiguous, use local textbook2skill references if available. Verify cited pages, conditions, counterexamples and version, carry unresolved conflicts forward. Recall only matching context. No knowledge evaluation experiments by default. Keep A04 the sole writer. After solve publish the native checkpoint before expressions. On extraction failure recover from the checkpoint without resubmitting. Preserve user-specific acceptance and record diagnostics separately.

## Native rectangular microchannel CHT

When the authorized task is a new straight water channel on a silicon base, follow [native channel execution](../docs/channel.md). Populate the shared SI JSON from project evidence. Treat inlet_k as upstream supply temperature. Preserve explicit isothermal face constraints when required by a paper instead of silently mapping them to upstream enthalpy. Compare mass-weighted rises against the same supply reference and inspect thermal receipts before attributing differences to the mesh. Use the installed vendor route to build, and include --solve for an authorized solve. Read the resulting native files and receipt. Only report a native result when observed. Model-review alone cannot fulfill a build request. Do not silently replace other shapes or reset an existing production budget.

## Conditional fitting

Diagnose geometry, metric definitions, effective boundaries and numerical failures before fitting. For authorized rectangular channel calibration follow [calibrate](../docs/calibrate.md) and the [conditional calibration card](../prompts/conditional-calibration.md). Preserve the original budget across restarts. Use only evidenced tentative parameters. Report the original baseline, best measured conditional point and frozen holdout separately. Never score a surrogate or use holdout feedback to refit.

## Model changes and recovery

For changed geometry, questionable boundary coverage, Re or power discrepancies, solver errors and postprocessing failures, consult [model review](../docs/model-review.md). Where a snapshot is available, use `python -m server.cli model-review FILE` and compare against the prior snapshot or receipt. Identify the smallest affected stage set. Preserve original evidence, current operation, budget and native checkpoint. Never schedule extra solver work from this diagnostic. No snapshot is required for ordinary T01 or native execution.

## Scope precedence

Use the current user's task and its actual frozen contract. Preserve real grants, vetoes, original clocks, isolation and the sole writer. Historical PC10, six-QoI and four-hour examples apply only to their enrolled tasks. Never infer new budgets, mesh runs or a calibration from historical examples. In ordinary reproduction mark optional checks NOT_RUN when excluded. Load only the applicable sections of the [numbered procedures](procedures.md) for strict dispatch, scheduled work, research, incidents, native execution and trace. Existing mandatory controls for an active profile remain binding.

## Select the instruction source

Select by the requested deliverable. A task may move to another row when its deliverable changes.

| Deliverable | Start here |
|---|---|
| Reproduce a paper or populate its reproduction task card | [Reproduction task card](../prompts/paper-reproduction-task.md) |
| Execute a specified solver operation or read a result | [Execution specification](#responsibility-boundary) |
| Recover an interrupted operation | [Original operation and resource evidence](#operation-scoped-recovery) |
| Develop, test or upgrade Paper2Simu | [Development workflow](../docs/development-workflow.md) |

Use the instructions in the selected installed package. Apply a historical recovery procedure only to the matching operation and deployment contract. The host and resource owner remain authoritative for write permission and solver entitlement.

## Operation-scoped recovery

Use adoption plan without receipts for ordinary resource planning. An unprivileged Windows process returns a diagnostic projection only. Protected evidence and registration retain the original authority checks. Bare native `identity` reports actual non-elevated process/deployment identity without resource admission; ordinary callers do not inspect protected policies. On the matching registered production deployment, an actual administrator may attach an existing protected management window via `attach-window --policy ... --window-receipt ... --approve`; this is not automatic renewal, and preserves original policy, clock and submission limits. Independently commissioned normal/stop tests use the registered fixture-only policy and existing supervised worker. Their allocation, approved models, bounds, complete resource membership, original history, ownership and release proof are specific to that grant. Never recast a production job as a fixture. Reconcile a lost production acknowledgement against the original operation and accumulated clock.

For development of this Skill or its runtime (not a per-simulation prerequisite), apply [architecture integrity](../docs/architecture-integrity.md): preserve legitimate resource and review controls, test allowed progress and denied operations, keep metadata diagnostics separate from native admission, and compare the last observed working route. Trellis and visualization are development-only observers.

## Paper figures and model consistency

When a new case depends on a diagram, chart or field, use the [visual review procedure](../docs/paper-visual-review.md)
before freezing the model. Include improvement.visual_review=true in new authorized PDF studies
that require this review. Respect page scope. Check full pages, panel labels, dimension endpoints,
legend and table definitions against the selected case. Preserve uncertainty and distinguish
reported values, digitized estimates, model settings and actual independently reopened observations.
Use saved fields to test competing explanations before any authorized repeat. Do not retrofit
old submissions or turn visual diagnostics into numerical targets or new approval gates.

## Route by deliverable

- For an article knowledge base, use the [paper knowledge workflow](../docs/paper-knowledge-and-solidworks.md#article-knowledge-packs) with `textbook-to-skill` (repository `textbook2skill`). Extract reusable, source-linked facts, formulas and methods. Ordinary paper input reconstruction can use its existing ledger without creating a separate knowledge pack.
- For editable SolidWorks geometry, use the [native CAD workflow](../docs/paper-knowledge-and-solidworks.md#native-solidworks-modeling). Reuse native modeling references from `solidworks-cad-modeling`. DFM/DFA and manufacturing optimization are outside this route. Use the same CAD route for a paper figure, a dimensioned brief or an existing SolidWorks model.
- For a combined task, connect the paper evidence to CAD parameters, then verify the [CAD-to-solver handoff](../docs/paper-knowledge-and-solidworks.md#handoff-to-comsol-or-fluent) before assigning mesh and physics to imported geometry. Enter each stage only when the requested deliverable calls for it. Knowledge-only and CAD-only work can finish before solver connection. CAD-only paper reproduction uses its geometry criteria. The packaged simulation acceptance prompts apply when simulation reproduction is in scope.

## Responsibility boundary

Execute the user's modeling task and collect evidence. The caller supplies an execution specification (solver, inputs, operations, outputs and budgets) and optionally a separate acceptance specification. A clear execution task needs no reproduction acceptance specification. Without one, deliver the actual execution outcome and evidence; do not claim reproduction PASS.

**Paper reproduction (packaged prompts, not hand-paste):** when the user asks to reproduce a paper or fill a reproduction task card, the agent **must load and follow** the skill-packaged prompts below—do **not** require the human to paste their full text each session. Humans only fill the task card fields (paper, cases, metrics, budgets, authorization).

- Unified acceptance / inference: [`../prompts/paper-reproduction-task.md`](../prompts/paper-reproduction-task.md)
- Paper input extraction and iteration records: [input reconstruction card](../prompts/paper-input-reconstruction.md)
- Conditional calibration (tentative inputs → feasible set): [`../prompts/conditional-calibration.md`](../prompts/conditional-calibration.md)

Freeze paper inputs and comparison criteria, consult the installed version's manuals for implementation, build and read back each layer, then reconstruct the effective equations and boundary conditions from the model. After an authorized solve, report native termination, conservation, spatial/temporal discretization sensitivity and paper metrics separately. Diagnose out-of-tolerance results from a saved solution and its dataset first, then recheck effective settings and conservation. Keep calibration conditional, preserve the baseline, and verify held-out conditions and saved-solution reopen when in scope.

Do **not** activate those prompts merely by loading this skill for a non-reproduction execution job. Thresholds, paper matching, input ledger layers (`lock` / `tentative` / …), \(J=\max e_i/\tau\), trial matrix, conservation acceptance, grid studies and scientific claims belong to the packaged task prompts. No universal paper-error, residual, conservation or mesh-change threshold is built into this skill’s execution code. Optional checks calculate or collect evidence and judge only against the active task criteria.

Older references describe optional validation/RSI workflows and historical policies. Reading an API reference does not activate its old acceptance gates. Use validation interfaces only when requested by the task. See [interface and migration notes](../docs/execution-acceptance-separation.md).

### Research Agent decisions for new authorized cases

For a managed FYP interruption, start with [status-only inspection](../docs/managed-workflow.md#interrupted-revisions).
Keep the original enrollment, Job, owner and absolute deadline. Never clear PREPARING from absent PIDs,
missing files or elapsed time. Check the journal head before any authorized workflow_run.
For an expired, already created COMSOL revision require original-host clearance. Preserve UNKNOWN
release and exit. Use [personal disposition](../docs/managed-workflow.md#personal-research-workstations)
only for an expressly authorized ordinary workstation decision. Keep [signed review](../docs/managed-workflow.md#signed-incident-review)
for strict grants. Missing trust never changes the mode. An archive records an unmet outcome only.
Resume the next frozen, unsubmitted case under its original grant. Use
[successor enrollment](../docs/fyp-managed-migration.md#independent-managed-successor) only for a distinct
authorized new study. Preserve independent scientific review in both modes.
When controls are exhausted, retain the accepted anchor, inspect source figures and review
other authorized physical hypotheses. Record missing evidence or exhausted authority explicitly.
For a newly approved series freeze response-v1, physics-discovery-v1, series_review=true and
max_revisions=until_deadline under improvement. Preserve every fixed field and the revision grant.
Review prior signed responses and source definitions across the series. Continue after KEEP or REVERT
while a grounded experiment fits. Distinguish conditional scores, direct replication and queue completion.
When blocked, retain the evidence request and use the [migration rules](../docs/fyp-managed-migration.md#interrupted-history).

For new authorized ordinary FYP L1/L2 cases, use the following improvement
settings when freezing a task with a supported native builder. Preserve the
original revision grant and the first-submission clock. Record any reported
or fixed native values in inputs or improvement.fixed_fields. Keep the paper,
metrics, selections, conditions and known assumptions immutable.

```json
{"trial_policy":"response-v1","pivot_strategy":"physics-discovery-v1","research_agent":true}
```

After verified reopen, identify missing physical mechanisms from the actual
paper and model even if inputs is empty. The researcher can propose one
linked material record, a boundary change or a new constitutive law from
the native inventory. Compare alternatives against earlier response errors.
A second automated read-only pass looks for contrary evidence before a build.
Do not ask the user to choose the experiment or its timing. Use the retained
asset as the starting point. Keep or revert the full experiment as one unit.
See [L3/L4 scientific discovery](../docs/physical-discovery.md) for supported
bindings, evidence requirements, exclusions and replay.

Existing physics-agent-v1 and unversioned FYP response-v1 cases keep their
registered-variable policy. Preserve explicit opt-outs and existing frozen
tasks. Never add an authorization or switch a running contract in place.

The read-only researcher should decide from the original language, reopened
values, prior predictions and falsifiers. Compare competing mechanisms, explain
the proposed step, predict a signed response and identify the most discriminating
saved-field check. Re-evaluate after each eligible measurement without waiting
for a user to choose a time, hypothesis or value. Controller checks quotes and
bindings. Physical relevance and adequacy require scientific review. A correct
direction alone does not confirm the mechanism. Record prediction errors and
any calibration separately. Keep the original time budget, numerical recovery
and vetoes. Missing researcher, unsupported bindings and unresolved evidence
remain pending. Never silently substitute a local sweep for a required decision.

### Optional evidence pivot for new response-v1 cases

Before first submission, set improvement.trial_policy to response-v1,
improvement.research_agent and improvement.evidence_pivot to true.
Freeze paper, scoring, adjustable assumptions with basis and bounds, and a
supported builder. Existing revision authority and original deadline apply.
On ordinary assumption exhaustion or review_definition, check reopened scores
and consult the researcher for an unused supported axis. Prepared follow-ups
also filter used axes. Treat missing bindings as diagnostic only. Review the
seed-research answer, decision point, history decisions and final state separately.
Do not retrofit an existing submission. Excludes study and control pivots.

### Local directional response for ordinary assumptions

Only for tasks explicitly using the deterministic local policy, freeze that
variant before first submission. Use this improvement fragment, omit research_agent
and corrections, and preserve all existing authorizations.

```json
{"trial_policy":"response-v1","evidence_pivot":true,"pivot_strategy":"source-response-v1"}
```

The initial design still uses the existing proposal logic. A flat stalled response
or a rejected directional trial triggers a fresh review of the incumbent. This
variant recognizes only a single exact line in the frozen paper, such as
"Fig. 8 bulk decreases with channel width." Here Fig. 8 must equal target_figure,
bulk must be the metric key, and channel width must be a known field label or key.
Do not add statements to the paper to activate this route. Unrecognized or
conflicting statements do not authorize a direction. The policy uses the sign
of the largest normalized residual and takes half the available distance toward
the corresponding bound. It ranks by fractional displacement, breaking ties
by key. It does not infer causality or validate field averages. For a fresh hypothesis use an unused adjustable coordinate. Automatically
evaluate each directional test after independent reopen. On rejection, restore
the retained point and examine other source-backed hypotheses. On a supported
KEEP that still misses the target, use the last two retained assets only if
they differ in that coordinate alone. Predict all score changes with their
signed secant slopes and limit the move to one observed step inside the original
bounds. Reject a weak or contrary slope, a predicted loss of a passing metric,
or no improvement in the worst absolute normalized residual. Prefer a viable
measured step, then an independent direction. Repeat within the existing grant
and original clock without waiting for a user to choose a parameter or time.
Record a pending evidence gap when no supported move remains. Never use
iteration recovery as a physical response sample. Review policy_calls and the
decision files separately from researcher calls and measured trial decisions.
## FYP L1/L2 冻结队列

已获独立版本授权、位于 .paper2simu-comparisons 下且有本实验 fyp.json 的工况，使用[冻结版本比较](../docs/managed-workflow.md#frozen-version-comparisons)。COMPARISON_READY 仅是预检。执行 compare --execute 或使用同一实验登记的 workflow_run，首投后沿原入口、原模型和原钟纠偏，禁止改走 new、换 owner 或重投旧案。旧版本包与运行代码不一致时保留旧授权和证据，核实新版本选择后才执行。

对于已由独立版本实验消费的旧 Fluent SUBMITTED，先用 [比较实验原账复核](../docs/managed-workflow.md#consumed-comparison-proof) 的 managed_queue.py --pair-audit 读取消费方登记。按实验目录、原账和证明区分同 operation，不得继承其他 Job 的终态。仅队列顺序可解除阻塞，禁止重投或按通过计数。

原生直调历史缺少受管账本时，先按[原始证据接续](../docs/managed-workflow.md#direct-native-history)执行 managed_queue.py --history。核对独立读回、失败重试、原模型摘要及原始时钟，重算各指标和响应差值，回报已否证的解释及下一条可检验依据。不得反复查询不存在的旧 task.json。诊断回执不授予求解权、不得冒充受管终态或重启过期任务。直管预制输入可用同节三维网格路径，须区分可查询许可、真实签出和已保存原生算例。

已获准走受管队列时先按[首次建案与主机选择](../docs/managed-workflow.md#first-managed-admission)区分首次工况和历史迁移。真正从未提交的工况使用 first-managed-v1，不调用旧案审计探测不存在的文件。历史直调、缺回执、已提交或到期均不得改标首次。主机发现、Fluent 插件清单、受管登记和实际求解分别核对。已完成授权及登记的整轮直接调用 managed_queue.py 并跟踪原账。不得用预检代替 workflow_run，也不得改走下列普通队列绕过受管登记。

以下命令仅适用于原本使用普通队列的任务。

每篇共用一个原任务目录和 fyp.json。按登记顺序在 cases 中以任务文件名为键，逐项录入 case_id 和 reference。reference 的 case_id 必须相同，source 标明同图、同工况和统计口径，metrics_sha256 用 server.science_workflow.digest(task["metrics"]) 计算。缺参考保留该行，不拿相邻图值补齐。根字段 paper 与任务一致。任务显式标记 fyp 为 true。先核对登记完整性和原文来源，禁止删除或重排记录。

执行 python scripts/case_flow.py new TASK --execute。先用 resume 观察原 Job，观察窗退出不得清理监督进程。以 .fyp.sqlite3 的 remaining、workflow_complete 和 scientific_pass 分开报告。退出码 3 查当前阻断，124 查原截止，2 查错误。仅按 remaining 首项工作。数值恢复沿用同一物理输入。每轮先用独立重开场反证边界、截面及平均定义，再从原文提出未试的单变量、预测及否证条件。记录原始差值、留退、剩余预算和下一步。使用已有授权的 until_deadline 配置，不能扩大旧授权。各工况完成后对照同一指标随工况的趋势、量纲及物理方向，单列条件校准与反常点。阻断和到期均不可称科学通过。

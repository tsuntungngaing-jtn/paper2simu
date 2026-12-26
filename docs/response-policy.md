# 1220 Clinic · 响应驱动的同案纠偏

## 1. 任务与基线

以 PC10 科研复刻记录中 #75 的 e4c8155 为基线。仅面向普通 workflow 新案。未取得其他机器当前工作树、完整原始命令和任务 JSON，下表的现场信息来自历史记录，未把机器包摘要当作 Git 提交。旧版专用脚本直接调用厂商 API 时不会自动执行本策略。

## 2. 入口与任务生成

新案在已有授权的任务中加入 `autonomy.trial_policy = "response-v1"`。配置示例仅展示合并字段，不是独立任务，也不授予权限。

```json
{"autonomy":{"trial_policy":"response-v1"},"improvement":{"resolution":{"x":0.001}}}
```

resolution 可选，使用各变量原单位，按 CAD 或模型可实现精度填写。普通单案仍需已有 autonomy.authorized 或 revision.authorized 为 true，显式拒绝修订优先。现有已授权批次仍走原批次规则。旧任务不补写。对具备 plan 与 paper_file 的普通案，实际 CLI 为

```text
python -m server.cli workflow task.json --built --execute
```

仅在已新建输入且已授权时运行。分步的 --built 和 --execute 对带策略的普通任务调用同一编译器。study 简报首次生成仍用组合入口。compile_task 生成 ordinary-*.json，保留显式 max_revisions，默认沿用 until_deadline，填入 revision.authorized、reason、stop_receipt、ordinary_recovery 和 improvement.trial_policy。自动选 paired-v1 或 construction 的 study-v3。已准备候选和专用校准计划不切换。首投前由 science_workflow.run 写 submitted.json，绑定指标定义、输入摘要、物理设置、可调项、策略摘要及适用的论文来源。选区、时间窗需在指标定义中明确，程序不会猜测这些语义。

## 3. 流程与首次分叉

| 现场线索 | 首次可定位分叉 | 处理和验证 |
|---|---|---|
| PC7 021 B1-200 | 首投前无科学快照 | POSTHOC，只读，保留原账 |
| PC7 B1-300 | 有快照，迭代达上限，未确认收敛 | 不能从 REVIEW 推断未授权。核查 correction_entry、改进记录与原生终止，未确认结果不做拟合。实际退出字段未知 |
| PC7 B1-400 | 未提交，模板能力不足 | 转建模适配，不计优化失败 |
| PC8 011 | 历史记录缺同路径停机证据 | 仍走原停机验证，缺证据不重投 |
| PC8 P068 | 首投无冻结绑定 | 不补造绑定，不按可修订案处理 |
| PC9 P056 Re100 | 流量修正后继续细化，指标近乎不变 | 复核几何、取压位置、特征长度和摩阻定义。夹具验证连续数值变化，未验证该机容差控制器 |
| PC10 024、008 | 局部近重复或结构排序反转 | 对连续变量按响应换轴。跨工况排序反转由 Agent 复核几何和热路径，尚无通用自动几何解释器 |

## 4. 判据与应对

correction_entry 只表示是否进入纠偏函数。最终以 improvement.json 的 state、decision-*.json、原生作业与重开记录为准。NO_SUBMISSION、ENVIRONMENT_BLOCK、NO_IMPROVEMENT_PLAN、NO_REVISION_GRANT 分别定位入口缺口。进入后仍可能因停机凭证、基线不匹配、模板或预算退出。已提交且缺快照的 CLOSED 案为 POSTHOC。

保留源码更正、数值故障及已声明诊断的优先级。仅从可比较的有效历史读归一化残差。少于三点或仍改善，使用原学习器。最近两次最优最大绝对残差相对此前最佳未改善超过 0.5% 时，检查最近三次各指标的最大跨度，尺度取 1 和最近最大绝对残差中的大者。

- 单变量有可用异号区间时优先插值或二分。避免小于范围万分之一的步长。
- 跨度不超过尺度的 0.5% 时换未近期改变的轴。连续两次数值分辨率变化、响应平坦且未跨验收边界时转定义复查。
- 跨度至少为尺度的 25% 时从最佳点做单变量对照。其余停滞也用同一最大间隙算法，优先近期未改的轴。两类共用选点器，诊断标签不同。
- 间隙候选距已有点至少为范围的 1%，同时满足显式分辨率。没有候选时转只读诊断。该筛选不覆盖旧学习器、外部 Agent 或材料枚举。
- 这些经验阈值仅控制选点。沿用原验收、已通过项保护、原截止及成本预留。未声明的守恒和网格检查不会变成验收条件。记录的 remaining_at_checkpoint_ns 是上一作业结束时余量，提交前另按实时钟复核。

## 5. 验证

离线运行 pytest，覆盖 test_response_policy、test_adaptive_repair、test_science_workflow、test_improve_case、test_pareto21、test_campaign 和 test_study_loop。包括快照先于模拟提交、拒绝越权、旧案回放、预算不足、停滞换轴、异号插值、数值平台和模拟程序独立重开。合成数据只验证控制流。

## 6. 商业软件执行

本次未运行商业软件，未改变既有作业、运行时和生产部署。不能据此宣称降低真实误差。

## 7. 改动边界

只涉及普通科研编排、选点、记录、技能说明与测试。未改连接、许可、签发、独占、停机和原生求解器。显式策略可与既有任务并存。未给旧任务自动切换策略。

## 8. 后续评估

在同一输入与预算下比较原版和新策略的逐项达标率、首次达标耗时、无效重复数和人工干预。保留失败及反例。以实际计算判断是否推广。

## 9. 研究依据

参考用户提供的 2026 年综述 DOI 10.3390/s26082504、10.1007/s11831-026-10552-4，以及对比实验 10.1016/j.conengprac.2026.106914。多保真方法的收益依赖成本和响应关系，因此本次未强制增加低保真求解。借鉴 Karpathy autoresearch 的固定评价、保留和回退。工程阈值为本项目启发式设定，三篇论文均未验证本项目阈值。


## Read-only review and shorter trials

A raw task requests response-v1 under `autonomy.trial_policy`. The top-level `trial_policy` is also recognized. The compiled ordinary task needs an existing grant, `revision.authorized`, the improvement plan and the frozen policy digest. Use the effective task returned by the build. A policy name alone grants nothing. Never backfill a missing snapshot.

For a prepared correction pool only, the optional `improvement.trial_costs` maps an existing candidate SHA-256 to `elapsed_s` from a comparable full run including save and reopen, its `source`, a `prediction` and a `falsifier`. Freeze this before first submission. These are declared estimates, not independent runtime verification. Without complete evidence use the historical conservative estimate. An eligible distinct domain is preferred after a rejection. The cost plus reserve must fit strictly within the remaining budget. No candidate, permission, model or budget is created by estimating cost.

When time or valid changes run out, inspect `next_review` and the immutable next-review request. Compare signed deviations and conditional physical scales, then verify selections from saved results. Unconfirmed convergence precludes fitting the affected result. A read-only request can be dispatched to two separate research calls when the frozen policy, original grant, agent settings and clocks allow. The second call challenges the first. Neither call can submit a job or change a target. A pending or unavailable agent leaves the evidence request for follow-up. No automatic new project round is authorized.

For a case directory with a sealed original ledger and independently verified results, run `python -m server.next_review TASK_JSON` on the original task. This reads frozen metrics, parent and revision receipts and stored quantities. It prints a diagnostic summary without creating workflow records or opening a solver. It does not recover missing fields from native files or prove the identity of pressure selections. Unverified or incompatible history must be reconciled separately.


## After the last prepared correction

For an authorized ordinary response-v1 case, an improvement.corrections list supplies initial experiments. Keep max_revisions at until_deadline unless the original authorization expressly limits attempts. Do not infer a cap from list length. Prepare the paper, declared assumptions and supported reconstruction route before first submission. No new grant or time allowance is created. Existing explicit limits, stop evidence, signing and ownership still apply.

After the last prepared observation the ordinary correction loop asks the read-only research agent to compare the paper, original scope, signed errors, hypothesis records, decisions, retained result and costs. It requests ranked single-input hypotheses with a frozen evidence identifier, prediction and falsifier. The agent may instead identify a missing check. The controller rejects unbound fields, locked changes, repeats, values outside the frozen range and candidates below a declared resolution. After rejection the next proposal must use another eligible field. The controller retains a score from an opaque prepared asset without inventing its parameter coordinates. It avoids changing its unmapped domain and reconstructs new points from a known baseline or measured coordinate.

The existing builder records the asset and the existing case_revision transaction rechecks identity, ledger order, original clock and decision evidence before release. Independently reopened trials return to the same score and retention rules. Each new observation can trigger another research call. Replaying the same history consumes its stored decisions without new research or submission. If no field is eligible, the research output is diagnostic only. The report records research_summary, decisions, the best measured result and any blocker. RESEARCH_PENDING on preview does not launch an agent or a solve. A missing researcher or unsupported build is reported separately.

Run `python -m pytest tests/test_seed_research.py -q` on Windows for isolated regression with a synthetic vendor and researcher. The fixture exercises the ordinary case and workflow entry points. No result from this fixture is a commercial solver receipt.

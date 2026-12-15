# 条件可取校准操作卡（Conditional Calibration）

本文件是 Paper2Simu **skill 包内**标准附件，由 [`paper-reproduction-task.md`](paper-reproduction-task.md) 在论文复刻任务中引用。人不手抄全文；agent 在需要缩小论文指标相对误差、且存在有界 `tentative` 输入时遵循本卡。

目标：**条件可取复刻**——锁定论文给定输入，调整少量待定假设，使指定输出进入门槛，并报告条件可行假设区间。不是 1:1 找回作者真参。

## 1. 何时启用

同时满足：

1. 任务为论文复刻，且主要指标已有锁定参考与定义；
2. 已有可比较基线，已审计定义、选区、温标、单位、有效设置与适用的守恒项；
3. 存在一个或多个带物理先验盒的 `tentative` 变量；
4. 任务卡已给出校准预算（最大联合求解次数、可调变量上限）。

不启用：纯执行任务；仅缺守恒/网格检查；误差来自错误 QoI 定义或错误选区。

## 2. 变量分层（唯一可调集）

| 层 | 标签 | 可否调 | 用途 |
|---|---|---|---|
| 锁定 | `paper_reported` / 依赖与条件确定的 `derived` | 否 | 几何表、Tin、流量、热流、物性表、指标定义与截面 |
| 软件文档依据 | `software_documented` | 按实际角色分类 | 数值项归 numerical；未明确的物理选择可作有据 tentative |
| 待定假设 | `tentative`（可与 `inferred` 同记录，须标 tentative） | **唯一可调** | 论文未消歧且物理合理的入口剖面、会影响物理方程的界面假设等。评分选区须单独审计并冻结 |
| 数值诊断 | `numerical` | 不作贴合旋钮 | 网格、阶次、稳定化：只估数值不确定度 |
| 拟合产物 | `fitted` | 校准输出 | 写入可行区间；不得再标成 paper_reported |

禁止进入 `tentative`：诊断热源、任意接触热阻、改参考值、改平均方式、为过线删点。

按[输入重建操作卡](paper-input-reconstruction.md)分别记录来源、角色和拟合状态。联合可行集的单参数投影不能当作任意组合都通过的范围。

## 3. 多指标目标

对非近零主要指标，用 \(e_i=|S_i-D_i|/|D_i|\) 和 \(z_i=e_i/\tau_i\)。采用绝对容差的指标用 \(z_i=|S_i-D_i|/a_i\)。记录 \(S_i,D_i,S_i-D_i\) 和 \(z_i\)。综合目标为 \(J=\max_i z_i\)，每项严格 \(z_i<1\) 才可取。任务卡默认相对容差 15%，可在开始前覆盖。优先减少最差指标，同时保护已达标的指定指标。

## 4. 试验顺序与保留规则

### 4.1 复用保存解，比较数值漂移与参数效应

- 固定模型、评分版本与工况。优先找同一 \(\theta\) 的网格/时间步对和同网格/时间步上的参数端点对。对最差项、接近门槛项和保护项，在同一尺度比较原始 QoI 变化：相对项除以 \(|D_i|\)，绝对项除以 \(a_i\)；并列报告 \(\Delta z_i\) 与带符号偏差。
- 数值漂移达到或超过参数响应，或疑似小幅过线落在已观测的数值变化内时，记 HOLD。检查迭代与提取噪声，按需要安排加密或细网格复核。按[网格加密报告指南](../docs/grid-refinement-reporting.md)区分两网格敏感性、条件式 GCI 和多网格不确定度。条件式 GCI 不改变冻结的通过判据，也不能单独解除 HOLD。端点跨过参考值时可能 \(\Delta z_i=0\)，这时检查带符号响应与目标括区。
- 一个已有基线通常最多先补一条固定参数的加密基线和一条同网格参数端点。模型或历史数据不同，先确认可比性再决定新增求解。

### 4.2 端点筛选与单轮协议

1. 从接受的基线派生候选 checkpoint。记录可证伪假设、唯一变更的 tentative、预计变化及否定条件。
2. 读回实际激活的边界、实体、表达式及锁定输入。先核对现有作业和匹配的保存解。需要求解时，经选定的授权 MCP 唯一提交一次，并记录 operation/job/run ID。未知作业状态先核对；每次尝试与失败都保留记录并计入预算。
3. 用同一评分版本评估 \(z_i,J\) 和所需的数值/物理检查。超过事前说明的可辨识尺度、保护指标仍过线且必要检查通过才 KEEP，将候选设为下一轮基线。有效但无改善或使保护项越线则 REVERT，继续用父 checkpoint。证据不全则 HOLD，真实求解或提取故障则 FAILED。后两种均保留故障/缺口证据。
4. 每轮追加试验记录。两个端点只能确立端点响应；只有夹住目标、存在明确内点假设或需要确认两个通过点之间的行为时才加中点。无法分辨效应、无合理内点假设或预算用尽时停止该因子。
5. 小预算优先端点 OAT。共用单边基线时 k 个因子至少 k+1 个设计点，基础方案加双端点最多 1+2k。可调因素更多或交互可疑时，在预算内用 Morris \(\mu^*\)、\(\sigma\) 做逐 QoI 筛选，r 条轨迹需 r(k+1) 个设计点。筛选报告排序及适用范围。

参考：[autoresearch 单轮规则](https://github.com/karpathy/autoresearch/blob/master/program.md) · [Campolongo 等](https://doi.org/10.1016/j.envsoft.2006.10.004) · [Celik 等](https://doi.org/10.1115/1.2960953)

### 4.3 有 Optimization Module 时（可选）

COMSOL **Parameter Estimation / Optimization** 可用于明确授权的批量试验。沿用固定评分、预算、试验身份和核查要求：

- 必须设每个控制变量的 **Lower/Upper bound** 与 **Scale**；
- 几何/剖面/非方程内参数优先 **BOBYQA**；方程内参数可试 Levenberg–Marquardt；
- 目标优先表达相对误差（或加权 \(e_i\)），勿默认无归一绝对温标最小二乘掩盖温升问题；
- 官方说明逆问题常不可辨识、依赖初值——交付**条件可行集**，不宣称唯一真值。

文档入口：

- https://doc.comsol.com/6.4/doc/com.comsol.help.opt/opt_ug_solver.8.03.html
- https://www.comsol.com/blogs/how-to-use-the-parameter-estimation-study-step-for-inverse-modeling

Fluent 侧用任务授权的参数研究/优化工具，同样要求先验盒、试验矩阵与 \(J\)；不得用未记录的 GUI 手拧。

### 4.4 默认不上

Kennedy & O’Hagan 贝叶斯校准（含 discrepancy）：仅在任务明确要求后验/模型偏差分离时启用。  
常规条件复刻用 4.1–4.3。

## 5. 记录与复刻对照板

将实际生效的变更及对标结果同步至任务卡的 **REPRODUCTION_DASHBOARD**。以下校准表保留完整的试验证据与可行集。

### INPUT_LEDGER（节选列）

`id | name | value | unit | origin | layer | prior_box | affects_QoI | notes`

### TRIAL_MATRIX

`trial_id | parent_checkpoint | operation_id | job_id | run_id | mesh/solution/dataset | scorer_version | θ 变化/生效读回 | S_i/D_i/有符号差/z_i | J | 守恒/数值证据 | decision | reason | artifact | budget_used`

### FEASIBLE_SET

`θ 实测通过点 | 阈值括区 | 候选连续区间及证明或待复核条件 | 达标工况 | J_best | holdout 结果 | identifiability | claim_scope`

每个过线试点均可列为条件可行点。阈值括区记出相邻通过/失败点。仅凭有限端点或中点无法证明整个连续区间过线。保留候选区间的插值假设和证据范围；区间和拟合值均保持 fitted 标签。

## 6. 验证与停止

- 在校准工况上拟合的 \(\theta\) **不得**再当该工况的独立验证；至少用另一流量、另一结构或任务指定留出数据检查迁移。
- 多组 \(\theta\) 均使 \(J<1\)：报告不可辨识与可行集，不压成单点“真值”。
- 停止：预算用尽；改动小于数值/提取不确定；主指标相互冲突无共同改善；先验盒内无端点改善且无依据扩盒。
- 不笼统等待“更多作者资料”；缺的是可导出分项或先验盒时，只阻塞依赖项并列最小证据请求。

## 7. 与 V&V 框架的对齐（诊断用）

ASME V&V 20 / NIST IR 8298：将 `tentative` 视为 **input uncertainty**，网格等为 **numerical uncertainty**，残余系统偏差为 **model form**；分账报告。  
项目验收仍可用相对误差门槛，但不得用假物理源项吸收 model form 来强行过线。

## 8. 交付句式（强制）

条件复刻通过时写：

> 在锁定的论文输入、软件默认和已核验条件假设下，指定指标均满足任务卡门槛。给出通过点、可证实的区间范围与留出状态。条件可行解无法唯一确定作者设置。

失败时写最佳 \(J\)、超限指标、已排除因子与下一步有据假设。

[0.7.0 微通道自动条件校准](../docs/calibrate.md) · 误差诊断、受限反演、独立留出与运行记录。

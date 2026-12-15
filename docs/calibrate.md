# 自动条件校准 · 0.7.0

入口仅针对 [直矩形微通道](channel.md) 的全新独立作业。授权来自当前任务卡。已有运行的预算不能通过新建目录重置。多工况训练按每个工况每次提交扣一次，先预留每个留出工况一次。失败即停，禁止自动重提。原生回执和计划由 A04 所在的单一进程写入。工程运行不能以合成示例授权。

## 使用

复制 [示例计划](../examples/channel-fit.json)，替换为已核实的输入、证据、预算、指标及软件版本。Fluent 用 fluent 和 24.2，COMSOL 用 comsol 和 6.4。商业接口环境沿用 channel 命令。SciPy 可用 pip install ".[calibration]" 安装。

~~~powershell
python -m server.cli calibrate examples/channel-fit.json my-fit
python -m server.cli calibrate examples/channel-fit.json my-fit --execute
~~~

首行只检查。第二行实际启动求解。命令退出码代表流程执行状态，科学结论看 result.json 的 train_pass、validation 和各指标。

## 先诊断，再决定是否调整

1. 冻结输入、几何、量纲、指标口径和校准/留出分组。先按原文审查模型，发现已知问题填 issue，取 GEOMETRY、BOUNDARY、METRIC 或 NUMERICAL，返回对应修复环节，不启动拟合。程序不能自行判断论文证据真伪。
2. base 是基线。各工况的 re 覆盖 base.re。locked 是明确锁定的字段列表。仅 variables 中 origin 为 tentative 且有非空 evidence、SI 单位及上下界的字段可调。明示、唯一推导、数值设置和离散假设不得纳入搜索。支持 water.cp、water.k、water.mu、water.rho、silicon.k 和四个几何长度。几何变动重新生成网格并按 Re 推导流速。单位见 server/channel_fit.py 的 UNITS。不得把论文固定的流速重新解释为固定 Re。
3. 每次读回求解状态、入口温度、功率、实际 Re、适用的耦合标记。Re 偏离目标超过 re_diagnostic（默认 0.05）暂停调参并提示排查面、尺度、流量与边界。这个值只触发诊断，不改论文判据。质量与热量余量仅记录。未确认收敛时返回 NUMERICAL。不会自行推定网格误差或自动改论文边界。
4. train 和 holdout 用不同 id 和 Re，允许 holdout 为空，明确记 NOT_RUN。每个 targets 以 SI 指定 bulk_rise_k、outlet_bulk_k、outlet_area_k、base_area_k、inlet_kg_s 或 outlet_kg_s。一般值用 value。近零预先注明 near_zero 为 true 和 abs_tol。误差取所有训练工况及指标中最大的绝对归一化残差 J，分母为 0.15 × |参考| 或冻结的绝对容差。严格 J < 1。程序先运行原始基线才评分，搜索只消费训练残差，留出目标不会进入提案。单文件逻辑隔离不等于论文级双盲。
5. 已通过项越线或 J 未降低则 REVERT，保留父目录原生解。可选 min_improvement 使用预先估计的 J 数值噪声，改善不超过该值时暂停。改善才 KEEP，证据问题 HOLD，执行失败 FAILED。达标即停止搜索（显式 grid 除外）。frozen.json 在留出前写入，留出只预测一次，不能据此回调。result.json 包含训练历史、可行实测点、拟合来源和留出记录，timeline.html 显示真实运行时序。可行点不代表唯一真值。

## 搜索策略

| method | 功能与限制 |
|---|---|
| auto | 一维先试端点，单指标连续响应异号用 Brent，其余用有界标量搜索。无 SciPy 回退 gp。2–3 个参数并显式声明 response 为 smooth 时用有界最小二乘。4 个以上且预算充分先做 Morris。expensive 或 nonsmooth 优先 gp |
| scalar / least_squares | 显式要求 SciPy。最小二乘仅提案，验收仍看最差项 |
| oat | 按声明顺序分别测试两端，其余保持基线 |
| morris | 四水平、2–4 条随机轨迹，按各指标绝对基本效应均值筛选，剩余预算在前三个变量上运行 gp。提前达标可能截断筛选 |
| gp | 固定种子和核尺度的高斯过程，以期望改进挑选下一点，代理预测永不计分 |
| grid | 单参数、同一指标、均匀离散先验。measurement_sd 与 discrepancy_sd 为事先给出的独立高斯测量及模型偏差标准差，单位同观测值。输出有限网格后验权重，不估计相关偏差函数或模型结构误差 |

## 合成验收记录

示例人为隐藏冷却液比热，给出 3000–4400 J/(kg K) 的教学区间。参考按 0.06 W、目标流量和 4180 J/(kg K) 构造。该区间不能当成真实水物性证据。Fluent 24.2 使用 4 次原生提交，训练 Re 100，基线 3200 误差 30.49%，下界 3000 误差 39.18% 被撤回，上界 4400 误差 5.07% 被保留。冻结后 Re 80 的误差 5.09%。合成留出与训练共享解析关系，仅证明闭环行为。终版增加台账和诊断字段后用四份原生回执离线回放核对，replay-only.json 的耗时仅为回放时间。未在本轮执行 COMSOL 外层优化。

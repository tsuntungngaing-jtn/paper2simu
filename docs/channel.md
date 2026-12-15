# 从 JSON 直接建模 · 三维微通道共轭传热

本地 Windows 新建独立工况，使用真实 COMSOL 或 Fluent。输入为 [channel.json](../examples/channel.json)。不需要已有几何、网格、Case、MPH、MCP 或额外插件。只在用户授权及原预算内运行，已有生产作业仍走原控制器和原记录，不将本命令作为重试或更换审批身份的办法。

## 调用

在发行目录用有对应商业软件接口的 Python 运行。COMSOL 路径需 MPh、JPype、NumPy 与 pywin32；Fluent 路径需 ansys-fluent-core 与 pywin32。可分别使用独立 Python 环境。下列命令均实际占用本地许可证并求解。

```powershell
python -m server.cli channel comsol examples/channel.json run-c --version 6.4 --solve
python -m server.cli channel fluent examples/channel.json run-f --version 24.2 --solve
```

按实际安装选版本。PyFluent 读取现有 AWP_ROOT 环境。存在多套同版安装时可在当前子进程指定已有授权的安装根，勿永久修改系统配置。只建模去掉 --solve。每次输出到一个新目录。--timeout 是包含启动建模和关闭的本地进程墙钟秒数，默认 600，可按授权调整。主进程独占 Windows Job Object，限制本次进程树。PyFluent 内置分离式 watchdog 与此隔离冲突，因此本路径由外部 Job 监督，单核，不声称其他路径同样有效。

## 物理范围与数值设置

沿 x 的直通矩形水域，宽 width_m，高 height_m，长 length_m。底部硅基板与流道等长等宽，厚 base_m。仅底面施加正向均匀入热 bottom_w_m2。其余外壁绝热，流体壁无滑移。入口均匀温度 inlet_k，平均速度按 re 与 2wh/(w+h) 推导。出口零表压，散热由水流带走。稳态层流，两域常物性，理想热接触。rho、mu、cp、k 分别采用 kg/m³、Pa·s、J/(kg·K)、W/(m·K)。不适用于埋入式侧壁、复杂歧管、非共形接触、相变及湍流。不得将不匹配的论文几何自动简化为此算例。

cells 顺序为轴向、宽度、流体高度、硅板厚度。Fluent 用这些分段数直接生成共形六面体，读入后核查 contact 与 contact-shadow 均为 Coupled。iterations 是 Fluent 上限，可提前收敛。COMSOL 由两个 Block 联合，解析几何选区，在水域启用 LaminarFlow，两域启用 HeatTransferInSolidsAndFluids，以 NonIsothermalFlow 耦合。使用四方向步长中的最小值作为自由四面体最大尺寸，另行加密入口。稳态相对容差设为 1e-6，其余求解设置由软件生成，不复用 Fluent 迭代数。网格不逐单元相同。

## 输出与判断

- input.json 为冻结声明，status.json 记录阶段、实际读回和错误，manifest.json 记录退出码、耗时、SHA256，worker.log 保存过程。超时时先看 manifest 的 124；最后一条阶段记录可能尚未更新。
- prepared.mph 或 prepared.cas.h5 在求解前保存。带解 result.mph 或配套 result.cas.h5 和 result.dat.h5 在提取前保存。COMSOL 移除模型并重载；Fluent 重读配套 Case/Data。均不在重读后追加迭代，属于同一进程重读，非新进程验证。
- COMPLETE 表示执行路径结束。看 solve_requested、convergence 和原生日志判定实际终态。Fluent 未找到明确收敛消息时标 NOT_CONFIRMED。COMSOL 记录稳态返回且重载解非空。出错保留已保存文件，提取错误先用原生只读恢复。
- 比较 measured_re、inlet_kg_s、outlet_kg_s、outlet_bulk_k、outlet_area_k、base_area_k、applied_w。常密度正向流时体积流量加权与质量流量加权等价。回流时先复核符号。applied_w 是原生面积乘均匀热流密度，不是完整能量守恒证明。使用实际温升而非绝对温标评估热差异。合成例不代表论文验收。

## 0.7.0 温升修正与复算

本模板 inlet_k 表示上游供水温度。COMSOL 用 Inflow 的 Tustr 施加上游焓条件，允许入口面局部温度随回传导变化。理论见 [COMSOL 6.4 Heat Transfer Module User’s Guide，第 188 页](https://doc.comsol.com/6.4/doc/com.comsol.help.heat/HeatTransferModuleUsersGuide.pdf#page=188)。若论文明确规定整个入口面恒温，需保留该物理条件，另核算恒温面移除的热量。Fluent 保留速度入口指定温度，对此小温升算例将能量方程绝对残差设为 1e-10。保留输入迭代上限，未收敛时如实记录。这是模板数值设置，不增加论文验收门槛。

| 单因素对照 | 原温升 K | 修正后 K | 依据 |
|---|---:|---:|---|
| COMSOL 6.4，同一 145713 单元网格 | 0.167985 | 0.218229 | 旧入口向外导热 0.013758 W，约束反力积分给出同一量级。改后相对供水焓的入口净外流约 2.55e-8 W |
| Fluent 24.2，同一 2592 单元网格 | 0.201601 | 0.214884 | 原能量判据 1e-6，第 41 步停止。收紧后第 115 步停止，迭代上限仍为 120 |

按流量加权温升、以 Fluent 为分母，差异由 16.67% 降至 1.56%。原先两个偏差部分抵消，不能按百分比相加。目标流量下的绝热能量估算为 0.06/(6.675e-5 × 4180) = 0.215042 K，仅用于诊断。没有用它替换求解结果。

- 粗化 COMSOL 至 cells [24,6,4,2]，62785 单元，温升 0.218751 K。加密 Fluent 至 [72,16,12,6]，20736 单元，温升 0.214708 K，迭代上限 400，实际 118 步。两组对照仅说明本次温升对这些网格变化不敏感。底面温度仍有明显差异，不能据此认定网格无关。
- status.json 的 thermal 记录实测温升、按出口流量计算的显热增量、目标流量理想温升和进出口质量流量差。COMSOL 另以积分 u(T−Tustr) 除以积分 u 复核温升。Fluent 用原生出口总热流与显热增量核对，本例入口温度等于 Fluent 焓参考温度。一般工况需先统一焓基准。
- net_heat_in_w 在 COMSOL 按相对供水温度的对流与法向导热积分重构，在 Fluent 取入口、出口与底面原生热流报告的有符号和。存在质量不平衡时须同时说明焓基准。当前 COMSOL 的进出口质量差约 1.00%，能量余量约 1.09 mW，Fluent 约 0.00271 mW。不要把数值接近扩大为完整热场验证。

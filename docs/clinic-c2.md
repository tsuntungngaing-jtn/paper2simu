# Clinic C2 · HOLD_NOT_DEPLOYABLE

本包仅用于独立复验。保留原有科学判据和权限，禁止将测试视为执行授权。按 R4 正式路径设置 P2S_R4=1，独立 CLI 需在本机另验签名和登录。不得从测试路径转入生产。

## Fluent URF

仅在需要时把 urf 放入实际普通计划。三个必填字段为 node、values、basis。node 由审核人依当前求解方法的活跃菜单选定 under_relaxation 或 relaxation_factor。values 是现场方程原名到数值的映射，范围为 (0,1]。basis 要写来源和适用理由。没有默认拟合值。先确认网格、黏性模型、耦合方法及方程，禁止为激活菜单擅改求解方法。23.1 和 23.1.0 配 PyFluent 0.37.0，24.2 配 0.43.0。线上 PC8 准入仍用 23.1。

已接入普通阵列与程序首建、通道修订、读入已保存 case 后初始化前复查。建案按顺序检查活动控件、方程、原值、写入、全量回读和保存后计数。计数必须实测为 0。status.json 记录 urf 与 urf_save_iteration。新会话只读，ready.json 记录 urf_loaded。任一失败丢弃准备会话，检查 worker.log 或 solve-error.log。没有隐式切换、菜单猜测、强行初始化或 TUI 回退。仅允许获准的独立空白夹具使用 server.channel 的 --urf JSON 建案入口，禁止 --solve，正式 R4 需经审批流程。外部建案器须接入同一验证接口，C2 不会修改历史任务。

## 首算、复审与独立签名

1. 独立任务草稿保存源文、指标、工况、范围、反证与未解问题。运行 python -B -m server.uncertainty_plan 任务路径。对 REVIEW 先补证并重跑，保持同一任务身份和证据目录。遇到冲突不能改签放行。跨目录证据需经审核人转入独立新任务的材料目录并另核来源。
2. python -B scripts/clinic_review.py 当前规划路径 生成独占新草稿。保留历次 r4-*.json。审核人将每条先前 REVIEW 的 prior_sha256、row 对应到 current_field，填写 locator、finding、rejected_alternative、recheck、evidence、sha256。evidence 是任务内相对文件路径。checks 逐项填来源、类型、窗口、单位、反证、下一步。source_type 和 target_type 同取 CFD、experiment、correlation、geometry、properties、boundary 或 numerics。核实后写 APPROVED。变量还需原规划的 CONDITIONAL_PROPOSAL 与同一张卡。不可用压力卡证明几何。另存 review-规划键.json，reviewer 和 executor 填真实且不同的 Windows SID。
3. 需现场管理员以独立受控渠道预配只读信任。64 位 HKLM 下 SOFTWARE\Paper2Simu\ClinicC2 配置字符串 PublicKeyHex（审核人 Ed25519 公钥原始 32 字节十六进制）、ReviewerSID、ExecutorSID。仅管理员可改。C2 不创建注册表项、不管理私钥。执行进程令牌 SID 必须匹配。无信任时 HOLD_TRUST。测试私钥不出内存。
4. 正式 workflow 在 BUILD、SOLVE、REVISION 和涉及的 STOP_DRILL 分阶段生成 request-摘要.json 并暂停。审核人核实主机、路径、任务、补证、工况、资产及父时钟后，通过独立签名端生成 approval-同摘要.json。其 request 为完整原请求对象，expires_ns 为 UTC 纳秒整数，signature 为对仅含 request 和 expires_ns 的对象按 server.clinic_approval.encode 规范化后签名的十六进制值。逐阶段不可互换。输出目录不可写会报 HOLD_APPROVAL_IO。仅在受控工作区由授权执行者调用相同入口重验。修订签名约束本次求解资产。自动生成修订的建模过程仍受原任务授权约束，未提供跨主机排他锁。
5. 独立签名保护审批内容。执行者能否改写程序、环境变量或原证据以及审核人密钥隔离，仍须现场访问控制保障。未签名直接调用普通 R4 求解入口会拒绝。不得绕开 R4 使用其他入口。审批不为不充分的原文、跨指标比较或校准背书。

## 截止和断线

普通本地 Job 保持四小时原始 UTC 截止和单调时钟上限。每个受控 Job 的独立进程持该 Job 的终止句柄并观察主控进程句柄。修订另建 Job，继承原时限。预留不超过 2 秒的调度余量。主控退出即请求终止。网络断连但主控仍存活时守卫继续计时。禁止按 PID 名称结束其他任务。

只向以下命令提供已授权的离线副本。python -B -m server.clinic_reconcile 行记录.json 运行目录副本 或 python -B -m server.clinic_reconcile 快照.sqlite3 运行目录副本 --identity 论文标识 工况标识，可附 --revision 输入摘要。SQLite 须为一致的独立导出。遇到 WAL 或未决日志拒绝。命令仅输出对账结果，不写回、不启动、不自动重投。

MATCHED_RECEIPTS 表示所查 Fluent 回执内部匹配。RECOVERABLE_EVIDENCE_REVIEW 表示终态旁证可能补齐账本，仍须独立复核。JAVA_PAIR_REVIEW 仅复核 Java 的模型、编辑副本、CSV 与重开值。STOP_REQUEST_ONLY 仅证明请求，不证明终态。PRE_RELEASE_REVIEW 需核实未释放。其他缺证、超时、资产变化、流式计数专用记录等继续 HOLD_RECONCILE。绝不按进程消失推断 CLOSED。合成回执无原生证明力。

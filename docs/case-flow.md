# Paper2Simu 0.7.0 F7-R1 · 新案、接续、审计及修订

在原任务目录操作，使用原机已选项目解释器与候选包。原 F7 只读状态的 INPUT_CHANGED 表明输入变了。它不是超时。POSTHOC 只作基准，不能计作本轮复刻。仅在有新证据、状态事件、明确操作请求或截止时更新，不定时催问，不自动重发命令。以下命令由执行 Agent 按已有任务范围选择，不要求用户重复指定。

~~~powershell
$flow = "$skill/scripts/case_flow.py"
& $py -I -B -X utf8 $flow new .\fresh.json
& $py -I -B -X utf8 $flow new .\fresh.json --execute
& $py -I -B -X utf8 $flow resume .\original.json
& $py -I -B -X utf8 $flow audit .\original.json
& $py -I -B -X utf8 $flow revise .\revision.json
& $py -I -B -X utf8 $flow revise .\revision.json --execute
~~~

## 选择一条路径

- 已选且从未提交的工况，用 workflow TASK 整理原文、工况、假设和原生输入。现有 F7 仍可 workflow TASK --built --execute。需要明确新轮归属时改用上面 new 的两条命令，不能两条入口各提交一次。第一条只生成科学报告，不提交。第二条内部调用已有科学流程保存 round 快照及 submitted.json，随后只由原 A04 本机执行器发令。
- 已提交但会话中断，用 resume，按原任务目录、论文、工况、Operation 和计划摘要查询，核实原监督者、Job 根进程 PID 和创建时间。ATTACHED_READ_ONLY 仅表示原监督器仍活跃且本次读取匹配，不创建替代监督器，不接管 Windows 句柄。TERMINAL 结束。归属不确定时不重投。原账本不匹配时先恢复原计划文件。
- 原解已结束，用 audit。只读原计划和账本，核对原输入摘要后从原已记录的重开值对比，不启动商业软件，不写新成绩。缺原先提交前快照只返回 POSTHOC。有原快照也只返回 AUDIT_ONLY。此步骤不重新打开模型。
- 明确改变模型的修订用 revise。原工况曾提交时，禁止改名、换目录、重建账本或借新轮绕开限制。取原案件的 paper、case_id、operation_id 和 solver，创建同目录单案计划指向本次修正后另存的 Case 或 Java 文件。保留原文件。首次提交的四小时为绝对截止，不按实际求解秒数重新计算。只有 --execute 可写。到期后只读原解、归档修订文件。新模型若与之前尝试内容一致，不重投。

## 字段

四种模式都读取 F7 科学任务 JSON，plan 指向同一目录内的单案原生计划。完整示例见 tests/test_case_revision.py，合成值不作为真实证据。引用原任务里的事实，禁止填假授权或假停止回执。

new 使用 paper_file 和 round_evidence。后者含 round_id、authorization_ref、case_source、metrics_source、paper_sha256、built_sha256、selection。selection 指向原任务选案 JSON，含 round_id、authorized、paper_sha256、cases 数组，每个条目为 paper、case_id 和 operation_id。Agent 从原授权和选案据实整理。新计划 origin 为 NEW_FROM_PAPER，historical_case_hashes 记录已知旧文件哈希，仅用于排重。任务身份配对可引用历史，禁止继承旧模型、边界、网格或答案。程序核对本地记录的一致性，不能从文件哈希证明推理过程，不能自行产生用户授权。现有本机原任务目录是防重范围，跨机复制不受保护。

revise 的 plan 指向修订计划，metrics 沿用原定义，旧轮缺提交前快照时为本次修订单独冻结。任务新增 revision 对象，含 authorized、reason、parent_sha256、input_sha256 和 stop_receipt。前两个摘要分别对应原账本 input_sha256 与新原生文件。stop_receipt 引用现场已有独立终止证据的本地 JSON 摘录，保留原始来源。host 为实测主机，solver 为 fluent 或 comsol，transport 为 pyfluent-ownedjob 或 java-ownedjob，route 对应原计划的 version、root 或未指定 root 的 comsol-standalone-default。另含可定位的 job_id、independent、phase、exit_code、active_at_close。仅接受同路实测迭代阶段独立截止、124 退出、无活动进程。空载、网格阶段、跨机或其他接口证据不能外推。追加修订使用者有责任核对原始证据，字段匹配不构成独立认证。此项仅用于本次明确要求的修订路径，不改变普通连接。

REVISION_READY 表示可申请一次修订。执行时 SQLite BEGIN IMMEDIATE 在原 cases.sqlite3 中预占 case_revisions 子记录，原 cases 行不写入。子尝试独立目录和 Job。PREPARING、SUBMITTED、SAVING 或归属未明不重投。已提交的相同输入查询返回 REPLAY，检查嵌套 revision.state，不视为新成功。EXPIRED 和 TIMEOUT 退出码为124。失败后只查询原子记录，保存现有文件，不另开计时。预备失败尚未实际发令时允许在排除残留后显式重试。

## 结果与耗时

开算只由原生迭代增量证实。缺失为未知。Fluent 的迭代上限、原生日志明确收敛、保存状态、独立重开和逐项误差分别记录。计算达到步数上限且没有明确收敛证据时不可通过。COMSOL 的 Java RETURNED 是求解返回，不能充当迭代步数。新入口在当前账本按主机、论文、工况、Operation、solver、PID、创建时间及输入摘要组成的完整 Job 身份去重 case_timings。没有独立设置事件时 settings_s 为空。solve_s 为实际求解调用区间。postprocess_s 对 Fluent 为独立会话读取和提取区间，对 COMSOL 为保存与重开调用区间。没有实测时保留空值，不补零，不向外部看板写入。

原机验收依次记录新轮快照、原生首次迭代证据、终态、成对保存与重开、原始截止、剩余时间、重复查询零新增。没有现场回执保持 NOT_RUN。

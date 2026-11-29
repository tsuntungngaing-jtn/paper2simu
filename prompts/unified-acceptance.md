# Paper2Simu v0.6.4-dev — 四合一统一多宿主验收 (L1 / L2 / L3 / XH)

Repository https://github.com/tsuntungngaing-jtn/paper2simu · PR #39 · fix/v063-central-reliability.
TARGET_COMMIT 必须由中央审核者明确给出完整 SHA。独立 checkout，核对 refs、源码和实际运行实例；不自动切换 main/head。历史比较基准 Round 12 f3cf3886a3051321c61c62d97d305fbfc23f0317（双 Python 各 668 PASS、1 skip、91 subtests，L2 FAIL）。同一份 Prompt 分发所有设备。

## 不变约束

加载 paper2simu/SKILL.md、docs/round13-integration.md、round12/round11/round10-integration、version-compatibility、research-transaction-v064-dev。保留 A00 调度、A01论文、A02文档、A03物理独立审查、A04唯一原生写入、A05监督、A06纠错、A07独立验收、A08记录、A09实验设计；最多三个未决专业 Agent。每非零参考 QoI 相对误差严格 <15%，近零采用冻结绝对容差；每生产工况首次原生提交起累计4h硬截止，不因重连、重试、修订、换机重置；15分钟仅检查/恢复。未经独立明确授权不生产部署、不原生提交、不替换服务、不清算其他作业、不修改冻结源码、不合并/发布。独立测试目录可写测试脚本。无依赖任务继续，实际阻塞保留。不得伪造 ACL、审查、Provider、原生证据、Agent。不要上传密钥、凭证、私人材料。

## 自动设备路由

运行 python -m scripts.unified_acceptance discover 得到只读安装线索，再通过实际授权的宿主工具发现 Codex、COMSOL、Fluent、MCP、第二设备和协调器，区分磁盘/实际运行版本、安装/许可/会话/方法。记录 device-capability-profile.json；经实际验证补充 codex_present、comsol_installed、fluent_installed、comsol_provider_present、fluent_provider_present、second_host_enrolled、coordinator_enrolled 布尔字段，运行 python -m scripts.unified_acceptance route <profile>。只读发现不是写入许可。普通机 L1/L2/本地 XH；仿真机增加相应 L3；两台授权机及可信服务增加 XH 实测。不具备环境 NOT_RUN；有任务但必要依赖/权限未满足 BLOCKED。

## U01–U15 必须使用固定编号

U01 全量回归：独立 venv 安装项目 test/isolated/figure-analysis extras；python -m pytest -o junit_family=xunit2 -ra -q --junitxml=<独立路径> tests。支持时双 Python 3.12/3.14，统计主测试、子测试、失败、跳过、警告，和 668 对比。CI 独立记录，不能用本地代替。

U02 Codex 实际协议（P0）：当前 executable 与生成 JSON schema 原始字节/哈希。按正式 App Server 文档及实际 schema 验证 initialize/initialized/thread/start/turn/start/turn/completed/thread/read/支持的 thread/turns/list。Round12 的 readOnly.access -32600 必须不再发送不支持字段。AppProtocol 显式选择 RESTRICTED_ACCESS 或经批准 EXTERNAL_RESTRICTED_READS；未知 permissionProfile 不猜测、不静默降权；实际 schema 缺合规模式 BLOCKED。核对输入哈希、线程/Turn、终态、进程退出、拒绝错误。单独诊断通信成功不等于隔离。

U03 实际隔离（P0）：授权管理员建立外部隔离账户/沙箱、独立只读数据与允许的模型服务通路；禁止 worker 工具未授权联网/写入/访问私有 DB、密钥、审批及外部数据。用无害合成资源做允许读取与拒绝写入/越界读/联网/私有存储/未批准工具/原生写入负例。App Server 实际模型 Turn、OS、Provider 分层验证；standalone RPC 仅为独立诊断，不能代替 Turn。verify_isolation 需真实独立审批和全部 PROBES 记录。Round12 已发生写入和回环成功，必须真实证明拒绝后再登记。无管理员授权 BLOCKED。

U04 候选部署及 Gateway：verify_isolated_candidate / verify_candidate_approval；独立 executable/schema/role/skill 指纹、process birth、endpoint、profile、workspace、production runtime、实际 Provider、ACL。open_isolated_gateway 需实际已批准 isolated_launcher、observe_process、独立隔离证据及可选独立审核回调；私有 DB/MAC 不进入 worker。独立验证器拒绝即停止真实派发。不得用 always-true 测试权威冒充现场授权。

U05 八角色事务：后续真实产物进入消费者/审查者任务时，使用独立批准的 HostGateway.extend_roster 添加新条目，不改旧任务输入或重置未决身份。通过 ResearchTransaction.dispatch_gateway 对 A01 A02 A03 A05 A06 A07 A08 A09 实际派发只读任务，原 intent 在先，真实 App Server thread worker/turn call ID（不是内部 subagent ID）、输入哈希、实际输出、Gateway 认证回执、checkpoint。使用 gateway_lifecycle_proposal、append_gateway_lifecycle、complete_gateway_work 按阶段独立 grant、收据、index delta 审批，原 Journal intent/ack/claim/running/output 或 failed/independent work_completed；无真实 started 证据不得补 running。验证三个实际未决、第四个无新 thread/turn、A00/A04/错误 roster/绑定/回执/自审拒绝，分别记录 Gateway、App Server、OS、Provider 层。目标 8/8 真实执行与完成闭环。

U06 原始恢复：reconcile_gateway，含 intent 后丢回复、仅 thread、thread+turn、Gateway 重启、App Server 断连、未索引回执、pending checkpoint、损坏 Journal。仅 thread：已有 durable start_intent，完整唯一只读分页、精确输入、实际 provider/start evidence、独立 round13_thread_only_binding 批准才补 Turn ID，不能重启。未知保留 UNKNOWN；只有真实原始 terminal receipt 和批准才 dispatch_reconciled 恢复原阶段。无依赖 READY 继续；原任务资源、尝试预算和绝对期限不变。

U07 OPT-44 动态复审：0.50/0.25 mm 是不同工况简报引述，原文、图表、作者模型未取得则标明未核验。旧 veto 原始字节、新 evidence delta、独立索引审批、修订激活、Geometry/Mesh/Pre-review 失效、无关产物候选、真实 A03 输入包含旧 veto、新 plan/revision。rereview_candidate 和独立 complete_gateway_work，不能跨后续修订跳过 A03，也不自动清除旧 veto。

U08 TRACE：真实 A01→A03、A02→A09 两条边，第三独立 Reviewer。实际 producer 输出字节、consumer 输入读回、实际 thread/turn ID、发送/读取/审查回执、明确 ADOPTED、独立 MATERIAL_CONSUMPTION 证明下游结论影响、append_gateway_handoff、verified_cross_thread_consumption。目标 USED≥2；HOLD/REJECTED/仅阅读/错误哈希/错误任务修订/自审/跨边回执复用不得计数。

U09 VACA：COMSOL/Fluent 不设发行版本白名单。实际安装、solver build、provider build/instance、execution mode、方法；官方手册、原生 probe/readback 原始字节及独立批准。五个环境钉扎 PAPER2SIMU_CAPABILITY_MANIFEST、PAPER2SIMU_CAPABILITY_SHA256、PAPER2SIMU_CAPABILITY_EVIDENCE_ROOT、PAPER2SIMU_CAPABILITY_APPROVAL、PAPER2SIMU_CAPABILITY_APPROVAL_SHA256；注意 manifest 原始文件哈希与 approval canonical content_digest 不同。缺失/错哈希/漂移/FAIL/自审/不支持/未知及合成未来版本；合成策略与原生证据分开。

U10-COMSOL / U10-FLUENT：分别发现真实版本、Provider、许可和方法，已批准的独立会话使用 native_readonly_provider.inspect_method（实际 MCP list_tools/call_tool、方法原始证据、session 读回、独立审批）。COMSOL ModelUtil、几何/selection/CAD/mesh/material/BC/study/solver/result/save-reopen；Fluent 官方 PyFluent MCP session_status/solver_status/get_state/find_api/其他适用方法，实际许可和接口证据。禁止自动 connect/launch/run_code。仅在另行明确原生诊断授权、A03 预审和 A04 唯一执行下进行小型导热/层流诊断，A07 独立验收。实际环境缺失 NOT_RUN、依赖不足 BLOCKED。

U11 独立执行与硬截止：已批准独立诊断原生作业 60/180/600 s，原始 job/run、绝对期限、实际 watchdog、停止请求、原生停止确认、资源释放。客户端/MCP/求解器失联分别测，不全局 kill，不重复提交，不从请求推定停止。短时/合成不替代真实4h；仅完整4h单独批准且真实运行才记通过。共享旧 connector 不支持停止则阻塞。

U12 Lineage：case/plan/model/operation/run/solution/dataset/provider/实际时间窗/aggregation/raw sample hash。terminal time/time average/steady scalar、旧解、错 dataset/run/window、篡改、不均匀梯形加权、零增益、约束、重算不一致。OPT-44 合成 baseline310.33K/terminal308.97K/gain1.36K/0.50K仅夹具容差。实际原生另行认证。

U13 XH：先 FencedResource 本地 fixture: 夹具；真实双机及可信协调服务授权后可由管理员启动 fixture_fence_service.make_server（mTLS，证书指纹映射主体，单一服务私有 SQLite，不共享文件）。Host A 原始 epoch，B/C竞争，终态与释放证据，递增、唯一写入、陈旧令牌实际拒绝、转移/写回复丢失按原 request ID 查询、重复幂等、截止不变。无实际网络服务 BLOCKED；真实原生资源 fencing 未实现不得宣称通过。

U14 历史证据：按 commit/host/run/time/provider/哈希区分本次重新验证、历史候选、待复审、失效和重跑。原始证据保留，未决任务只核验原身份。继续独立 READY，不因局部阻塞停止。

U15 最终中央裁定：L1、L2、COMSOL L3、Fluent L3、本地 XH、真实 XH 分开；实际 8/8、完整生命周期、ACL、最大未决数、重复次数、真实 A03、USED≥2、实际方法、真实停止、4h、双机证据、人工干预。PASS/FAIL/BLOCKED/NOT_RUN；子项证据级别必须分开。无真实独立审批、P0、原生/跨机缺口不合并。

## 统一证据目录

Unified-Acceptance/<target-commit>/<host-id>/<run-id>/
00-environment, 01-regression, 02-host-protocol, 03-acl, 04-deployment, 05-agent-lifecycle, 06-recovery, 07-dynamic-review, 08-trace, 09-vaca, 10-native-solver, 11-deadline, 12-lineage, 13-fencing, 14-history, 15-final-verdict.

交付 Unified-Acceptance.md、Central-Revision-Proposals.md、device-capability-profile.json、experiment-results.csv、acceptance-evidence-index.json、artifact-sha256.json 及各原始证据（pytest/JUnit、schema、RPC、ACL、部署、gateway receipts、journal、recovery、A03、TRACE、VACA、native job/stop/lineage、fencing/audit）。每条 experiment_id, host_id, run_id, target_commit, dependency_ids, input_evidence, actual_action, expected_result, actual_result, evidence_class, evidence_path, sha256, reviewer, status, blocker_code, next_action。16项记录（U10拆两项）。缺失原始证据不可伪造。未执行可记录处置证据。清单不得自包含哈希；不得覆盖历史。

验收报告生成后运行 python -m scripts.unified_acceptance verify <run-root> <index-file> <manifest-file> <csv-file>；核验完整性及 CSV/index/manifest 一致；缺文件 PARTIAL_BUNDLE，字节变化拒绝。该工具不认证独立审批或自动裁决发布。报告中央源码缺口、现场管理员/审批、原生/网络授权分别列出 P0/P1/P2。保留 v0.6.4-dev，不合并 PR，不自行发布。

# 跨电脑运行能力契约
能力取 supported/unsupported/unknown。记录适用版本、模式、观测时间和证据。未知能力只限制依赖该能力的操作。

## v0.4.0 读取入口

在当前注册的 Paper2Simu COMSOL MCP 调用 `comsol_execution_capabilities`，或用 `comsol_queue_status` 查看运行时指纹。返回实际加载的解释器、模块路径、启动时计算的 `server/*.py` 内容哈希、版本、传输、操作系统、启动时间、运行实例和输出根目录。哈希覆盖 Python 运行时代码。运营者可对脱敏后的记录独立补充安装包、Skill、供应商依赖和案例哈希。 `comsol_doctor` 报告可见依赖和安装路径。实际求解器 build、许可证和模型相关能力从原生环境补证。

COMSOL 的元数据轮询和排队取消是连接器实现的能力。读模型、建模、求解、有效设置、原生日志和目标解重开仍需该会话证据。运行中停止、硬截止和 Desktop 显示身份自动验证在此连接器标为 unsupported。Fluent 从实际官方 provider 的工具清单和原生日志填表。

## 脱敏运行指纹
skill 路径/版本/内容哈希；runtime commit/源码或包哈希；实际启动解释器及模块路径；provider 名称/版本/进程启动时间；MCP transport/服务实例；COMSOL/Fluent build 和模块；MPh/JPype/PyFluent 版本；OS、MPI 实现/进程数、资源限额；输出路径写入及恢复可读性；代理对目标回环地址的有效规则；运行身份类别。
不得导出 token、完整环境变量或许可证密钥。文档、安装包和内存中运行进程可能是三个版本，分别取证。共享 SKILL 文件不意味着共享后端能力。

## 能力维度
read_model、build_model、verify_effective_settings、solve、poll_metadata、native_log、queued_cancel、running_stop、checkpoint_reopen、desktop_identity、deadline_enforcement。
每项关联 provider/solver/session/run_mode。第二个 chat 或第二个 MCP 请求不是独立停止通道的证明。停止通道必须不依赖被长调用占用的锁/执行队列。

## 两机最小对照
1. 先静态比较指纹及已落盘日志，不启动新 solver。
2. 在已有授权下，用同一小案例、相同物理、相同进程数及输入哈希进行 build-only、短求解、保存复开和停止测试。
3. 对差异一次改变一项，例如 MPI；不要同时换版本、核数和模型然后宣布唯一原因。
4. 记录预期、实际、原始日志、身份、通过范围。代理响应、gRPC 就绪、native 求解与论文对标分开。
没有两机原始证据时，只给差异假设和最小检验，不宣布环境根因。

## 部署验收
升级后核对 live runtime 指纹，而非只看磁盘 SKILL 版本；按已有授权滚动切换并保留回滚。共享运行中的会话不可为升级直接中断。
COMSOL 与 Fluent 保留独立 provider/环境；统一的是科学流程与能力描述，不强迫它们共用相同 API 或停止策略。

## 调度主机与资源执行主机（DT-020 MH01/MH03）
PC9 可以作为控制端，PC10 保持实际原生执行和原始账本所有者。`comsol_queue_status` 与 `comsol_execution_capabilities` 返回 `responding_host`, `responding_pid`, `identity_scope=CONNECTOR_PROCESS_ONLY`；可传 `expected_execution_host` 拒绝错误响应端。此值仅是响应进程自报身份，不能证明远端 A04、资源、许可证或授权。旧 MCP 缺少这些字段必须标记 UNVERIFIED，不从控制端推断。
`pc10_native_entry --expected-execution-host` 是现有本地入口的目标保护，可在已获准且认证的远程会话内使用。`request-run` 仍只连接实际执行该命令的本机 Task Scheduler，固定任务 ACL、策略与原生准入不变；不会自动连接远端。不传目标的旧调用仍保持本地语义。返回 execution_host 与原始操作结果。远程连接、认证和委托须另有实际既有获准通道；不同主机 SID 不应比较为相同账户。不得复制或新建原始账本。

MH05/MH07: existing queue/capability and original job/isolated status tools also accept `expected_runtime_id` and `expected_runtime_source_sha256`. Read response includes distinct `responding_runtime_id`, `responding_source_sha256`, `responding_started_at_unix`; historical `runtime_id` remains original job creator. On mismatch, do not read another endpoint's job or resubmit. After an authenticated reconnection, obtain fresh metadata, verify exact intended resource and original ledger/operation on the owning host, then read original state with the new responder identity. Same host name or matching source is not authenticated host identity; timeout/unknown does not permit replay. No remote state transfer, clock migration or solver launch added.

MH-R01: `request-status` observes only an existing fixed Task Scheduler action in the already authenticated execution-host session, with exact policy digest selector, task XML SHA-256, scheduler state, live instance IDs and no native/resubmission authorization. An explicitly pinned `request-run --expected-execution-host ... --expected-task-sha256 ...` verifies the previously independently retained task definition; requires enabled IgnoreNew policy and READY/no observed instances, returns original active status without Run if already queued/running. Old local callers retain their established behavior. No network transport, task registration, command arguments, credentials, or automatic retry added. Task scheduler metadata cannot settle original native claim. Use real authenticated channel if already enrolled; otherwise external commissioning remains required.

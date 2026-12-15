# COMSOL 原生执行与可编辑 MPH

## 适用范围

Windows 版 COMSOL Multiphysics 自带的 Java API 负责建模、网格、求解、结果计算、保存与重开。Python 只管理进程、原有审批与资源、计时和回执。原生路径不导入 MCP、MPh、JPype、Uvicorn，不需要 HTTP 监听或 COMSOL Server。MCP 保留为可选后备。此版本已在 Windows COMSOL 6.4 的 JDK 编译链接，未完成商业求解或 Desktop 修改验收。

内置 NativeRecipe 为独立的二维稳态导热例题，不是任意论文的默认物理模型。真实研究由 AI 根据已冻结的输入、单位、工况、材料、边界选择和目标量生成或调整该文件，在可信检出中审阅后重新编译、冻结源码摘要并走原任务的授权流程。不能从论文文本加载可执行代码。对其他模型提供对应的 verifyTree、results、extract 和 checkEdit，禁止把例题输出填到论文结果中。

## 安装和无会话检查

在新目录检出，保留旧环境，使用 Windows PowerShell 和 Python 3.10+。以下根目录仅为示例。编译检查需要 COMSOL 安装的完整 JDK。此版本未验证 6.1 和 6.3。

    python -m venv .venv
    .\.venv\Scripts\python.exe -m pip install ".[isolated]"
    .\.venv\Scripts\paper2simu.exe native check "D:\Program Files\COMSOL\COMSOL64\Multiphysics"
    .\.venv\Scripts\paper2simu.exe native identity "D:\Program Files\COMSOL\COMSOL64\Multiphysics"

也可用 scripts/install.ps1 -ComsolRoot "<Multiphysics目录>"。默认不装 MCP。只检查源码时用 python -S scripts/check_comsol_java.py "<Multiphysics目录>"。它只编译和加载方法签名，不调用 initStandalone，不占用现有模型。identity 只返回本机部署标识。升级后应重新核对原任务允许的摘要。相同显示版本可能对应不同提交。

## 原生运行

- 原生产任务继续使用已授权的单写者、资源域、原时钟和独立审核。受信任的宿主调用 server.comsol_java.execute_java，或注册 Python entry point 分组 paper2simu.native_hosts。函数接收原 operation_id，返回 execute_java 的关键字参数。paper2simu native hosts 列出已安装的宿主，paper2simu native run HOST OPERATION_ID 调用指定宿主，不合并会话。没有已批准的宿主时不得拼造上下文。
- 独立 Windows 试验可用内置 paper2simu native local "D:\授权目录\policy.json"。不需要额外插件。仅适用于已经获得单独批准的新测试，需有独立商业授权、空闲专用资源和原有受保护证据。它不是将旧 FYP 任务改为本地任务的途径。详见下一节。
- 按 server/native_first.py 选择首个符合实际任务的候选。comsol_java_api 求解必须有真实 host_binding_sha256、lifecycle_sha256、操作清单、能力摘要和合同要求的停止与时钟证据。前者绑定实际执行宿主，后者是 check 得到的实际源码摘要。require_editable_mph 仅在合同要求事前能力审查时设置。没有 Java 执行能力时可以选已有获准的 Batch、MPh 或 MCP。可选安装 python -m pip install ".[mcp]" 或 ".[mph]"。切换路径必须保留原作业与复核要求，禁止因超时、未收到回执、授权不明或求解失败自动重投。
- Python API 需要 bridge、scope、native_run_id、capability_receipt、root、cores、bind_owned。scope 的 model_sha256 对新建模型绑定全部受审 Java 源码，不接受已有 MPH 代替。bridge 为 NativeExecutionBridge，审核方在 comsol_java_lifecycle 核对实际安装、许可覆盖、核数、全部源码、实际操作和修改副本范围。bind_owned(child,row,run_id) 需把尚未初始化 COMSOL 的子进程纳入现有独占进程控制并返回 True，提供 owned_stop 及 verify_terminal。真实部署必须独立验证其停止能力。主机只可处理自己登记的子进程，不按名称结束进程。

## 独立 Windows 试验的证据绑定

以下仅适用于明确选定的 independent-java-test/1 试验入口。普通 COMSOL 连接依照 [T01](v070.md)，无需创建以下策略或证明。

沿用本地管理员受保护文件信任边界。执行者必须为原授权管理员。使用专用可信环境，程序与 JDK 由管理员控制。此入口不会核发商业许可或创建授权。独立测试的资源所有者应提供以下已有记录，原有严格审核要求适用时不要使用此入口。

|policy.json 字段|内容|
|---|---|
|schema、identity、owner_sid|independent-java-test/1、同一安装的 native identity 完整对象、实际授权管理员 SID|
|resource_id、case_id、operation_id|资源所有者批准的独立分配、物理工况和操作唯一标识|
|coordination_db、output_root、audit_dir|各自受保护的规范绝对路径。由资源方事前登记的空测试 Coordinator，唯一登记的空输出目录，单独的空审计目录。不得复用或重置有历史的数据库|
|cores、expires_ns、budget_seconds|正整数核数、原始 UTC 纳秒到期时间、正整数原生求解秒数|
|profile、mode、review|BASELINE_SINGLE_WRITER、SUPERVISED、ADVISORY|
|strict_required、human_hold、independent_veto、history|前三项必须为实际的 false，历史必须经核实为空数组。未知不等于空|
|license_evidence、allocation_evidence、capability_evidence|受保护的原始管理员证据引用，均为仅含 path、sha256 的对象|

三个引用文件的 decision 分别为 COMMERCIAL_ENTITLEMENT_VERIFIED、DEDICATED_NEW_TEST_ONLY、OWNED_JAVA_PHASE_STOP_VERIFIED。每份均包含原 expires_ns、binding_sha256（移除上述三个引用字段后，原策略的 server.review_authority.content_digest）及非空 records 列表，每个记录引用真实证明材料的 path 和 sha256。管理员必须已审核软件版本及模块、独占分配及原生停止验证。文件匹配不鉴别商业合同真伪。禁止自行声明未知授权，禁止复用生产域。该入口遇到已运行的 COMSOL、已有历史、持有、否决、权限不足或证据不符即停止。缺少这些条件仍可独立编译和检查。已有原生宿主不要求转用本机试验策略。

## 执行过程与结果

1. scripts/NativeComsol.java 只在资源方成功绑定进程且发送 PREPARE 后初始化官方 API。NativeRecipe.build 使用可编辑的全局参数、矩形、材料、固体传热、已有边界、自由三角形网格和稳态研究。示例矩形 100 × 50 mm，左右 310/290 K，其他边绝热。检查单矩形边界编号和实际方向后才可解释结果。预期面积平均温度为 300 K，独立例题建议事前绝对容差 0.01 K。此例不是之前固定网格的六组对照，不能替代其测试。
2. 生成并保持唯一求解器序列。通过原生计时和停止控制后，SOLVE 仅释放一次 runAll。求解返回后才允许 SAVE。对指定解数据集按 T、K 使用 AvSurface 读回。拒绝空解、非有限值、多个值、错误数据集及重开差异。读取结果不代表已通过科学验收。
3. 输出在唯一 comsol-* 子目录中。model.mph 为交付主文件，results.csv 为初次与重开数值，native.log、stdout.log、progress.log、events.jsonl 和 source/ 用于追溯。receipt.json 在成功核对并释放资源后写入。异常时保留现场，按原 operation_id 对账。不得把中间文件当成功回执。
4. 原模型移除后用 ModelUtil.loadCopy 读回。独立副本中修改现有 p2s_width、矩形 r1、高度、材料密度、hot 边界及网格、研究、绘图的标签。另存并重开验证。edit-copy.txt 指向编辑验证副本。该副本未重求解，不可当作计算结果。主文件和编辑副本应有不同字节摘要。

## Desktop 左侧模型树验收

在获准的独立环境关闭已有写入后，复制 model.mph，使用 Desktop 打开该副本。记录修改前后同一节点的设置页和模型树。修改原 p2s_width 为 120[mm]，原 Rectangle 高度为 60[mm]，宽度保留对参数的引用。Build All 后确认矩形变为 120 × 60 mm，矩形节点没有增加。修改原材料密度与原温度边界，再检查原网格、研究和绘图设置可改。另存新 MPH、关闭重开并核对原节点、选择和表达式。保留版本、文件摘要和警告。锁定或只读对象、仅导入网格或结果图均不能当作原生参数化树。

程序化修改验证只覆盖所检查的属性。缺少真实 Desktop 操作证据时必须保留 desktop_edit=NOT_RUN。改动后的副本需要重新求解才能用于新的物理结论。

[COMSOL 官方 Model API](https://doc.comsol.com/6.4/doc/com.comsol.help.comsol/api/com/comsol/model/Model.html) · [ModelUtil](https://doc.comsol.com/6.4/doc/com.comsol.help.comsol/comsol_api_general.47.15.html) · [传热边界](https://doc.comsol.com/6.4/doc/com.comsol.help.comsol/application_programming_guide.15.25.html) · [数值读回](https://doc.comsol.com/6.4/doc/com.comsol.help.comsol/comsol_api_results.52.007.html)

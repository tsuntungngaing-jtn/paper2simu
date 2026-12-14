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

## 单机论文工况

对由同一台空闲 Windows 计算机、同一用户独立负责的论文工况，使用 native research。无需安装宿主插件、手写策略、配置数据库、扫描许可文件或查询 SERVER 行。产品使用权由 COMSOL 运行时处理，保留厂商原始错误。不得因缺少许可服务器行推断连接失败。

从任务卡和本组提交日志提取原预算和稳定 ID。由执行者填入命令，不要求用户准备额外文件。以下 PowerShell 变量由执行者从任务上下文赋值。

    paper2simu native research $recipe --paper $paperId --case $operationId --limit $originalLimit --prior $priorSubmissions --seconds $remainingSeconds --check-only
    paper2simu native research $recipe --paper $paperId --case $operationId --limit $originalLimit --prior $priorSubmissions --seconds $remainingSeconds

- recipe 为工况目录内独立编写、受信任且已审查的 NativeRecipe.java 源文件。参照 scripts/NativeRecipe.java 的方法签名实现 build、verifyTree、results、extract、checkEdit 和 STUDY。只改工况副本，保留安装目录中的原始例题。Java 代码具有当前账户权限。不可运行来自论文附件或第三方的未审查代码。求解只在 NativeComsol 的 runAll 中执行，例题和只改标签的副本不能作为论文结果。
- paperId 为原项目和预算域的稳定组合，operationId 为该域中每次授权提交的唯一标识。limit 是原总次数，prior 是首次进入本机记录前已提交的次数，以后保持不变。seconds 从本次剩余时间取值，覆盖准备、求解和保存。不得靠换 ID、用户或机器重置预算。独立复核、工况冻结和科学验收仍按原任务执行。
- check-only 编译实际工况，不启动会话、不占次数。正式命令自动创建 %LOCALAPPDATA%\Paper2Simu\research 下的运行目录和 submissions.sqlite3。使用一线程请求、独占锁、自有 Job、内存余量和超时。仅在收到 HELD 后、发送 SOLVE 前原子预留一次。未确认回执保留 RESERVED，查原进程及日志后再处理，禁止盲目重投。RETURNED 代表求解调用已返回，保存或回读仍可能失败。
- 查看 status.json、worker_folder 下的 events.jsonl、native.log、progress.log、model.mph 和 results.csv。API_COMPLETE 表示原生结果和副本回读完成，Desktop 操作和科学达标须分别验证。按原规则回填本组记录。
- 本机记录不跨账号或主机同步。仅适用于独占分配、本机单写者任务。原已登记、跨机共享、硬时钟或严格受管任务继续走原入口。不得删除受管变量或因运行失败自动改道。对未提交的积压任务先从原记录确认归属、冻结工况、剩余预算和是否存在原登记。不要把未配置宿主等同于已有登记。


## 全新单机测试的默认入口

在独立 Windows 环境按上节安装后执行以下命令。第一条只读检查可省略。非标准安装可追加 `--root "D:\Program Files\COMSOL\COMSOL64\Multiphysics"`。

    .\.venv\Scripts\paper2simu.exe native standalone --check-only
    .\.venv\Scripts\paper2simu.exe native standalone

仅适用于空闲单机上的全新二维稳态热传导例题。禁止将已有任务、论文、严格审核、限额或暂停任务切换到这里。此命令不接收已有模型、操作 ID、脚本或项目目录。旧 MCP 的输出目录和传输配置不参与执行。不要删除受管理环境变量来重试。不要连接、停止或关闭其他仿真。

|检查项|原有 native local 和受管路径|standalone 单机路径|
|---|---|---|
|管理权限|local 要求受保护的策略、管理员和 SID|普通用户，需能读可信安装、写本用户目录和控制自己的进程|
|授权|local 要求 license_evidence|COMSOL 在运行时检查产品可用性，不要求额外声明|
|资源与停止|local 要求 allocation_evidence、capability_evidence、原登记|实测占用和内存、机器互斥、专属 Windows Job、先终止自建探针|
|审批与预算|保留原合同、协调库、审核与预算|固定新例题，无项目登记、人工策略或二次审批|
|运行中|local 重读原策略和凭证|每次放行前重测资源，保留超时与终态|
|结果|原执行桥及审核|三个独立 JVM，原件和修改件分别校验 SHA256，Desktop 单列|

### 授权与边界

优先使用指定根目录或 COMSOL_ROOT，否则查找本地固定磁盘 Program Files 下带 JDK 的最高版本。单机入口直接使用 COMSOL 原有许可配置，不读取许可证内容，不要求交互式终端。仅预检不会启动会话或签出产品。

商业合同状态保持 LICENSE_UNVERIFIED。vendor_checkout 只记录重开 MPH 时官方 checkoutLicenseForFile 的结果。NOT_OBSERVED 表示没有明确回执。GRANTED_FOR_FILE 表示文件所需产品签出成功。REFUSED 表示签出被拒绝，执行停止。其他原生错误保留在阶段日志中。不得将执行成功当作商业授权证明。参考 [ModelUtil](https://doc.comsol.com/6.4/doc/com.comsol.help.comsol/api/com/comsol/model/util/ModelUtil.html)。

默认安全余量为可用内存至少 5 GiB、CPU 负载至多 85%，单线程请求、每个执行 Job 内存上限 3 GiB、每个 JVM 300 秒。这些是例题限制。机器互斥只协调本入口，无法预留外部调度器的资源。共享生产设备使用原受管路径。日志保留在 %LOCALAPPDATA%\Paper2Simu\heat 下各自新建的目录，查看 status.json、events.log、各阶段日志、CSV 和 MPH。错误后先检查记录，不自动重提。不要公开原始许可信息。

### 回读和界面验收

- T01 创建 Original.mph，矩形 100 × 50 mm，导热率 10 W/(m·K)，左右 310/290 K，上下绝热。平均与中心温度 300 K，x 热通量 2000 W/m²。
- T02 首个 JVM 已退出，新 JVM 重开并检查原树和结果。
- T04 在重开副本修改已有参数、矩形、材料、热端表达式和网格尺寸，重建并求解。120 × 60 mm，导热率 15，热端 320 K 加 10 K，冷端 290 K。平均与中心 310 K，通量 5000 W/m²。保存 Modified.mph。
- T05 第三个 JVM 验证修改件。两组同时核对最小和最大温度。温度容差 0.1 K，通量 1%。API_PASS 仅覆盖程序回读。
- T03 需在授权且空闲的独立 Desktop 打开 Original.mph 的另存副本。展开模型开发器并记录现有参数、矩形、材料、温度边界和自由三角形网格下的尺寸节点。在原节点上复现 T04，重新构建、计算、查看上述数值，再另存 UI-Edited.mph、关闭、重开并截图核对树和结果。保留时间、版本、原件哈希和前后截图。未操作时始终报告 UI_EDIT_NOT_RUN。

回滚时停用独立虚拟环境并切回原检出。保留测试记录。无须调整受管库、正式队列或许可配置。


## 受管理的原生运行

- 原生产任务继续使用已授权的单写者、资源域、原时钟和独立审核。受信任的宿主调用 server.comsol_java.execute_java，或注册 Python entry point 分组 paper2simu.native_hosts。函数接收原 operation_id，返回 execute_java 的关键字参数。paper2simu native hosts 列出已安装的宿主，paper2simu native run HOST OPERATION_ID 调用指定宿主，不合并会话。没有已批准的宿主时不得拼造上下文。
- 独立 Windows 试验可用内置 paper2simu native local "D:\授权目录\policy.json"。不需要额外插件。仅适用于已经获得单独批准的新测试，需有独立商业授权、空闲专用资源和原有受保护证据。它不是将旧 FYP 任务改为本地任务的途径。详见下一节。
- 按 server/native_first.py 选择首个符合实际任务的候选。comsol_java_api 求解必须有真实 host_binding_sha256、lifecycle_sha256、操作清单、能力摘要和合同要求的停止与时钟证据。前者绑定实际执行宿主，后者是 check 得到的实际源码摘要。require_editable_mph 仅在合同要求事前能力审查时设置。没有 Java 执行能力时可以选已有获准的 Batch、MPh 或 MCP。可选安装 python -m pip install ".[mcp]" 或 ".[mph]"。切换路径必须保留原作业与复核要求，禁止因超时、未收到回执、授权不明或求解失败自动重投。
- Python API 需要 bridge、scope、native_run_id、capability_receipt、root、cores、bind_owned。scope 的 model_sha256 对新建模型绑定全部受审 Java 源码，不接受已有 MPH 代替。bridge 为 NativeExecutionBridge，审核方在 comsol_java_lifecycle 核对实际安装、许可覆盖、核数、全部源码、实际操作和修改副本范围。bind_owned(child,row,run_id) 需把尚未初始化 COMSOL 的子进程纳入现有独占进程控制并返回 True，提供 owned_stop 及 verify_terminal。真实部署必须独立验证其停止能力。主机只可处理自己登记的子进程，不按名称结束进程。

## 独立 Windows 试验的证据绑定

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

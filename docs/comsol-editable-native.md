# COMSOL 官方 Java API 与可编辑 MPH

适用于可信源码检出或完整 Skill ZIP。官方 Java API 可直接使用 COMSOL 模型对象，MCP 是独立工具传输层。使用原生路径时不要求同时安装、启动 MCP。Java API 本身不能替代任务调度、资源登记和审核。保持原任务单写者、商业许可、资源归属、历史、截止、停止能力与独立否决。不要同时操作另一会话中的模型。

## Windows 安装检查

使用已安装 COMSOL 自带的 JDK 和 API 文件。参数为本机可信的 Multiphysics 根目录，不能指向下载的未知运行时。使用 Python 3.10+ 标准库即可，无需 MPh、JPype 或 MCP。

    python scripts/check_comsol_java.py "D:\Program Files\COMSOL\COMSOL64\Multiphysics"

只在临时目录编译并链接 scripts/EditableMph.java。COMSOL_JAVA_API_LINKED_NO_SESSION 仅表示接口可加载。检查不启动 COMSOL 会话，不读取模型，不证明许可、求解或 UI 编辑。缺少捆绑编译器只影响此检查。不要把它扩展为其他线路的依赖。

## 宿主接入

server.native_first 的 comsol_java_api 为受控宿主提供 build、inspect、readback 候选。宿主在实际操作前核实原授权和正式证据，必须能提供现有操作能力摘要及 host_binding_sha256。仅有安装、类加载、JSON 声明、试验报告都不能授予写权限。仅在原任务要求事前核验可编辑树能力时，在 build 请求中指定 require_editable_mph=true，各线路需同时提供 editable_tree_sha256，指向同一实际版本和建模方法可生成原生可编辑树的证据。不会把这个摘要当作本次模型的验收。不得用空白或合成摘要。未获得可编辑能力证据时，可以独立执行获准的试验，不能预报正式交付通过。

选择顺序为现有符合条件的保存解读回、官方 API、适用的 Batch、直接 MPh、最后 MCP。Batch 不能用于从零建模。当前纯 Java 代码是可编译的宿主调用示例和能力验证，未提供通用进程管理、自动写入或求解器。求解仍用已登记的 Batch、MPh 或 MCP 适配器。未安装原生宿主时保留有资格的 MCP 路线。严禁因许可、历史或资源未决切换路线。没有 HTTP 监听时可使用 scripts/comsol_stdio_check.py 检查单独的 MCP 传输。

## 修改已有节点的验收

在合法授权的专用环境，由受控宿主分配全新空模型，运行 EditableMph.buildFixture。调用 checkpointFixture(model, privateStaging, false)，由宿主核对文件哈希和读回。仅在独占的已批准暂存目录中调用。原件只读保留。由宿主用 ModelUtil.loadCopy 分配独立副本，运行 reviseFixture 和 checkpointFixture(copy, privateStaging, true)。函数修改已存在的 p2s_width 和 comp1/geom1/r1 的尺寸，检查几何节点的标签集合不变，保存并重新加载核对表达式。方法不能自动证明 UI 可编辑。试验不应占用正式预算。

关闭写入会话，在 COMSOL Desktop 打开原件的另一份副本。先记录 Parameters 里的 p2s_width=100[mm] 和 Geometry 中原有 Rectangle r1 的尺寸表达式。将已有参数改为 120[mm]，双击原矩形把高度从 50[mm] 改为 60[mm]，保留宽度引用。Build All 后测量 120 × 60 mm，检查没有新增矩形。另存新 MPH，关闭并重新打开，核对原节点、表达式和尺寸。保存前后模型树、设置页、文件哈希、实际版本及原生错误。只新增一个节点、导入网格或打开结果图片均不能通过此项。

正式模型另对 AI 创建的已有材料、边界选择、物理场、网格和研究设置逐项检查。几何试验不外推到这些节点。无 Desktop 证据时报告 UI_EDIT_NOT_RUN。不能把锁定、只读、外部导入或只有结果的对象描述为全树可改。

[COMSOL 官方 Model API](https://doc.comsol.com/6.4/doc/com.comsol.help.comsol/api/com/comsol/model/Model.html) · [ModelUtil](https://doc.comsol.com/6.4/doc/com.comsol.help.comsol/api/com/comsol/model/util/ModelUtil.html) · [Desktop 模型对象](https://doc.comsol.com/6.4/doc/com.comsol.help.comsol/application_programming_guide.15.30.html)

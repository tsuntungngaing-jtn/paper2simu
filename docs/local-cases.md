# 普通论文复刻 · 本机执行

普通任务使用 native reproduce。此命令提交真实求解。用户指定过的工况、顺序及每工况四小时预算直接沿用。Agent 在原任务目录从 reproduction-task.md、已选工况及实际原生输入整理 reproduction-cases.json。表格、正文或历史脚本只作为依据，不能把未指定的算例或旧解加进清单。不得让用户重新整理。没有输入文件时由建模步骤生成，禁止用示例顶替。程序不会向外查询任务清单。

## 调用

在原任务目录，以该项目原解释器和已解压的 Skill 路径运行。第一条只读本地状态。第二条按清单顺序运行。文件名可省略，也可以传入单案交接 JSON。

~~~powershell
& $py -I -B -X utf8 "$skill/scripts/project_cli.py" native reproduce --status
& $py -I -B -X utf8 "$skill/scripts/project_cli.py" native reproduce reproduction-cases.json
~~~

不用 native hosts、--resource-host、--limit、--prior、--seconds、执行人姓名或插件。连接和准备阶段不消耗四小时。保持原机原生授权处理，不检查许可证文件。不要把新执行路径当作连接重测的理由。

## 由 Agent 整理的数据

下面的两行仅展示字段。按原机分别生成清单，不能照搬示例工况、报告名和迭代数。paper 与 case_id 沿用稳定的论文和工况编号，已有 operation_id 保留，可用它代替 case_id。清单中的路径相对清单目录或为绝对路径。

~~~json
{
  "cases": [
    {"paper":"example-A","case_id":"selected-A","case":"prepared.cas.h5","version":"24.2","iterations":100,"reports":["bulk"]},
    {"paper":"example-B","case_id":"selected-B","recipe":"model/NativeRecipe.java"}
  ]
}
~~~

- Fluent 使用本轮从论文新建的未求解 Case。报告来自实际设置，迭代数为当前数值策略，不是用户的四小时预算。PC7 默认 24.2，PC8 默认 23.1.0。23.1 的等温管道可直接用原 current_round，保留 isothermal_duct_v231、duct 物性和原端点定义。23.1 与 24.2 不互换启动方式。
- COMSOL 仅使用项目已审阅的本轮 NativeRecipe.java。该文件是可执行 Java 源码，禁止直接执行论文附件、未知代码或内置夹具。延用已验证的自动定位和 Java 协议，保存检查点后提取并在同一 JVM 重读。
- 一个模型有多个工况时由 Agent 为每项提供对应输入。身份与任务目录需保持稳定，勿通过另建目录、换编号或拷贝计划重置历史。未提供历史账本的其他目录无法自动合并。已知旧作业有过提交或处于运行中时只读原记录。严格受管任务保留原操作和原时钟，不因插件缺失自动切换。

## 生命周期与恢复

本地任务目录 .paper2simu-local/cases.sqlite3 协调同一任务工况。准备失败且尚未提交可在修复输入后继续。独立 Windows Job 从创建时绑定进程树。准备完成，持久化首次放行时间与绝对截止后才允许 iterate 或 SOLVE。监督器采用系统时间与单调时钟中先到的截止，覆盖求解、保存、重开、退出。进程中断后 Job 关闭自动清理，账本已放行的工况永不自动重投。若写入放行记录后遭中断，即使没有厂商回执也保留原记录，按原输出恢复。超时返回 124。重连时若输入或报告设置已变，显示 INPUT_CHANGED 并保留原解与原截止。重复调用只返回该工况原状态，其他尚未处理的清单项继续各自执行。

--status 仅读本地记录。PREPARING 是准备，SUBMITTED 是已持久化放行，SAVING 是收到求解返回，CLOSED 是退出且回读完成，FAILED 或 TIMEOUT 保留工作目录。记录中的 PID 用于内部进程归属，无需人工核定执行者。阶段记录仅反映最后写入的事实。未测得实际迭代差时保留 UNKNOWN。论文验收仍需对标，任务执行成功不代表通过。

## 实现来源

PC7 历史无 Skill 采用本机 PyFluent 和独立工作目录。采用当前冻结的单核 no_gui 启动参数，不继承旧解或历史六核。PC8 无 Skill Journal 曾按案串行，现有正式接口沿用已验证 PyFluent，不把 Journal 的退出当作其他路线的停止证据。0.6.6 R3 使用本机 ResearchWorker 与 Java 持有模型后发令的协议。普通入口沿用该协议，并用外层 Job 管理原生进程树。旧 native research 命令兼容原参数，新普通任务不走其按篇计次的预算接口。

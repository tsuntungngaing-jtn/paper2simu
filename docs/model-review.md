# 双求解器模型审查与局部恢复（0.7.0）

A01 和 A03 可按现有论文输入和原生读回整理一份 JSON 模型快照。A06 只建议修正范围，A04 仍是唯一写者。已有正常求解路径不要求补造快照。这个命令只读，不签发权限、不执行模型文本、不启动程序、不写日志或申请许可。

## 用法

发行目录中执行 `python -m server.cli model-review examples/model-review.json`，安装后也可用 `paper2simu model-review FILE`。示例为合成数值，非论文证据。首次结果中 revision 为分段摘要的 SHA256。将结果保存在任务目录，新快照另存，parent_revision 填前一结果的 revision，再执行 `paper2simu model-review NEW.json --previous ORIGINAL.json`。也可把 ORIGINAL.json 换成上次完整审查回执。前版或摘要不一致时只拒绝本次比较。旧版本覆盖防护仍由现有事务与原日志执行，本工具不承担并发写锁。

- solver 取 comsol 或 fluent，dimension 取 2 或 3。geometry、materials、physics、mesh、study、reports、comparison 是分段对象，填入真实影响设置的值、单位、模型标识及必要的外部文件哈希。不要只用可变文件名。选区 selections 为逻辑名称到实体维度和正整数实体编号列表的映射。来自同一几何版本，禁止跨构建复用编号。实际软件使用字符串名时由主机保留名称到原生编号的映射。
- boundaries 按 [样例](../examples/model-review.json) 声明唯一 id、physics、selection、kind。检查每个被引用选区的维度和非空性。按实体而非名称查同物理场重叠。多条件叠加可能合法，须核实，不自动删边界。不同物理场可以共面。
- 三维均匀 heat_flux 逐面汇总 area_by_entity_m2 后乘 flux_w_m2。仅对独立给出的 specified_power_w 比较差值。用最终几何选区积分，不用包围盒或全底面积替代局部加热。缺面不补零。二维厚度、轴对称、非均匀载荷及体源须另行积分。端段覆盖欠定时分别记假设和证据。
- diagnostics 采用 [实测 SI 数据格式](v070.md)。声明 Re 与实测 Re 分开，先核对截面、体积与质量流量、分支、特征长度、物性取温。多出口质量与能量按流出为正，先区别论文误差和控制体残差。差值提示不新增验收阈值。漏项不作通过。输入来源、统计窗口和原生回执由 A08 留档。
- revision 仅覆盖模型段，诊断与故障备注不改变模型版本。实际负载、边界或材料变化须更新对应模型段。首次 affected 是初始清单。changed 是直接变化，affected 是保守下游范围。修改几何要核对选区、网格和物理设置；修改入口重查解和报告；仅更改表达式时先复用已保存且身份一致的带解模型。若旧解没保存所需场，明确缺项，不能据此自行追加求解。上一版快照与原生带解文件分开保留，回退定义不代表恢复了解。模型哈希、软件 build、数据集和授权仍需按原合同核对。
- 只读结果不证明模型有效。exit 0 表示能生成报告。issues 为空也不代表模型完整、收敛或达标。检查结果不自动调参、创建任务或修改预算。

## Fluent 和 COMSOL 故障定位

| fault | 第一项证据 | 恢复范围 |
|---|---|---|
| LICENSE | 原始报错、当前归属会话和实际安装路径 | 先排查再考虑重连，禁止重复启动 |
| TUI_ERROR | 首条失败命令、交互提示、工作目录及 build | 暂停后续依赖命令，保留 transcript |
| NEGATIVE_VOLUME | 缺陷实体、尺度、局部网格及界面 | 先排查网格，不能用松弛因子修复负体积 |
| BACKFLOW | 出口位置、回流温度和相、压力基准 | 判别物理回流和边界截断，改几何前核对论文 |
| DIVERGENCE | 首次异常迭代、压力基准、材料单位和初场 | 联合目标量与残差排查，禁止默认再开一次试算 |
| CFL | 最小单元长度、速度尺度、时间步单位 | 只提出有依据的建议 |
| UNDEFINED_EXPRESSION | 已保存解、Study、Dataset、变量作用域及工况索引 | 先单独恢复后处理 |

Fluent 在做湍流选择时先核对流态、入口湍流信息、近壁处理和相应 y+ 范围。不要给层流例套湍流要求。按已有版本真实可用接口观察会话，无需另起 MCP。观察压降、温度、流量等目标量的变化，实际退出状态与论文误差分开记录。

## 设计来源

[scut-comsol](https://github.com/laoyanmengmengxue/scut-comsol/tree/49a4553c14b4ee031469696898f256791efec1ee/comsol_agent) 的 compact、stages、runtime 启发选区、热量、依赖及版本检查。[fluent-cfd-skill](https://github.com/cavoiie/fluent-cfd-skill/tree/bdc191924c5619b3c160b33925b78f88376f7819/references) 启发故障和边界检查。两者均为 MIT。本版独立实现离线规则，没有引入第三方服务、完整建模编译器或另一个状态数据库。

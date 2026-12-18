# Q14 普通任务的覆盖与边界

本轮只使用临时工况、模拟厂商接口、Windows Job 和隔离数据库。禁止把本记录视为 PC7/PC8 实测回执。对照 PC10 原记录，024 run21 曾比较物性方案，005 的 04 曾区分入口与离散修订。历史回放只复核选择，没有重建模型。024 的 construction + study 和 005 的 COMSOL controls 仍走各自原路径。本次扩展作用在原先候选耗尽会停止的 Fluent channel 任务。没有把旧案转换成新案。

|工作单|实际调用与行为|边界|
|---|---|---|
|1 论文资料、查重|online_admission.admit 核对三机证据来源与本机保留记录，science_inputs.reconstruct 复原取值，adaptive_repair.inspect_result 在生成前重读原文和知识库。excluded_values 同时约束基准、预制和生成值。|三机原始别名及排除值由 AI 依据证据整理。没有联网自动遍历三机。|
|2 首算|attended_revision.candidates 检查公式、预制模型、模板和改动范围，science_workflow 固定参数、模板摘要和授权。campaign.one 仍走原求解器入口。|必须具备匹配的原生基准和可复建模板。未知拓扑不能凭名称套用。|
|3 终态|adaptive_channel.check_row 在下一轮前查提交次数、截止、原生退出、重开前后计数和残留，原检查点另核。|缺数据停下，不补造计数。无权对旧 33860 追加补证。|
|4 误差诊断|assumption_search.loss、retain 逐项评分，保存最差归一误差、变化和预测偏差。inspect_result 分析来源、失败领域及匹配页。|预测使用邻近两点局部斜率，不作因果断言。定义或原文冲突停下。不会自动把缺失报告当零。|
|5 自主建模|耗尽后 propose 给出未试点。授权使用 research_agent 时，respond 读取原文片段、带符号误差、历史预测与实测，查询知识库。合规的 AI 建议可替换数值。channel_revision.candidate 校验模板只有指定位置变化，prepare 在原截止内生成新网格与模型，读回后登记新哈希。|只有一个有证据的连续假设轴。不是任意 CAD 重写、物性枚举或网格档位。AI 未启用时使用规则，接口异常按原策略回退或停止。|
|6 复算与回退|case_revision 和原入口运行新案，attended_revision.audit 查模型、原时钟、评分及选择。model-decisions.json 记录轮次。重放只读取缓存。|回退选择不可变最佳结果，不重投。只有已有队列允许且审计通过才可推进。未证明断线无人值守或跨机自动换篇。|

新任务使用 prepared_study=true、template_type=channel、原授权 revision 和非空 improvement.prepared。首算前由 AI 将下列字段填入 improvement，只有已有授权允许使用该 Agent 时才启用 research_agent。示例为测试数据，不带提交许可。max_revisions 是预制与新建合计上限，不随候选耗尽增加。

~~~json
{"max_revisions":3,"research_agent":true,"after_prepared":{"authorized":true,"builder":"channel","axis":"base_m","excluded_values":[],"hypothesis":"基板厚度改变导热温降","evidence":"测试用假设，正式任务换成真实出处","prediction":"厚度增加使温降上升","falsifier":"温差不变或反向变化"}}
~~~

同名 inputs 的 assumed_range 必须有来源、依据、单位、初值与上下限。禁止修改已有封存任务。没有当前任务的模型构造器、来源、许可或时限就保持停止。首算前不明确开启的任务保持原行为。回滚仅弃用隔离候选并继续使用原包，保留所有账本与预约，禁止通过回滚重投。

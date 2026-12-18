# C3 隔离候选
适用于新工况。R4 保持原 P2S_R4=1。只读补证入口为 python -B -m server.science_workflow --research-only task.json 或 python -B -m server.uncertainty_plan task.json。只写任务目录中的新证据和草稿。RESEARCH_REQUIRED 返回 2，REVIEW_READY 返回 0，仅表示可送既有复核。
原始任务保持不变。查 continuation、c3-research、c3-physics、r4 和 draft-r4 文件。重跑相同输入复用记录。若已有本地账本或提交标记，转原版本对账。未满足的结构、定义、图示或冲突需新证据，不可重置批次。原批次只有未登记为终态的项目能继续。正式执行仍需 C2 原有经核实的身份及授权。事后分析标 RETROSPECTIVE_ONLY。禁止把文本识别解释为原生模型或独立签名。

"""Diagnostic actions only. No native API or write permission."""


def actions(event):
    queue = []

    def add(domain, action):
        queue.append({"domain": domain, "action": action, "read_only": True})

    if event["state"] == "TIMEOUT":
        add("solver", "原截止已到，只读归档已有结果和终止回执，不再提交")
    if event["state"] == "FAILED":
        if not event["returned"]:
            add("solver", "定位原生日志首个失败点与最后有效检查点，确认是否实际迭代")
        elif (event.get("checkpoint") or {}).get("pair") == "HASH_MATCHED":
            add("metric", "保存对摘要相符，分别核对独立加载和非有限报告，禁止以重开代替有效提取")
            add("flow", "对照出口回流、质量差与同一面的面积平均和质量加权温度")
        elif event["save"] == "RECEIPT_ONLY":
            add("solver", "核对保存回执及文件摘要，定位独立重开失败处")
        else:
            add("solver", "检查保存错误栈、自动存档步数和配对数据，仅从已有检查点恢复诊断")
    if event["termination"] == "LIMIT_UNCONFIRMED" or (
        event["returned"] and event["termination"] == "UNKNOWN"
    ):
        add("numerics", "核实终止原因、末步残差与原文要求，未确认收敛时不校准")
    if event["returned"]:
        add("metric", "核查原生报告分量与有限值，复核积分面、正负号、单位与周期倍数")
        add("thermal", "涉及传热时按同一控制体对照壁热与净焓增，诊断量不代替原指标")
    return queue

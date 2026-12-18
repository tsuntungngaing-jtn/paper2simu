# Ordinary workflow · 0.7.0 feedback23
Use scripts/project_cli.py workflow campaign.json --built --execute for an authorized sequential list.
Example {"authorized":true,"tasks":[{"task":"02/task.json","paper":"P","case_id":"B","operation_id":"op-B"}]}.
Use a separate directory per selected original case. Reuse the same campaign and directory on restart. Never clone a running case. Omit --execute for a list preview. The campaign does not own or reset solver time. A running or ambiguous job must be reconciled before advancing.
For a single prepared workflow use autonomy.authorized=true within the authorized scope. Provide paper_file, plan, metrics, locked inputs, supported model bindings and evidence-based unknown ranges. Java implementation controls support signed inlet readbacks and bounded resolution checks. These diagnose implementation, never fit reported parameters. Inspect campaign-results.json, outcome.json, native ledger and decision trail together. No further supported control is not success. A genuine same-route stop fixture is required for automatic revisions. Direct case_flow revise remains a single transaction.

## Queue candidate Q1 · 024 and 005
Use the isolated package's scripts/project_cli.py. For a fresh batch only, list explicitly selected tasks in order relative to the target JSON folder. Each task must have its own directory.

    python -I -B scripts/project_cli.py workflow campaign.json --draft 024/task.json 005/task.json
    python -I -B scripts/project_cli.py workflow campaign.json --progress

Draft creation is exclusive and writes authorized=false. Set authorized=true only for work already covered by the user's selection and authorization. Preview with workflow campaign.json before using the documented execution command. Progress reads an authorized list, its existing manifest and local ledgers without dispatch. Counts refer to task outcomes. A processed task can be below target. Read per-case report paths for metrics. Different live files may reflect different observation times.
A study brief need not contain plan. The scheduler checks the case ledger directly, including revisions, before dispatch, before skipping an existing result and after dispatch. RECONCILE_ACTIVE means stop and audit the original case. Do not delete the manifest or copy a running task. Do not mix scripts from other archives. This candidate does not detach the supervisor or implement automatic orphan recovery.

## Q2 · Ordinary workflow, comparison and reporting
Run from the directory containing supervise.py with the approved local Python environment. Use an independent local terminal for long work. These commands preview by default. Add --execute only for an authorized fresh run or an audited campaign continuation.

    python -I -B supervise.py workflow campaign.json --require-independent
    python -I -B supervise.py compare path/to/task.json --require-independent
    python -I -B scripts/project_cli.py workflow campaign.json --archive new-folder

The independence check refuses execution inside a Windows Job. Passing that check does not guarantee survival of a terminal closure, logoff, crash or shutdown. Keep the independent terminal open. The wrapper launches the existing CLI once. It does not acquire native Job handles or issue retries. Use the original package and authorization for existing comparison experiments. Never change a grant to reuse an older transaction. This candidate requires its own matching archive and fresh comparison selection.
The witness folder beside the task records the command, task and manifest digests, launcher PID and exit. A virtual environment launcher PID can differ from the supervisor PID. Inspect the ledger and native receipts separately. CLI success alone cannot prove closure. An interrupted witness is incomplete. Do not resubmit unresolved work.
On return from an executing workflow the wrapper exports a new snapshot. The archive command also supports an original single task. It never starts a solver. It joins local Job identity, asset, and trial directory where recorded. A single baseline without improvement history uses the full Job key and asset. Export success describes file creation only. Check incomplete, per-trial bound, native status and individual metric results. Elapsed nanoseconds cover the recorded iterate call. Relative errors in CSV are fractions. No value is inferred from absent history. Prior snapshots and task cards remain unchanged.

## Q7 online paper workflow
Use ../window.py relative to the package root (beside the paper2simu directory) only when the user selects attended execution. Keep the session active to completion. Never fall back from independent mode. Original independent command: python -I -B paper2simu/supervise.py workflow CAMPAIGN --require-independent --execute.
For fresh authorized prepared Fluent cases only, use python -I -B -X utf8 window.py --window-online ABSOLUTE_PACKAGE_ROOT ABSOLUTE_CAMPAIGN_PATH for preview. After checking selection, run the same command with --execute. Keep managed and comparison routes separate. Do not use old jobs, reset deadlines or retry an uncertain execution. Stop and reconcile if interrupted.
Cross-check original papers, alias IDs and physical conditions across all three hosts before selection. Include crosscheck with host (uppercase computer name) and sources mapping PC7, PC8 and PC10 to evidence references in campaign.json. This is an operator attestation. The guard also reserves normalized paper/case and input digest locally. Each case requires reproduction-task.md from the package template, original source, task.json and plan with case_sha256, fresh prepared case in the same tree. Use the actual native interface and verify boundary values. No automatic model or residual override. Keep all warnings and scientific review separate from native completion. Each requested metric must have error strictly below 15 percent, with prior absolute criteria near zero.

## Q9 attended checkpoint continuation
For a new prepared steady Fluent baseline on the Q7 attended route, select checkpoint_interval (integer >=5) in the plan. Validate segmentation for that case. To authorize ONE automatic continuation if the inner supervisor dies unexpectedly, require allow_checkpoint_continue=true in the plan and continue_on_supervisor_loss=true in campaign.json. Preserve the live outer window, its Job and both original deadlines. Do not enable continuation for cancellation, managed/revision routes, changed data or previous transactions. Never rerun a pending campaign. On loss the original ledger stays on hold, even after a verified continuation. Inspect continuation/verified.json and progress.json under the original run. Completion of a continued calculation is not science acceptance. No background service, offline ownership or restart on total owner loss.

## Q10 attended reentry for new prepared steady Fluent campaigns
Only on explicit queue authorization use the package sibling queue_entry.py via the same managed interpreter with -I -B -X utf8 and absolute queue.json. On task reentry invoke that same command first. Never relaunch the ordinary campaign separately. No offline or reconnect event service is installed. A STOP file in the queue directory blocks execution. A reboot, changed inputs, missing receipts, or interruption during continuation requires review. Never infer cancellation from transport loss. Do not use for legacy work.
queue.json requires authorized, resume_after_owner_loss and advance_after_verified_native true plus campaigns as a fixed ordered list of relative campaign paths. Each has one distinct prepared task, authorized and queue_witness true, continue_on_supervisor_loss false. Each plan requires allow_checkpoint_continue true and integer checkpoint_interval >=5. Keep the existing admission evidence, native hashes and revision rules. RECONCILED_CONTINUATION preserves unknown original exit, original deadline and one submission. It permits native advancement only after a complete independently verified continuation. Archive continuation files and review the scientific metrics separately. No automatic scientific pass.

## Q11 论文误差驱动修订

新论文先核三机原始账本、同点异名、跳过记录与队列归属。按 prompts/paper-reproduction-task.md 建 reproduction-task.md。原文给定值、参考指标、单位、观察面、统计窗口与近零绝对容差在首算前固定。只有未报告且有来源依据的参数可填写 inputs.<参数>.assumed_range，记录 lower、initial、upper、unit、source、basis。已有 reported 值不得降级为假设。模型建案时为各个候选点生成新原生文件，记录改变的输入、原生读回、其他固定设置不变的检查与文件摘要。不能为了达到数字而改入口工况或论文目标。

窗口继续使用原 queue_entry.py。对本次明确允许修订的新案，任务卡设置 prepared_study=true，revision.authorized=true，revision.reason 说明允许范围，improvement.max_revisions="until_deadline"，improvement.prepared 为原生候选清单。每项包含 point（全部可调输入）、case（同目录相对路径）、sha256、parent_sha256、origin="NEW_FROM_PAPER"、source。禁止用旧模型换名。无合法修订输入须报缺口，禁止将 baseline-only 说成已开启修订。保留独立入口、三机查重、首算及同源硬停夹具的守卫，不允许复用其他任务凭证。

普通执行先看终止和设置读回，再核指标提取、单位和边界。只有有效结果且具备有据假设时才进入条件搜索。以逐项误差评估，保护已达标项，候选更差则回退至保留轮。批次结果和 improvement.json 保存各次判断，REVISION_AUDIT 列出实际选择。原生候选用尽、预算耗尽、时间不足均不是科学通过。子案活动或身份不明、缺重开、变更目标、受阻时暂停。中断的修订子案不套用基准重连，不另起新四小时。条件探索与独立验证必须分列。未改动已有构造器、COMSOL 纠偏或独立运行权限。


数值纠偏专用 improvement.resolution_axis=mesh_cells。唯一可变输入为实际正整数单元数，基线和原生候选按原文依据严格递增，禁止物理量联调。每轮通过终止、读回和诊断门后，误差未达标才尝试下一档。保留误差最小的合规历史轮用于诊断，报告最后实际网格及全部误差，不以择优证明网格无关。

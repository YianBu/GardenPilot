# 每日执行流程进度保留与重跑跳过

每日任务页「执行流程」里已完成的步骤会按逻辑日保留到下一次刷新时间点（设置里的每日刷新时间，默认 05:00），重新打开页面或重启 GardenPilot 后仍显示为已完成。再次点击「运行任务」时，已标记完成的步骤自动跳过，只执行剩余步骤；若当天全部步骤都已完成，会提示「今日执行流程已全部完成，无需重跑」并直接结束，不再启动游戏。

- 存储：`config/daily_progress.json`，按游戏记录 `{ "day": "YYYY-MM-DD", "steps": { "步骤 key": "HH:MM" } }`。逻辑日以 `daily_reset_hour` 为准，刷新时间点之前仍算前一天；到点后旧记录自动失效（新一天第一次写入时整体替换）。
- 页面恢复与展示：`garden_pilot/daily_progress.py` + `garden_pilot/ui_flow.py` 的 `DailyFlowMixin`。页面初始化 / 配置变更时从存储恢复当天已完成状态；步骤被状态回调或逐项结果确认完成时写入，逐项结果失败/待核验时撤销当日的完成标记（避免误跳过）。
- 实况步骤（`daily_live_steps`）：五个游戏都把 `launch`（游戏启动）、`login`（大世界）作为流程最前面的实况步骤，`monthly`（月卡）都是可选步骤。它们没有逐项结果：启动、登录由状态推进并直接写入当日进度——启动器结束时状态「启动完成」收尾「游戏启动」（`DailyFlowMixin._complete_launch`），状态「启动引擎」/「等待回到大世界」进入「大世界」，首个任务步骤开始时经 `_advance_to_step` 收尾启动/登录并写入。白银之城只允许实况步骤按状态写入，工作步骤仍只认执行器的逐项结果（`_accept_live_progress` 返回 False 时 `_persist_done`/`_forget_done` 仅放行 `daily_live_steps` 中的步骤）。
- 可选步骤（`optional_steps = ("monthly",)`，小月卡弹窗）：有就完成、没有也不是一定要完成。引擎识别并处理后，每日页日志钩子调用 `_advance_to("monthly")` 直接记为完成并写入当日进度（鸣潮「发现月卡提示，点击领取」；异环「检测到月卡弹窗」；蓝色星原 / 二重螺旋由 `runtime.engine.headless.simplify_engine_line` / `dna/engine_runner.simplify_engine_line` 把引擎日志转成「发现月卡提示，点击领取」；白银之城 `sp/engine/monthly_card.py` 的「领取月卡」「关闭月卡弹窗」）。没有出现时，流程推进到后续步骤或本轮结束时把该步骤记为 `skipped`（灰色短横，说明「未出现月卡提示」），不占编号、不计入完成步数，`daily_flow_progress()` 也不把它算进总数；页面重新打开时若必走步骤已全部完成，同样显示为无需完成。大月卡任务 / 大月卡奖励仍属于各游戏的「每日奖励」步骤。
- 手动运行跳过：`window_start.py` 在手动运行前询问页面/模块是否还有未完成步骤。
  - 异环：已完成的附加任务不再派发；`NteRoutineTask` 读取当日进度跳过已完成日常步骤，全部完成时直接结束不登录游戏。
  - 蓝色星原 / 白银之城：今日已完成的任务 key 不再派发（`委托每日`、`历练` 分别对应 `ap_daily`、`sp_daily`）。
  - 二重螺旋：工作步骤全部完成时整轮跳过；部分完成时通过 `engine_main.py --skip` 跳过对应阶段，`DnaDailyTask` 传入跳过列表。
  - 鸣潮：`WwModule.engine_executor` 把当天已完成的引擎步骤写入每日设置 `_skip_steps`，`ww/settings.py` 生成到 `DailyTask.json` 的 `GardenPilot Skip Steps`，`DailyTask._run_step` 对跳过步骤记录「今日已完成，已跳过」；全部完成时模块在启动前提示并跳过。
- 计划页的「重试某游戏」在取得运行锁后，按当前配置展开一次每日任务，再按当日进度过滤。仅将剩余操作交给执行器，报告和任务页仍使用原来的每日入口。全部完成时释放运行锁并提示，无需启动游戏。受阻、未启动、延后的步骤保留当日已确认的完成记录。
- 在每日计划卡片点击「立即运行」或「重新运行」时，程序会重新核对「今日收获」，跳过已盖章的游戏。单独补齐全部步骤后获得的印章也有效。若本次可执行的游戏均已盖章，程序只提示已完成，不启动游戏。到每日刷新时间后重新判断。
- 定时计划和命令行自动运行仍按原任务清单派发。鸣潮与二重螺旋的引擎内部跳过同样作用于自动运行。
- 离线自检：`tests/test_daily_progress.py`、`tests/test_daily_flow_unified.py`；各游戏 `selftest.py` 用 `selftest_kit.isolated_daily_progress()` 把进度文件指向临时目录，`selftest_refactor` 在隔离配置中同样指向临时文件并在每条页面轨迹前清空。

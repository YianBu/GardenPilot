# 每日执行流程进度保留与重跑跳过

每日任务页「执行流程」里已完成的步骤会按逻辑日保留到下一次刷新时间点（设置里的每日刷新时间，默认 05:00），重新打开页面或重启 GardenPilot 后仍显示为已完成。再次点击「运行任务」时，已标记完成的步骤自动跳过，只执行剩余步骤；若当天全部步骤都已完成，会提示「今日执行流程已全部完成，无需重跑」并直接结束，不再启动游戏。

- 存储：`config/daily_progress.json`，按游戏记录 `{ "day": "YYYY-MM-DD", "steps": { "步骤 key": "HH:MM" } }`。逻辑日以 `daily_reset_hour` 为准，刷新时间点之前仍算前一天；到点后旧记录自动失效（新一天第一次写入时整体替换）。
- 页面恢复与展示：`garden_pilot/daily_progress.py` + `garden_pilot/ui_flow.py` 的 `DailyFlowMixin`。页面初始化 / 配置变更时从存储恢复当天已完成状态；步骤被状态回调或逐项结果确认完成时写入，逐项结果失败/待核验时撤销当日的完成标记（避免误跳过）。
- 手动运行跳过：`window_start.py` 在手动运行前询问页面/模块是否还有未完成步骤。
  - 异环：已完成的附加任务不再派发；`NteRoutineTask` 读取当日进度跳过已完成日常步骤，全部完成时直接结束不登录游戏。
  - 蓝色星原 / 白银之城：今日已完成的任务 key 不再派发（`委托每日`、`历练` 分别对应 `ap_daily`、`sp_daily`）。
  - 二重螺旋：工作步骤全部完成时整轮跳过；部分完成时通过 `engine_main.py --skip` 跳过对应阶段，`DnaDailyTask` 传入跳过列表。
  - 鸣潮：`WwModule.engine_executor` 把当天已完成的引擎步骤写入每日设置 `_skip_steps`，`ww/settings.py` 生成到 `DailyTask.json` 的 `GardenPilot Skip Steps`，`DailyTask._run_step` 对跳过步骤记录「今日已完成，已跳过」；全部完成时模块在启动前提示并跳过。
- 计划页的「重试某游戏」在取得运行锁后，按当前配置展开一次每日任务，再按当日进度过滤。仅将剩余操作交给执行器，报告和任务页仍使用原来的每日入口。全部完成时释放运行锁并提示，无需启动游戏。受阻、未启动、延后的步骤保留当日已确认的完成记录。
- 定时计划、计划卡片的「立即运行」和命令行自动运行仍按原任务清单派发。鸣潮与二重螺旋的引擎内部跳过同样作用于自动运行。
- 离线自检：`tests/test_daily_progress.py`；各游戏 `selftest.py` 用 `selftest_kit.isolated_daily_progress()` 把进度文件指向临时目录，`selftest_refactor` 在隔离配置中同样指向临时文件并在每条页面轨迹前清空。

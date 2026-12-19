# 优化进度交接（对话 2 → 对话 3）

> 项目根：`C:\Users\Administrator\Desktop\GardenPilot\GardenPilot`，虚拟环境 `..\.venv`。
> 自检命令（必须设 offscreen）：
> ```powershell
> cd C:\Users\Administrator\Desktop\GardenPilot\GardenPilot
> $env:QT_QPA_PLATFORM = 'offscreen'
> ..\.venv\Scripts\python.exe -m compileall -q garden_pilot garden_app.py run_garden.py
> ..\.venv\Scripts\python.exe selftest.py
> ```
> 当前状态：`compileall` 通过，`selftest.py` 退出码 0、输出「离线自检通过」。以下改动均为离线验证，涉及真实游戏/DNA 云游戏路径的需实机复核。

## 本轮（对话 2）已完成

### 批次 4 · B1–B3
- **B1 剩余**：DNA 主循环短睡眠改为 `self.sleep(0.1, reset_scene=False)`（`hedge.py`、`dungeon_flow.py`、`expulsion.py`、`letter.py` 多处、`mijin.py` reward_claim_pending 与 do_run、`commissions.py` 的 `wait_until_get_wave_info`）；`press_esc_until` 经复核无需再改（`wait_until` 已有检查间隔）。
- **B2**：`daily.py` 的 `_refresh_texts` 加 `TEXT_OCR_BUDGET=0.45` 与按帧（`is`）缓存；`menu_nav.py` 新增 `_nav_ocr`（`NAV_OCR_BUDGET=0.5`、同帧/预算缓存），`is_activity_page`/`scan_main_menu_items`/`find_top_nav_tab` 改用；`mijin.py` 的 `update_screen_text` 同帧且已有结果时跳过重 OCR。
- **B3**：`engine_main.py`：`status_worker` 仅 payload 变化写 JSON；`--preview` 可选，`frame_worker` 读 `app.task_executor._last_frame`、缩到 ≤800 宽、写临时文件后 `os.replace`；分辨率锁 stop_event 保存于 `app._dna_resolution_stop` 并在 finally 置位；移除对 `GPCore.exit_event` 全局状态的写入。`engine_runner.py`：`import cv2/numpy` 提到循环外，有 `on_frame` 时传 `--preview`。

### 批次 5 · C1–C5
- **C1/C2**：`gpcore/__init__.py`：`GPCore.exit_event` 由类属性改为实例 `ExitEvent`；`GPCore.quit` 幂等并停 MCP、置位 exit_event、停 executor/screenshot/device_manager、quit app；`HeadlessApp.quit`/`App.quit` 断开 `communicate.quit` 等订阅；`Screenshot.stop` 断开信号并入队 `None`；`blur.py` 加 `_stop_event` 与 `stop()`；`TaskExecutor.destroy()` 解绑 blur 订阅并停止。`nte/combat_runner.py` 各 headless 入口统一用 `_HeadlessEngineSession`（保存/恢复 stdout/stderr/argv，创建并关闭 GPCore）；`_prepare_path` 加锁。
- **C3**：`ww/bridge.py` 配置 `custom_tasks: False`；`ww/engine/config.py` 同步。
- **C4**：新增 `garden_pilot/ww/garden_logic.py` 共用规则/常量；`ww/runner.py` 与 `ww/engine/src/task/GardenTask.py` 复用，去掉重复判定。
- **C5**：`GardenRunner` 新增 `max_runtime_seconds`/`inactivity_timeout` 看门狗（超时/无进度抛 RuntimeError）；共用 `parse_garden_points`/`is_weekly_garden_completed` 等处理 `6000/6000` 与 `6000/60000` 等格式。

### 批次 7 · F1–F3
- **F1**：`run_reports.py` 新增 `prune_logs`（`LOG_RETENTION_DAYS=7`、`SCREENSHOT_RETENTION_DAYS=7`、`SCREENSHOT_KEEP_MAX=200`，清理 `logs/*.<日期>.log` 与 `logs/screenshots`）；`garden_app.py` 在报告收尾后台任务和启动 2 秒后异步调用，删除>0 记入中央日志。`selftest.py` 新增 `check_logs_and_backup`。
- **F2**：`config_backup.py` 导出/恢复跳过任意 `cache/` 子目录（`_is_excluded`）；`_target` 同名已存在时加 `-2`/`-3` 后缀，修复同秒恢复覆盖源包导致 Bad CRC。

### 批次 6 · E2、E3、E4、E1
- **E2**：删除 `garden_app.py` 的 `GameTasksPage`/`_build_generic_game_page`/`game_pages` 相关分支；删除 `scheduler.py` 的 `TaskScheduler.create`/`run_now`；删除 `tasks/registry.py` 与 `tasks/__init__.py` 的 `SCHEDULE_PLANS`/`SCHEDULE_TASKS`/`expand_schedule_keys`；selftest 同步。
- **E3**：
  - 删除 `nte/tasks/anomaly.py`/`cinema.py`/`daily.py`/`store.py` 的 `_legacy_run_step`、`_DungeonTask` 及配套旧常量/辅助方法；删除 `combat_runner.py` 的 `run_auto_combat`；保留 `_white_rectangles`（selftest 覆盖的纯函数）。
  - 删除仅 selftest 使用的 UI：`NteDailyOptions`、`NteDailyPanel`、`NteConfigPages`、`GiftProfilesWidget`、`nte/ui/dialogs.py`（`NteSettingsDialog`），同步 `nte/ui/__init__.py`、`garden_app.py` 导入与 selftest。
  - `nte/ui/page.py`：`NtePage.character_center` 改懒加载属性（首次访问或切到第 4 页签才构造 `NteCharacterCenterPanel`，初始占位 QWidget）。
  - `nte/ui/character_center.py`：`_scan_team` 的抓图+特征匹配改 `BackgroundCall` 后台并回主线程更新卡片；角色中心数据导入/导出 ZIP 改后台线程。
  - `nte/settings.py`：删掉 28 个未使用字段（含 `volleyball_wc_p1/p2`、`pilgrimage_row_y`、`hunter_index` 等）；只保留 `anomaly_domain_claim_count`/`anomaly_domain_type`，加载旧配置时分别从 `anomaly_domain_rounds`/`anomaly_domain_tab` 迁移。`config/nte.json` 现有两键值一致（0/exp）。
- **E4**：
  - `dna/settings.py` 成为任务配置统一读写入口：新增 `load_task_config`/`save_task_config`/`load_daily_combat_config`/`save_daily_combat_config`/`load_mijin_task_config`/`save_mijin_task_config`；共享默认值（`战斗侦测` 默认 True 与引擎一致，已有配置里的 false 保留）。
  - `dna/ui/options.py` 与 `task_pages.py` 改用上述函数；删除未挂载的 `DnaDailyPage`/`DnaDailyPanel`（`DnaTaskPage` 保留给 `DnaWeeklyPage`），同步 `dna/ui/__init__.py`、`garden_app.py` 导入与 selftest；`dna/engine_config.py` 未改动，旧 `AutoExpulsion.json` 等运行配置保留不写。
  - `mijin.py`：删除被 `CharacterRotationMixin` 覆盖/未调用的方法（`current_character`/`setup_character`/`parse_custom_steps`/`run_character_skill`/`describe_steps`/`release_character_action` 及别名）、`find_reward_5000`、未用的 `REWARD_5000_COORD` 与重复常量；保留 `advance_failed` 覆盖和 `REWARD_GIFT_COORD`（第 503 行在用）。
  - `ui_defs.py`：删除核实无引用的 `SCREEN_BOX`（DARK_*、DISMANTLE_*、装备/分解/戏剧/狩月/范围外等）与 `COORD` 条目；保留 `menu_nav.py` 动态使用的 `ACTIVITY_PAGE_TITLE`/`MAIN_MENU_TILES`/`TOP_NAV_TABS`、char_rotation_mixin 的 `SYR_CHARGE_PERCENT` 等。
- **E1（对话 2 续做）**：
  - 新增 `garden_pilot/ui_settings.py`（`HotkeyEdit`、`SettingsPage`）、`ui_logs.py`（`LOG_SOURCES`、`LogsPage`）、`ui_reports.py`（`ReportsPage`）、`ui_schedule.py`（`ScheduleDialog`、`ModuleLink`、`ModuleChip`、`ScheduleCard`），`garden_app.py` 仅保留导入与页面装配；selftest 新增 `界面模块拆分检查`。
  - 统一 `_plan_target_game(kind, keys)`，修复 `_start_parallel_lane_step` 中未定义 `target_game` 导致并行计划 worker 步骤 `NameError`；新增 `_select_plan_board(keys, switch_ui=...)` 复用到单序列与并行 lane；新增 `_build_run_summary` 供单序列/并行摘要共用。
  - 计划收尾与页面手工验收仍需实机执行（单行/双行/手动任务）；已运行 `compileall` 与 `selftest.py` 通过。

## 待办 / 未完成
（E1 本轮已完成；剩余仅实机验收。）
2. **已确认删除（对话 2 末）**：删除 `dna/engine/letter.py`、`expulsion.py`、`auto_skill.py`；删除 `config_tasks.py` 的 `CommissionSkillConfig` 与 `commissions.py` 的 `create_skill_ticker`/`commission_skill_config`、`GardenPilot.spec` 的 letter 条目；同时清理了因此变为无引用的 `ui_defs.py` 坐标（`LETTER_BOARD`/`LETTER_REFRESH`/`LETTER_START_REFRESH`/`LETTER_CARD_ROW`/`LETTER_AUTO_ROUNDS_STATE`/`COMMISSION_SUBTABS`/`RESULT_QUIT`、`LETTER_BOARD_COLUMN_X`）。删除后 `compileall` + `selftest.py` 通过。
3. **F3 已完成（对话 2 末，用户确认）**：删除项目内 `build/`、`dist/`、`gp_tasks/`、`ok_tasks/`、`custom_chars/`、`logs/dna_runtime/`，上级目录 `.analysis/`、`cache/`、`_gift_match_test.py`、`_inspect_coco.py`、`_opencc.json`、`_opencc120.json`、`_pyjson.tmp`。`.gitignore` 已覆盖 `logs/`、`build/`、`dist/`、`cache/`、`config/`。
4. **需实机验收**：NTE 每日/周常/赠礼/角色中心（懒加载后页签切换、后台扫描/导入导出）；DNA 每日/迷津（`engine_main` 预览/状态写盘、设置读写）；鸣潮每日/角色循环；日志清理与配置备份恢复。

## 注意事项
- 遵守 `CLAUDE.md`/`AGENTS.md`：NTE 素材只走 `nte/assets.py`；不找二重螺旋进程、不做 Windows 子会话/安卓模拟器管理；DNA 云游戏坐标以 1600x900 为基准；新增日志进中央日志页；`--auto` 不弹阻塞对话框；不打包 exe。
- 删除/清理类操作先 rg 确认无引用；F3 与未注册 DNA 任务文件删除需用户确认。
- 不要在同一文件上并行开两个对话改。

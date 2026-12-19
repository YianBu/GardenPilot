# GardenPilot 问题与优化清单（修复分派用）

> 来源：2026-12-19 对整个项目的一次只读审查（`garden_app.py`、`garden_pilot/` 下的共享层、`ww/`、`nte/`、`dna/` 及 `runtime/gpcore` 的集成部分；不含 `nte/combat_vendor` 内部逻辑）。
> 本次审查**没有修改任何文件**。每条都写了定位、根因、修复方向和验收方式，方便用独立对话逐批修复。
> 标注：**已核实** = 审查时直接读代码/复现确认；**待复核** = 由子审查给出、未逐行确认，动手前先复核行号与引用。

## 怎么用这份文档

- 按「批次」开新对话，每批只做该批的条目。批次按文件改动范围划分，尽量互不重叠。
- 同一文件被多个批次改动时，按批次号顺序做；尤其 `garden_app.py` 被批次 1、2、3、6 都碰，**不要并行改**。
- 单条也可以单独开对话，只要先读对应条目再动手。
- 所有改动完成后至少跑一次「文末通用自检」。

### 批次一览

| 批次 | 主题 | 条目 | 涉及主要文件 |
| --- | --- | --- | --- |
| 1 | 功能缺陷（小改动，先做） | A1–A4、A6、A7 | `nte/tasks/gift.py`、`nte/combat_vendor/.../CharRegistry.py`、`ww/bridge.py`、`garden_app.py`、`run_reports.py` |
| 2 | GUI 线程阻塞与报告收尾 | A5、D4、D3-COM | `garden_app.py`、`run_reports.py`、`session.py` |
| 3 | 通用性能（预览、模板、窗口） | D1、D2、D3 | `tasks/base.py`、`ui_common.py`、`run_reports.py`、`features.py`、`window.py`、`garden_app.py`、`nte/ui/daily.py` |
| 4 | 二重螺旋云游戏引擎性能与资源 | B1、B2、B3 | `runtime/gpcore/task/TaskExecutor.py`、`dna/engine_config.py`、`dna/engine_main.py`、`dna/engine_runner.py`、`dna/runtime.py`、`dna/engine/daily.py`、`dna/engine/mijin.py` |
| 5 | 鸣潮引擎生命周期与全局状态 | C1–C5 | `ww/bridge.py`、`runtime/gpcore/__init__.py`、`ww/engine/config.py`、`ww/runner.py`、`nte/combat_runner.py` |
| 6 | 可维护性与死代码（最后做） | E1–E4 | `garden_app.py`、`nte/`、`dna/` |
| 7 | 存储与工程目录卫生 | F1–F3 | `run_reports.py`、`config_backup.py`、工作区目录 |

### 全局约束（修复时必须遵守，来自 `CLAUDE.md` / `AGENTS.md`）

- 异环的游戏美术、模型、声音和预设只能通过 `garden_pilot/nte/assets.py` 查找；NTE 不可回退到鸣潮引擎的素材树。
- 二重螺旋的引擎在 `garden_pilot/dna/` 内自带；不要从外部找二重螺旋游戏进程；不要实现 Windows 子会话或安卓模拟器管理；云游戏模板与坐标以 **1600x900** 内容区为基准。
- 用户可见文案用简体中文；状态配色、界面文案风格按 `AGENTS.md`。
- 新增日志写入点必须同时进入中央日志页（走 `GardenWindow.append_log` 或对应页面已有入口）。
- 全局快捷键统一在 `garden_pilot/hotkeys.py` 注册和持久化；启动/停止入口仍走各页面原有方法；`--auto` 模式不得弹出阻塞对话框。
- 从上游移植代码时保留品牌清洗规则（详见 `AGENTS.md`）；不要主动打包 exe / 运行 PyInstaller。
- 任务元数据改 `garden_pilot/modules/*.py` 的 `task_specs()`；新增任务/注册项同步 `selftest.py`。
- 项目根目录 `C:\Users\Administrator\Desktop\GardenPilot\GardenPilot`；虚拟环境在上级 `..\.venv`。

### 通用自检命令

```powershell
cd C:\Users\Administrator\Desktop\GardenPilot\GardenPilot
$env:QT_QPA_PLATFORM = 'offscreen'
..\.venv\Scripts\python.exe -m compileall -q garden_pilot garden_app.py run_garden.py
..\.venv\Scripts\python.exe selftest.py
```

> 注意：审查时 `selftest.py` 在当前机器上会在 `check_nte_character_center`（`selftest.py:1729`）失败，原因见 **A2**。A2 修好后的完整运行结果尚未验证，修完 A2 后先跑一遍 selftest 基线，再按批次推进。

---

## 批次 1：功能缺陷（小改动）

### A1 · 异环赠礼「无限赠礼」保护实际不生效（优先级：高｜已核实）

- **相关文件**：`garden_pilot/nte/tasks/gift.py:269`、`garden_pilot/nte/base.py:202-226`、`garden_pilot/nte/ui/gift.py:740-750`、`assets/templates/nte/`
- **现象**：赠礼任务里「遇到无限赠礼格子就跳过」的保护永远不触发；赠礼页的「被占用格子」提示也永远为空。
- **证据 / 根因**：
  - `assets/templates/nte` 共 75 个模板，没有 `unlimit_gift`；仓库里唯一的同名文件在 `garden_pilot/nte/combat_assets/templates/unlimit_gift_2560x1440_1359_678.png`。
  - `NteTask.find()`（`nte/base.py:210-211`）在 `name not in self.templates` 时静默返回 `None`，于是 `_has_unlimit_badge()`（`nte/tasks/gift.py:269`）永远是 `False`。
  - `nte/ui/gift.py:743-749` 同样检查 `"unlimit_gift" not in self._gift_templates` 后直接 `return []`。
- **修复建议**：
  1. 把 `unlimit_gift` 模板放进 `assets/templates/nte/`（模板文件名里的 `宽x高_基准x_y` 会被 `TemplateSet` 重新按目标分辨率缩放，`2560x1440` 命名的文件可作为来源，但请在真实游戏画面里验证一次匹配阈值 0.8 / 坐标是否适用；如需要，按 1920x1080 截图重新裁一张更稳）。
  2. 让「任务必需模板缺失」不再静默：在 `NteTask` 初始化（或构造 matcher）时校验必需模板集合，缺失时用 `log_warning` 打出模板名（保留 `find()` 对可选模板返回 `None` 的语义，避免破坏现有任务）。
  3. 补一个离线自检（`selftest.py` 的 NTE 检查里）断言 `assets/templates/nte` 包含 `unlimit_gift`。
- **验收**：`TemplateSet(TEMPLATE_DIR / "nte")` 的 `names()` 含 `unlimit_gift`；`selftest.py` 通过；异环赠礼页的 `_blocked_slots` 在构造出的带徽章帧上能返回非空列表（可加离线单测）。

### A2 · 外置角色脚本的 `src.*` 别名在含 8.3 短名的路径下失效（导致本机 selftest 失败）（优先级：高｜已核实）

- **相关文件**：`garden_pilot/nte/combat_vendor/nte_combat/char/core/CharRegistry.py`（`_ExternalSourceAliasFinder._called_from_external_character` 约 54-75 行、`_register_external_module` 约 260-265 行）、`selftest.py:1729`
- **现象**：`python selftest.py` 在 `check_nte_character_center` 失败：`AssertionError: [... ModuleNotFoundError: No module named 'src' ...]`（外置测试角色 `alias_test/alias_char.py` 里的 `from src.char.Adler import Adler`）。
- **证据 / 根因**：
  - `_register_external_module` 用 `str(path.parent.resolve())` 作为包搜索路径（`CharRegistry.py:264`）。本机 `%TEMP%` 是 `C:\Users\ADMINI~1\AppData\Local\Temp\...`，`Path.resolve()` 会展开成 `C:\Users\Administrator\...`，于是加载模块的 `__file__` 是**长路径**。
  - `_called_from_external_character()` 计算 `root = os.path.normcase(os.path.abspath(str(EXTERNAL_CHARS_DIR)))`（`CharRegistry.py:60`），而 `EXTERNAL_CHARS_DIR` 仍是 `tempfile` 给的**短路径**；`frame.f_code.co_filename` 转成 `abspath` 后仍是长路径，`startswith(root_prefix)` 永远为假 → finder 放行 → `ModuleNotFoundError`。
  - 审查时已复现：`Path(tempfile.mkdtemp()).resolve() != str(tempfile.mkdtemp())`（因 `TEMP` 为短路径）。
- **修复建议**：两边统一做真实路径归一化：`_called_from_external_character()` 里对 `root` 和 `filename` 都先 `Path(...).resolve()`（或 `os.path.realpath`）再做 `normcase` 前缀比较；同文件里其它拿 `EXTERNAL_CHARS_DIR` 和 `frame.filename` 比较的地方（`describe_external_error` 约 155-166 行）同样处理。
- **验收**：`selftest.py` 的 `check_nte_character_center` 通过；在 `%TEMP%` 为短路径（本机即是）时同样通过；`python -m compileall` 通过。

### A3 · 鸣潮「角色循环模式」进度监控永远连接失败（优先级：中｜已核实）

- **相关文件**：`garden_pilot/ww/bridge.py:354-386`、`garden_pilot/runtime/gpcore/__init__.py:1048-1099`、`garden_pilot/ww/engine/src/task/AutoCombatTask.py:1`（`class AutoCombatTask(BaseCombatTask, TriggerTask)`）
- **现象**：以角色循环模式运行鸣潮时日志固定出现「每日任务：无法连接进度监控 - …」，随后没有任何进度输出/状态更新；`mode == "character"` 分支形同降级。
- **根因**：`bridge.py:357` 对 `AutoCombatTask` 调 `app.get_onetime_task(task_class)`，而 `gpcore/__init__.py:1068-1069` 对 `TriggerTask` 子类直接 `raise ValueError('run_task only supports one-time BaseTask classes, got TriggerTask')`；异常被 `bridge.py:358-360` 吞掉后 `task = None`，后面走 `app.run_task(task or AutoCombatTask)`（触发任务路径），进度监控线程没有启动。
- **修复建议**：`mode == "character"` 时改用 `app.get_trigger_task(task_class)` 取实例并启动 `_watch_task_progress`；`DailyTask` 仍走 `get_onetime_task`。修复时顺带确认 `app.run_task(trigger_instance)` 的返回/异常行为与 `stop_later` 的搭配（任务提前结束时应能尽快 `app.quit()`，避免空等到 `loop_seconds`）。
- **验收**：角色循环模式日志出现「已连接进度监控」并定期显示 `task.info` 进度；`selftest.py` 仍通过（若 selftest 覆盖 `bridge` 相关路径）。

### A4 · `is_busy()` 与 `_any_run_active()` 不一致，计划步骤间隙 F9/F10 误判（优先级：中｜已核实）

- **相关文件**：`garden_app.py:4179-4188`（`is_busy`）、`garden_app.py:4615-4623`（`_any_run_active`）、`garden_app.py:4209-4247`（`_hotkey_toggle`）、`garden_app.py:4390-4394`（`start` 只拦 `_parallel_run`）、`garden_app.py:3343-3346`（`_begin_report`）
- **现象**：自动/后台计划在两个步骤之间（`QTimer.singleShot` 延迟、等待引擎启动、3000ms 关游戏重试等间隙）按 F9，会被当作空闲去启动手动任务；`start()` 不拦自动序列，`_begin_report()` 还会把计划正在写的 `RunReportRecorder` 以 `"stopped"` 结束。按 F10 则提示「当前没有正在运行的脚本」，停不掉计划。
- **根因**：`is_busy()` 只检查 `worker / ww_engine_worker / nte_launch_worker / _parallel_run`，漏了 `_auto_sequence_active` / `_background_run_active`。
- **修复建议**：`is_busy()` 直接返回 `self._any_run_active()`；`start()` 增加内部/外部区分（例如 `start(..., internal=True)` 供计划引擎调用），外部启动（按钮、快捷键、托盘）在 `_any_run_active()` 为真时拒绝并提示；`_hotkey_stop()` 在只剩自动/后台序列时也应能停止它（调用对应的停止入口，而不是只停 worker）。
- **验收**：自动计划步骤间隙按 F9 不再产生第二个运行，也不出现 recorder 被提前 `finish("stopped")`；F10 能停止计划；手动模式下行为不变。

### A5 · 关游戏、报告收尾、计划 marker 等在 GUI 线程同步阻塞（优先级：高｜已核实）

- **相关文件**：`garden_pilot/session.py:47-54、66-70`；`garden_pilot/nte/launcher.py`（`close_nte_session` 内的 sleep 轮询，约 418-444，待复核精确行号）；`garden_app.py:4900-4918`（`on_finished` 直接调 `close_nte_session`/`close_game_session`）、`5110-5135`（`_release_auto_game_for_next` 调 `module.close_session`）、`5148-5175`（`_close_finished_auto_game`）、`6172-6235`（并行车道对应两处）、`6260-6268`、`3343-3346`（`_begin_report` 里同步 `recorder.finish("stopped")`）、`3351-3402`（`_finish_report_recorder`）、`garden_pilot/run_reports.py:516-540`（`finish()`：`join(4s)` + `_capture_final` + 写报告 + `_append_history` + `prune_reports`）
- **现象**：任务完成（`完成后退出游戏`/计划切换游戏/计划结束）时主窗口卡死最多约 10 秒；连续运行或计划多步时，每步收尾都会卡一次。运行报告收尾时 GUI 线程还会做 `join(4s)`、抓图、写 HTML、重读/重写 history、`prune_reports`，随后 `build_daily_report`，再 `reports_page.refresh()`（`refresh` 里又 `prune_reports`）。
- **根因**：以上全部是同步调用，直接落在 Qt 主线程槽函数里；`ReportsPage` 还在 `_build_ui` 里 eager 构造并 `refresh()`。
- **修复建议**：
  1. 抽一个异步包装（沿用 `Worker`/`NteLaunchWorker` 的 QThread + `finished` 信号模式）：`_close_game_session_async(game_key, log_cb, on_done)`，替换 `on_finished`、自动序列与并行车道里的 6 处同步调用；`on_done` 里再继续原有后续流程（`_auto_plan_step_finished`、`_release_lane_game_for_next` 等）。
  2. `RunReportRecorder.finish()` 里不靠 GUI 线程：`_begin_report` 的「旧 recorder 收尾」与 `_finish_report_recorder` 的 `finish + build_daily_report + reports_page.refresh` 都移入线程；`reports_page.refresh()` 改为防抖/异步，`prune_reports` 在一次收尾里只调一次。
  3. `ReportsPage` 改为首次切到该页时再构造（或延后 `refresh()`）。
- **验收**：用假 capture/任务或最短的任务触发「完成后关闭游戏」，在关闭期间拖动窗口/点托盘菜单不卡顿；报告仍正常生成、history 追加一次。

### A6 · 「今日」徽标与每日刷新时间口径不一致（优先级：低–中｜已核实）

- **相关文件**：`garden_pilot/run_reports.py:165-186`（`latest_task_result` / `latest_plan_result`）、`run_reports.py:63-79`（`logical_day`、`_entry_logical_day`）、`run_reports.py:282-306`（`build_daily_report`）
- **现象**：`daily_reset_hour`（默认 5）设为非 0 时，午夜 0 点到重置时间之间任务卡片「今日完成」和计划卡片结果不显示/与计划完成标记、每日完成报告不一致。
- **根因**：`latest_task_result(task_key, day=None)` 默认用 `datetime.now().date().isoformat()`，并用 `started_at.startswith(day)` 匹配日历日；而 `build_daily_report` 用 `logical_day(reset_hour)` 和 `_entry_logical_day`。`latest_plan_result` 只是多次调用 `latest_task_result`。
- **修复建议**：给 `latest_task_result` / `latest_plan_result` 增加 `reset_hour: int = 5` 参数并改用 `logical_day(reset_hour)` + `_entry_logical_day` 比较；调用方（`garden_app.py` 的 `_refresh_task_statuses`、`_rebuild_schedule_cards` 等，具体行号修复时 grep `latest_task_result(` / `latest_plan_result(`）传入 `self.app_settings.daily_reset_hour`。
- **验收**：临时把 `daily_reset_hour` 设为 5，构造 `started_at` 为凌晨 3 点的成功记录，`latest_task_result(..., reset_hour=5)` 能返回它，`reset_hour=0` 时不返回。

### A7 · 日志来源筛选不完整 + 快捷键日志绕过中央日志页（优先级：低–中｜已核实部分）

- **相关文件**：`garden_app.py:1988-1997`（LogsPage 来源下拉）、`garden_app.py:4330-4346`（`append_log` 的来源映射）、`garden_app.py:4256、4265`（`_gift_ready` / `_hotkey_start_board` 直接 `append_log`）
- **现象**：
  - LogsPage 的「来源」下拉只有 全部/计划任务/鸣潮每日/鸣潮/异环/任务/其他，但 `append_log` 给 DNA 打的来源是「二重螺旋」，选「二重螺旋」无法筛选；「其他」永远不会匹配任何写入（`append_log` 的兜底是「任务」）。
  - 快捷键提示（`panel.append_log("快捷键：…")`、`target.append_log("快捷键：…")`）直接写到页面面板，不经过 `GardenWindow.append_log`，因此不会进入中央日志页（违反 AGENTS.md 约定）。
  - （待复核）`on_failed` 的失败信息走 `_append_schedule_log` 而不是 `self.append_log(..., board)`，中央日志来源会显示成「计划任务」而非对应游戏。
- **修复建议**：把来源表提成常量（如 `LOG_SOURCES = (("鸣潮","鸣潮"),("异环","异环"),("二重螺旋","二重螺旋"),("鸣潮每日","鸣潮每日"),("计划任务","计划任务"),("任务","任务"))`）供下拉和 `append_log` 共用；`_gift_ready`、`_hotkey_start_board` 改调 `self.append_log(message, target)`（注意调用时 target 可能就是 panel）；复核 `on_failed` 的日志去向。
- **验收**：DNA 任务运行时在日志页选「二重螺旋」能看到该来源日志；按 F9/F10 的提示在日志页「全部」中可见。

---

## 批次 2：GUI 阻塞收尾与历史缓存（依赖批次 1 对 `garden_app.py` 的改动，顺序做）

### D3-COM · Windows 计划任务 COM 调用在 GUI 线程同步执行（优先级：中｜已核实）

- **相关文件**：`garden_app.py:3629-3683`（`_sync_schedule_bootstrap`）、`garden_pilot/scheduler.py:289-373`（`sync_wake_task`、`cleanup_legacy_plan_tasks` 等 `win32com` 调用）；调用点：`garden_app.py:3803、3810、4120`，以及 6895/6919/6947/6990/7051/7096/7118/7133 等每次计划新增/修改/删除/启停后。
- **现象**：每次计划增删改、启动时、保存设置时，GUI 线程同步走 `win32com.client.Dispatch`、`RegisterTaskDefinition`、`GetTasks`，在 Windows 计划任务服务慢或权限弹窗时会卡住界面。
- **修复建议**：把 `_sync_schedule_bootstrap` 及 `scheduler.delete/set_enabled`（7112、7128 附近）放进已有的后台 worker 模式（QThread + 完成信号回主线程刷新状态）；加防抖合并短时间内的多次请求；失败信息仍要进日志页。
- **验收**：快速连续编辑计划不再逐个同步卡 UI；计划唤醒任务仍能正确创建/更新（可在无管理员权限时确认提示路径不变）。

### D4 · `history.json` 在 UI 热路径反复全量解析（优先级：中｜已核实）

- **相关文件**：`garden_pilot/run_reports.py:103-111`、`165-186`；调用方 `garden_app.py` 的 `_refresh_task_statuses`、`_rebuild_schedule_cards`、`refresh_schedules`（agent 定位约 6792、3444-3461、6715-6753，修复时 grep `latest_task_result(` / `latest_plan_result(` / `load_history(`）；`garden_pilot/ui_common.py:213`（`TaskCard.refresh_result`）
- **现象**：一次计划刷新里会对每个 plan × 每个 key 调 `latest_task_result`，每次 `load_history()` 都整文件 `json.loads`；任务卡片刷新同理。历史文件会随运行次数增长。
- **修复建议**：`load_history()` 加基于 `(mtime_ns, size)` 的缓存（带锁，写入后失效）；或给批量调用加 `history=` 参数，一次加载贯穿整次刷新。配合 A6 一起改 `latest_task_result` 签名。
- **验收**：一次刷新内 `load_history` 的磁盘读取只发生一次（可临时打点确认）；任务完成后的新结果仍立即反映（保存历史时主动失效缓存）。

---

## 批次 3：通用性能（预览、模板、窗口）

### D1 · 预览管线每 0.3 秒三次全帧拷贝 + 全尺寸平滑缩放（优先级：高｜已核实）

- **相关文件**：`garden_pilot/tasks/base.py:155-165`（`emit_preview`，`self.on_frame(self.frame.copy())`）、`garden_pilot/nte/tasks/*.py` 与 `garden_app.py` 的预览回调路径、`garden_app.py:4841-4845`（`_on_worker_preview`）、`garden_pilot/run_reports.py:563-574`（`RunReportRecorder.frame`：`np.array(frame, copy=True)`）、`garden_pilot/ui_common.py:76-81`（`frame_to_pixmap`：`ascontiguousarray(frame[:, :, ::-1])` + `QImage(...).copy()` + `QPixmap.fromImage`）、`ui_common.py:477-483`（`show_frame` 里 `pixmap.scaled(target, ..., SmoothTransformation)`）、`garden_pilot/nte/ui/daily.py:520-525`（另一处同样的 `show_frame` 实现，待复核行号）
- **现象**：默认 `preview_interval=0.3`，每个预览节拍在 worker 做 1 次 6MB 拷贝，在 GUI 线程再做 `np.array(copy=True)`、BGR→RGB 连续拷贝、`QImage.copy`，最后把 1920x1080 的 pixmap 平滑缩到约 260px 的预览标签。任务运行期间 CPU 占用和卡顿的主要来源之一。
- **修复建议**：
  1. 在 `PilotTask.emit_preview` 里先 `cv2.resize(frame, (preview_w, preview_h), interpolation=cv2.INTER_AREA)`（按预览标签最大宽度如 960 或面板尺寸，保持 16:9）再回调，传递小图；`RunReportRecorder.frame` 对小图不再 `copy=True`（直接持有引用，因为 emit 时已是新数组）；`show_frame` 若图已不大于目标则跳过 `scaled`。
  2. `frame_to_pixmap` 用 `QImage(rgb.data, w, h, 3*w, QImage.Format_BGR888)`（配合 `np.ascontiguousarray(frame)`，PySide6 支持 BGR888）去掉通道反转和多余 `QImage.copy()`；注意 QImage 不拥有 buffer 时要在函数内保持引用到 `QPixmap.fromImage` 完成。
  3. 确认 `self.frame` 本身（全尺寸）不被预览逻辑修改。
- **验收**：运行任务时预览仍流畅更新；`selftest.py` 通过（如有对 `frame_to_pixmap` 的检查需同步）；用一段 30 秒预览的简单 profile 或手动对比 CPU 占用有可见下降。

### D2 · 模板加载重复解码与每次运行重建（优先级：中｜已核实）

- **相关文件**：`garden_pilot/features.py:73-93`（`_scan` 对每个 PNG `cv2.imdecode` 只为读尺寸）、`features.py:98-113`（`get()` 首次再次解码并缓存）、`garden_app.py:594-609`（`load_templates`）、`garden_app.py:686`（`Worker.run` 里调用）、`garden_pilot/nte/launcher.py`（`_matcher` 另建一份 `TemplateSet`，待复核行号）
- **现象**：每次 `Worker.run` 新建 `TemplateSet`，`_scan` 会把文件夹里所有 PNG 解码一遍丢弃，随后实际匹配时再解码一遍；NTE 启动器线程还有自己的第二份模板集。
- **修复建议**：`_scan` 里保留解码出的图像（或在 `Template` 缓存里直接写入），避免 `get()` 二次解码；`load_templates(game)` 按 `(game.key, folder, screen)` 做进程级缓存（模板为静态资源，返回同一只读 `TemplateSet` 即可）；`launcher._matcher()` 复用同一缓存或 `node/nte` 模板集。
- **验收**：两次运行的日志/计时显示模板初始化只发生一次（或耗时显著下降）；`selftest.py` 的模板与匹配检查通过。

### D3 · `find_game_window` 每次枚举全部窗口并逐窗口查进程路径（优先级：中｜已核实）

- **相关文件**：`garden_pilot/window.py:99-113`（`_iter_windows`）、`116-141`（`find_game_window`）、`144-164`（`find_window_by_exe`）、`167-174`（`detect_running_games`）
- **现象**：每次调用都 `EnumWindows`，对每个可见顶层窗口 `OpenProcess(PROCESS_QUERY_INFORMATION | PROCESS_VM_READ)` + `GetModuleFileNameEx` 取 exe 名，再按分数筛选。界面刷新、等待循环、诊断、`run_reports._grab_capture` 都会反复调用；`detect_running_games` 更是对 3 个游戏各调一次。
- **修复建议**：加短 TTL 缓存（如 0.5–1s）或按 `(hwnd, pid)` 缓存 exe 名；先按 class_name/title 粗过滤候选，只对候选窗口查 exe；`detect_running_games` 一次枚举、一次取 exe 名后匹配全部 `GameProfile`。
- **验收**：`selftest.py` 通过；在游戏窗口存在时多次调用 `find_game_window` 不反复 `OpenProcess`（可打点验证）；窗口关闭/换窗口后缓存能正确失效（TTL 内可接受短暂旧值，必要时按 `IsWindow` 校验命中项）。

---

## 批次 4：二重螺旋云游戏引擎性能与资源

### B1 · 云游戏等待循环无间隔重抓帧 + 短 sleep 清空帧缓存导致循环重算（优先级：高｜已核实）

- **相关文件**：`garden_pilot/runtime/gpcore/task/TaskExecutor.py:655-692`（`wait_condition`）、`332-367`（`next_frame`）、`421-427`（`sleep` 调 `reset_scene`）、`694-699`（`reset_scene` 把 `_frame = None`）、`garden_pilot/dna/engine_config.py:86-88`（`wait_until_before_delay/check_delay/settle_time` 全 0）、`garden_pilot/dna/engine/commissions.py:632-637`、`base_task.py:885`（`press_esc_until`）、`base_task.py` 的 `in_team()`（约 177-187，待复核）、`commissions.py` 主循环 if/elif 界面判定链（约 855-904，待复核）、`dna/engine/dungeon_signals.py:18`（每帧 OCR）
- **现象**：DNA 任务在战斗/等待界面时 CPU 很高，捕获/OCR 频率接近帧率；「等待某界面出现」的条件（可能带 OCR 或模板匹配）会被以 30–60Hz 反复求值。
- **根因**：
  1. `wait_condition` 每轮无条件 `self.next_frame()`（每次向 WGC 要新帧），循环里没有 `sleep` 也没有最小检查间隔；DNA 配置把 `wait_until_*_delay` 设 0 且 `wait_condition` 本身也不读取检查间隔。
  2. `TaskExecutor.sleep()` 先 `reset_scene()` 把 `_frame` 置 `None`，所以主循环里每次 `sleep(0.1)` 之后的第一处 `find_*`/`frame` 属性又会触发 `next_frame()`；随后 `in_team()`（2 次模板匹配）和整条界面判定链全部重算。
- **修复建议**（注意第 2 点与 `sleep` 的交互，别让「复用帧」被 `reset_scene` 抵消）：
  1. `wait_condition` 增加最小检查间隔（可配置，默认约 0.15–0.25s），两次求值之间用不会清帧的等待（如基于 `exit_event` 的 `wait`/`Condition.wait`），只在间隔到点时 `next_frame()`。
  2. 区分「需要新帧的显式刷新」与「短睡眠后仍可复用当前帧」：给 `sleep` 或调用点提供不清缓存的等待（例如 `sleep(seconds, reset_scene=False)` 或在 `reset_scene` 里保留最近帧时间戳并在新鲜度窗口内复用），主循环的 `sleep(0.1)` 等短等待改为复用当前帧。
  3. 按帧缓存 `in_team()` 与界面判定链结果（或降低判定链求值频率到 2–4Hz），`DNAScene`（`dna/engine/scene.py`）已有场景机制可考虑接入。
- **验收**：DNA 任何任务运行 1 分钟，捕获次数/OCR 次数/模板匹配次数从「随帧率线性增长」降到按配置频率（可在调试日志里临时打点统计）；任务流程行为不变（跑通一次 DNA 每日/迷津，确认无卡步、无重复点击）。

### B2 · DNA 每日/迷津全帧 OCR 轮询（优先级：中｜部分已核实）

- **相关文件**：`garden_pilot/dna/engine/daily.py:64-66`（`_refresh_texts`：`next_frame(); return self.ocr()` 无 `box`，OCR 整帧 1600x900；被 `daily.py` 主循环约 179-183、425 以及 `_select_mode_row`、`_wait_world_after_login`、`DnaDailyClaimTask.run` 反复调用）、`dna/engine/mijin.py` 的 `update_screen_text`（约 567-574，`OCR_INTERVAL=0.5`，待复核行号）、`mijin.py:594-613` 的 `handle_entry_navigation`（每 0.1s 调导航 OCR，待复核）、`dna/engine/menu_nav.py:30-42、56-61`
- **现象**：每日和迷津任务在空闲/等待界面也持续整帧 OCR；耗时与 CPU 明显。
- **修复建议**：给 `daily._refresh_texts` 和 `mijin.update_screen_text` 加按帧缓存（同一帧只 OCR 一次）和 `next_ocr` 时间预算（≥0.3–0.5s）；只 OCR 需要的 ROI（标题/页签/提示区域）而不是整帧；`handle_entry_navigation` 的导航 OCR 按预算节流，不要每 0.1s 全跑。
- **验收**：任务流程不变；OCR 调用次数（临时计数打点）显著下降；日志无新增超时/漏识别失败。

### B3 · DNA 预览与状态双通道高频 IO + 分辨率锁线程不停止（优先级：中｜已核实）

- **相关文件**：`garden_pilot/dna/engine_main.py:149-173`（`status_worker` 每 0.5s 无条件 `_write_json`；`app._dna_resolution_lock = browser_resolution_lock(RESOLUTION)(capture)` 返回的 stop 事件从未保存/触发）、`175-198`（`frame_worker` 每 0.4s 独立 `capture.get_frame()` + `cv2.imencode` JPEG q70 写临时文件再 `os.replace`）、`garden_pilot/dna/runtime.py:95-150`（`browser_resolution_lock` 线程每 2s 调 `win32gui.SetWindowPos`，循环 `while not stop_event.wait(interval)`）、`garden_pilot/dna/engine_runner.py:272-313`（父进程每 0.25s 读状态 JSON、mtime 变化就 `np.fromfile`+`cv2.imdecode` 整帧，且 `import cv2/numpy` 写在循环内）
- **现象**：
  1. 预览线程每 0.4s 与任务线程争同一个 WGC 捕获（`get_frame` 内部串行），静态画面时任务可能被迫吃 1 秒的 `next_frame` 重试；同时每 0.4s 编码一张 1600x900 JPEG 落盘。
  2. 状态 JSON 变化与否都每 0.5s 重写一次。
  3. 任务结束（子进程退出流程）后 `DnaBrowserResolutionLock` 线程不会被通知停止，`runtime.py:138-147` 的线程可能继续存在直到进程退出；如果宿主侧有复用/清理逻辑，会向已关闭的浏览器句柄 `SetWindowPos`。
  4. 父进程在循环里重复 `import` 和整帧解码。
- **修复建议**：
  1. 预览改为「订阅式」：任务线程已有最近帧，`frame_worker` 只在父进程要求时（例如一个 `preview_requested` 标记文件/共享状态，或父进程拉取时）才取帧并编码；或直接由父进程通知引擎开始/停止预览，降低频率（0.5–1s）并缩小输出尺寸（例如 800x450）。核心是不要让预览线程调用 `capture.get_frame()` 与任务竞争；`status_worker` 比较上次 payload，变化才写。
  2. 保存 `stop_event` 到 `app`（如 `app._dna_resolution_stop`），在 `engine_main` 的收尾 `finally` 里先 `set()` 再 `app.quit()`/关闭 capture。
  3. `engine_runner.py` 把 `import cv2, numpy as np` 提到循环外；解码放线程或保持现状但避免多余读盘（先 `stat` 再读已做，可接受）。
- **验收**：DNA 任务结束无悬挂的 `DnaBrowserResolutionLock` 线程（进程退出前可检查线程/日志）；静态画面下任务不被预览抢占（可对比 `next_frame` 失败/重试日志）；状态文件修改时间只在内容变化时更新。

---

## 批次 5：鸣潮引擎生命周期与全局状态

### C1 · 每次运行新建 GPCore 且不关闭 DeviceManager、不断开全局订阅（优先级：高｜已核实）

- **相关文件**：`garden_pilot/ww/bridge.py:329`（每次 `gpcore.GPCore(engine_config)`）、`garden_pilot/runtime/gpcore/__init__.py:1204-1212`（`GPCore.quit`）、`612-622`（`HeadlessApp.quit`）、`363-377`（`App.quit` 才调用 `_close_device_manager`）、`garden_pilot/runtime/gpcore/task/TaskExecutor.py:156-166`（`blur_overlay_processor` 订阅 `communicate.window` 等）、`garden_pilot/runtime/gpcore/core/screenshot.py:34-36`（`communicate` 订阅）
- **现象**：每次点击运行鸣潮每日都新建一整套 `GPCore`：重新初始化 OCR（`ONNXPaddleOcr`）、`TaskExecutor` 启动 OCR 初始化线程、`TaskManager` 实例化全部 onetime/trigger 任务、重新编译声骸 ONNX 模型，启动明显变慢；而每次运行结束 `GPCore.quit()` → `HeadlessApp.quit()` 既不调用 `_close_device_manager()`（关 WGC 会话/设备池），也不断开 `communicate` 的全局信号订阅，旧的 `Screenshot`/`BlurOverlayProcessor` 等对象如果还有队列连接会继续被 emit。多次运行后 WGC 会话、设备帧池和订阅逐渐累积。
- **修复建议**（先做最小闭环，再做复用）：
  1. 在 `HeadlessApp.quit()` 或 `GPCore.quit()` 里补上 `_close_device_manager()`（注意在 `app.quit()`/退出计时器触发后设备可能已不可用，先标识再关，参考 `App.quit`）；在 `TaskExecutor.destroy()` 或 quit 流程里断开 `TaskExecutor`/`Screenshot`/`BlurOverlayProcessor` 对 `communicate` 的订阅。
  2. 进程内复用运行时：像 `dna/engine_main.py` 的思路做一个常驻 `GPCore`，任务之间只换 `task`/配置（注意 `sys.argv`、locale、`config` 的处理），或把整个运行放到子进程里（见 C2）。
- **验收**：连续跑 2–3 次鸣潮每日后检查进程线程数与句柄数不持续增长（`psutil.Process().num_threads()/num_handles()`）；第二次运行的启动日志不再出现完整 OCR/模型初始化（如已实现复用）。

### C2 · 进程全局状态被两套引擎互相改写（优先级：高｜已核实部分）

- **相关文件**：`garden_pilot/ww/bridge.py:265-268、299-300、327、419-421`（改 `sys.path`、`sys.argv`、`sys.stdout/stderr`、导入 `src.*`、`_clear_nte_src_aliases`）、`garden_pilot/nte/combat_runner.py:99-115`（`_prepare_path` 弹掉 `sys.modules['src*']`、改 `sys.path`）、`combat_runner.py:321-509 / 697-835 / 838-970 / 973-1054`（四份几乎相同的 `_run_headless*` 函数，各自换 `sys.stdout/stderr`、`sys.argv`、起 tail 线程和 `stop_later`）、`garden_pilot/runtime/gpcore/__init__.py:685`（`GPCore.exit_event` 类属性，`:325` 等 clear/set）、`:1313` 附近的 `og` 全局对象、`nte/character_center.py:28-35`（GUI 线程首次打开角色中心也会触发 `_prepare_path`）
- **现象 / 风险**：鸣潮引擎和异环引擎（含异环角色中心）在同一个进程里共享 `gpcore.og`、`GPCore.exit_event`、`Config.config_folder` 类属性、`sys.modules['src']`、`sys.path`、`sys.stdout/stderr`。两套引擎要么互相清理对方的 `src` 别名，要么互相覆盖配置目录和退出事件；`sys.stdout` 的全局替换会吃掉其它线程的输出。异环角色中心在应用启动时构造就会调用 `_prepare_path()`，在没跑任何任务前改 `sys.modules`。并行计划下客户端行与云游戏行是不同进程（DNA 子进程），但主进程内多次切换引擎时状态残留依然会串。
- **修复建议**：
  - **推荐（战略性）**：把鸣潮每日与异环战斗引擎也像 DNA 一样放到独立子进程运行（子进程内只装载一套引擎），主进程只走 IPC 拿日志/帧/状态；这样两个引擎的 `src`、`og`、stdout 永远隔离，也顺带解决 C1 的每次重建问题（子进程内可常驻）。
  - **最小修复（过渡）**：四份 `_run_headless*` 合并成一个带参数的上下文管理器；`_prepare_path` 用模块级锁并只在需要时做一次；`sys.stdout/stderr` 重定向改用线程局部或只重定向日志 handler（不要全局替换）；实例级 `exit_event` 不再放类属性；给角色中心加懒加载（见 E3）。
- **验收**：先确定走哪条方案；若走子进程方案，需要覆盖：手动运行、F9/F10、托盘/计划、后台模式、停止与报表都能正常工作；若走最小修复，需验证「异环任务 → 鸣潮每日 → 异环任务」连续运行都正常且日志未丢。

### C3 · 鸣潮引擎开启 `custom_tasks: True` 带来的启动副作用（优先级：低–中｜已核实）

- **相关文件**：`garden_pilot/ww/engine/config.py:167`、`garden_pilot/runtime/gpcore/core/task_manager.py:32-35`（`os.makedirs(os.path.join(os.getcwd(), 'gp_tasks'))`）、`garden_pilot/dna/engine_config.py:68`（DNA 已设 `"custom_tasks": False`）、`garden_pilot/nte/combat_runner.py:164`（NTE 也设 False）
- **现象**：每次引擎初始化都会在宿主当前工作目录创建/扫描 `gp_tasks/`（以及 `ok_tasks`、插件目录等），项目根目录里空的 `gp_tasks/`、`ok_tasks/` 目录即由此产生；启动时还多一轮 glob/导入扫描。
- **修复建议**：在 `ww/bridge.py` 的 `_engine_config()`（构造最终 config 处，bridge.py 约 270-300 行，待复核）里或 `ww/engine/config.py` 里把 `custom_tasks` 设为 `False`（注意确认是否真的有用户自定义任务依赖它；若依赖，改为在宿主侧管理文件夹）；清理后删除根目录空目录（见 F3）。
- **验收**：运行一次鸣潮每日后根目录不再新生成 `gp_tasks/`；`selftest.py` 通过。

### C4 · 周常乐园逻辑在宿主与引擎各有一份（优先级：低–中｜待复核具体行号）

- **相关文件**：`garden_pilot/ww/runner.py`（`GardenRunner`）、`garden_pilot/ww/engine/src/task/GardenTask.py`
- **现象**：`GardenRunner` 与引擎的 `GardenTask` 几乎逐行同构（同样的 `"6000"` 正则/优先级列表/点击坐标/不感兴趣处理）。每日流程用引擎版，周常页面用宿主版，任何识别或坐标修复都要改两处，已经存在漂移风险。
- **修复建议**：让周常页面直接调度引擎的 `GardenTask`（与每日同一入口），或抽出两者共用的最小模块（逻辑 + 常量）由两边引用。动手前先 diff 两份确认差异点（尤其次坐标是否一致）。
- **验收**：周常乐园通过引擎任务运行并得到与之前一致的日志/结算；`selftest.py` 里针对 `GardenRunner` 的离线检查相应调整（若删除了宿主类）。

### C5 · 周常 runner 无看门狗，完成判定依赖字面 "6000"（优先级：中｜待复核）

- **相关文件**：`garden_pilot/ww/runner.py:21`（`"6000"` 正则）、`381-391`（`is_weekly_completed`/`is_garden_done`）、`425`（`while True` 主循环）、`457-473`（重启点击逻辑）、`183、203`（`ocr_texts`/`ocr_detections` 每次都 `refresh()`）
- **现象**：主循环只有结算或 StopRequested 才退出，没有最大时长或无进展检测，卡住时一直空转；用 `"6000"` 字面量判断完成，遇到「6000/6000」等文本可能误判；同一次迭代内 OCR 可能重复抓帧。
- **修复建议**：加最大运行时长/无进展看门狗（参考 `nte/combat_runner.py:454-465` 的 inactivity watchdog）；用结构化模式（如 `(\d+)\s*/\s*6000` 且总数=6000）替代子串；`ocr_*` 接受已抓取的 `frame` 参数避免同一轮重复 `refresh()`。
- **验收**：构造文本「6000/6000」的假 OCR 结果不再被当成完成；`selftest.py` 对应逻辑检查通过；人为制造静止画面能在看门狗时限内失败退出并写日志。

---

## 批次 6：可维护性与死代码（在功能批次之后做，避免冲突）

### E1 · `garden_app.py` / `GardenWindow` 体量过大，双车道引擎与单序列引擎复制（优先级：中｜已核实体量，配对函数待复核精确行号）

- **相关文件**：`garden_app.py`（7303 行），`GardenWindow`（2885–7158，约 4270 行、170+ 方法）；近似成对的函数：
  - `_release_auto_game_for_next`（约 5110） ↔ `_release_lane_game_for_next`（约 6172）
  - `_close_finished_auto_game`（约 5148） ↔ `_close_lane_game`（约 6213）
  - `_aggregate_auto_summary`（约 5318） ↔ `_aggregate_parallel_summary`（约 6291）
  - `_finish_auto_sequence`（约 5228） ↔ `_maybe_finish_parallel_run`（约 6383）
  - `_abort_auto_sequence`（约 5275） ↔ `_abort_parallel_run`/`_finalize_parallel_abort`（约 6433/6481）
  - `on_finished`（4868） ↔ `_on_lane_worker_finished`（约 6073）
  - `_on_ww_engine_finished`（约 4768） ↔ `_on_lane_ww_finished`（约 5766）
  - `_on_nte_launch_finished`（约 4548） ↔ `_on_lane_launch_finished`（约 5953）
  - `start()` 里的 QThread 装配（4477–4493） ↔ `_start_lane_worker_group`（约 5868–5893）
  - 约 35 处 `QTimer.singleShot` 轮询链（`grep -n "QTimer.singleShot" garden_app.py`）
- **建议的渐进路径**（不要一次性大重写，和批次 1–5 的改动分开做）：
  1. 先抽 `_launch_worker(thread, worker, callbacks)` 之类的小助手并替换所有启动点；
  2. 把计划执行抽象成「计划 = 若干 lane（串行序列）+ 共享报告/通知」的控制器，单序列视为只有一条 lane，让并行和单序列走同一套串联/收尾/失败聚合/报告逻辑；
  3. 再把 schedule 编辑、report 页、settings 页的逻辑拆到各自模块，`GardenWindow` 只做装配和信号转发。
- **验收**：每步保持 `selftest.py` 通过 + 手动跑一次「单行计划」「双行计划」「手动任务」与改造前行为一致。

### E2 · `GameTasksPage` 通用游戏页与部分注册表兼容代码是死代码（优先级：低｜已核实）

- **相关文件**：`garden_app.py:885-1030`（`GameTasksPage`）、`garden_app.py:2941`（`self.game_pages` 仅初始化与写入，没有任何 `self.game_pages[module.key] = page` 之外的读取方，且 `_build_generic_game_page` 只在 `key not in self.game_modules` 时调用——当前 `wuthering/nte/dna` 三个模块都有专属分支，3143 附近的构建从不触发）；`garden_pilot/scheduler.py:423-541`（`TaskScheduler.create` / `run_now` 无生产调用）；`garden_pilot/tasks/registry.py:18-47、182-209`（`SCHEDULE_PLANS`、`SCHEDULE_TASKS`、`expand_schedule_keys` 仅 `selftest.py` 引用）
- **修复建议**：删除 `GameTasksPage`、`_build_generic_game_page` 及 `game_pages` 相关分支（或明确保留并在 selftest 中构造一次）；`scheduler.create/run_now` 若无保留价值则删，并同步去掉 `selftest.py` 的对应断言或改成测试仍保留的 API；`tasks/registry.py` 的兼容导出逐个 grep 后清理。注意 `AGENTS.md` 提到 `tasks/registry.py` 保留兼容入口，删前确认没有外部导入。
- **验收**：`python -m compileall` + `selftest.py` 通过；`grep -rn "GameTasksPage\|expand_schedule_keys\|SCHEDULE_PLANS" . --include=*.py` 无残留生产引用。

### E3 · 异环模块内的死代码、重复 UI、启动时 eager 初始化（优先级：中｜部分待复核）

- **相关文件**：
  - 死代码树：`garden_pilot/nte/tasks/anomaly.py:223、305、353`、`cinema.py:32`、`daily.py:146`、`store.py:30` 的 `_legacy_run_step` 以及配套的 `_DungeonTask`、`cli` 等（`grep -rn "_legacy_run_step" garden_pilot/nte` 只有定义没有调用——审查已确认无调用方；`combat_runner.py:973-1054` 的 `run_auto_combat` 只被 `anomaly.py:145-147` 调用，随死树一起删除或隔离）。**删除前用 rg 再确认一次**。
  - 只在 selftest 使用的 UI 类：`nte/ui/daily.py:123`（`NteDailyPanel`）、`nte/ui/daily.py:318`（`NteConfigPages`）、`nte/ui/dialogs.py:27`（`NteSettingsDialog`）、`nte/ui/gift.py:152`（`GiftProfilesWidget`）；`garden_app.py:183-194` 导入了它们但只用了 `NteDailyPage`/`NteSettingsDialog`（待复核实际使用）。
  - 失效的设置项：`nte/ui/dialogs.py:92、219` 读写 `anomaly_domain_rounds`，而运行读取的是 `anomaly_domain_claim_count`（`combat_runner.py:724`、`settings.py:240-241` 有迁移逻辑，先确认现有 `config/nte.json` 两个键的值再决定怎么统一）；对话框里的 `volleyball_wc_p1/p2`、`pilgrimage_row_y` 实时路径不读取（`combat_runner.py:87、571-572` 硬编码 `WEEKLY_PLAYER_POINTS`）；`settings.py:113-181` 约 28 个字段只被死代码或自身引用。按「只保留一个来源」清理，并对用户配置做兼容迁移（不丢已有值）。
  - 启动阻塞：`nte/ui/page.py:60-62` 在 `NtePage.__init__` 里无条件 `NteCharacterCenterPanel()` → `character_manager()` → `_runtime()` → `combat_runner._prepare_path()` 在应用启动时就修改 `sys.path`/`sys.modules` 并导入 vendor 包；`_scan_team` 等同步抓图匹配、导入/导出 ZIP 都在 GUI 线程做（`nte/ui/character_center.py:1683-1742、1598-1606、1894-1913`，待复核）。改为首次点击「角色中心」页签时再构造，扫描/导入放 worker 线程。
- **修复建议**：分小步：① 删 `_legacy_run_step`/`_DungeonTask`/`run_auto_combat` 并跑 selftest；② 角色中心懒加载；③ 统一 NTE 设置字段与对话框（含配置迁移）。
- **验收**：每小步后 `selftest.py` 通过；NTE 每日/周常/赠礼/角色中心手动冒烟正常；启动时不再导入 `nte_combat`（可用 `python -c "import garden_app"`/启动日志观察）。

### E4 · 二重螺旋中间层死代码与两套设置编辑器（优先级：中｜部分待复核）

- **相关文件**：
  - `garden_pilot/dna/engine_config.py:21-32`（`TASK_DEFS`）、`50-63`（`onetime_tasks`）都没有注册 `AutoLetterOpenTask`（`dna/engine/letter.py:95`，1124 行）、`AutoExpulsion`（`expulsion.py:15`）、`AutoSkill`（`auto_skill.py:12`）、`CommissionSkillConfig`（`config_tasks.py:135`）、`create_skill_ticker`（`commissions.py:734`）；`letter.py:1092-1165` 复制了 `auto_rounds.py` 的轮次逻辑且已漂移（`auto_rounds.py:3-4、36-48` 的注释说明 OCR 的「轮次x/99」行不能判定开关状态，用的是 knob 亮度；`letter.py:1109-1112` 仍返回 OCR 命中即 True）；`mijin.py:640-760` 定义了一批被 `CharacterRotationMixin` 别名（768-779）覆盖的方法，其中 `run_character_skill`（694）无调用方，`find_reward_5000`（531-537）及 `REWARD_GIFT_COORD/REWARD_5000_COORD`（90-91）未使用。
  - 两套设置编辑器：`dna/ui/options.py:113-169`（读写 `AutoHedge.json`、`Auto65ArtifactTask_Fast.json`，默认 `"战斗侦测": False`）与 `dna/ui/task_pages.py:101-158、236-248`（读写 `AutoExpulsion.json` + 上面两个 + `AutoMijinTask.json`），而 `commissions.py:116` 默认 `"战斗侦测": True`。`page.py:56-57` 挂载的是 `DnaDailyRunPage`/`DnaWeeklyPage`，`DnaDailyPage`/`DnaDailyPanel` 只在 selftest 用（待复核）。
  - `dna/engine/ui_defs.py` 有大量未被任何 `screen_box(...)` 引用的坐标块（如 `DARK_START_TEXT` 99、`DARK_HUD_ROUND` 102、`DISMANTLE_*` 108-129、`DARK_RESULT_BUTTONS` 132、`EN_ACTIVITY_TABS` 156-158、`THEATRE_*` 169-172、`SYR_HUD_MARKER` 176、拆解/清理与剧院相关 `COORD` 条目；待复核）。
- **修复建议**：先确认这些未注册任务是否还需要（若不需要直接删除 `letter.py`/`auto_skill.py`/`expulsion.py`/`config_tasks.py` 及 selftest 对它们的引用；若需要则注册进 `TASK_DEFS` 并让 `AutoLetterOpenTask` 复用 `auto_rounds.py` 的唯一实现）；合并 DNA 设置到 `garden_pilot/dna/settings.py` 一个读写入口，删掉不挂载的页面；清理 `ui_defs.py` 无用坐标和 `mijin.py` 死方法。
- **验收**：`selftest.py` 通过；DNA 每日/迷津冒烟正常；`grep` 无残留引用。

---

## 批次 7：存储与工程目录卫生

### F1 · 日志与截图没有保留策略（优先级：中｜已核实）

- **相关文件 / 现状**：只有 `logs/reports` 有 7 天清理（`garden_pilot/run_reports.py:127-162` 的 `prune_reports`）。当前磁盘：`logs/reports` 359 MB / 1686 个文件（6 天），`logs/screenshots` 116.6 MB / 59 张（无清理），`logs/` 下引擎日志与 `nte_engine.*.log` 单日 6.3 MB（12 月累计约 70 MB），整个 `logs` 目录约 555 MB。
- **修复建议**：在应用启动/收尾时加一个 `logs` 清理任务：`logs/screenshots` 保留最近 N 天（例如 7 天）或最近 M 张；引擎 log 若已有轮转（`nte_engine.2026-12-17.log` 形态）确认轮转上限并清理旧文件；`run_reports` 报告里 `MAX_FRAMES=160` 的 JPEG 可评估是否降到 ~80 张或更高压缩率以减小 7 天内体积（按需，先量一次单次任务实际张数）。清理逻辑写成共享函数并在收尾线程中调用（与 A5 的异步收尾一致），不要引新依赖。
- **验收**：手动构造超过保留期的文件，运行一次清理任务后旧文件被删、新文件保留；`selftest.py` 对有保留逻辑的纯函数可加离线检查。

### F2 · 配置备份把 67 MB 运行时缓存打进 zip（优先级：低–中｜已核实）

- **相关文件**：`garden_pilot/config_backup.py:17-33`（`export_config` 对 `CONFIG_DIR.rglob("*")` 全量打包）、`config/dna/home/cache/`（Playwright profile/缓存 + OpenVINO blob，约 66.9 MB，338 个文件）
- **现象**：每次备份（设置页手动备份、每次恢复前的自动备份）都会把 DNA 引擎的浏览器缓存和 OpenVINO 模型缓存打进 zip；恢复时也会整包写回。
- **修复建议**：`export_config` 跳过已知缓存目录（如 `config/dna/home/cache`、任何 `cache/` 子目录，最好显式白名单 + 排除表）；恢复时同样跳过这些目录。确认备份内容仍包含 `config/dna/home` 下真正的用户数据（如 `cache` 之外的配置/存档）。
- **验收**：备份 zip 体积明显变小且不含 `dna/home/cache`；恢复后 DNA 首次运行能自动重建缓存并正常运行。

### F3 · 工作区有打包产物、空目录与上级草稿文件（优先级：低｜已核实）

- **现状**（项目目录 `C:\Users\Administrator\Desktop\GardenPilot\GardenPilot` 下）：`build/` 24.5 MB、`dist/` 560.5 MB（PyInstaller 产物）；空目录 `gp_tasks/`、`ok_tasks/`（上游品牌名目录）、`custom_chars/`、`logs/dna_runtime/`；上级目录 `C:\Users\Administrator\Desktop\GardenPilot` 下还有 `.analysis/`（含上游源码与截图草稿）、`cache/`（约 50 MB，与项目内 cache 重复）、`_gift_match_test.py`、`_inspect_coco.py`、`_opencc.json`、`_opencc120.json`、`_pyjson.tmp`。
- **修复建议**：与用户确认后清理（本次审查不删除任何文件）：删除空的 `ok_tasks/`、`gp_tasks/`（C3 修完后不应再生成）、`custom_chars/`（若确认无用户数据）；`build/`、`dist/` 若不需要当前产物可删，需要时按 `README.md` 重新打包（注意 AGENTS 约定不要主动打包）；上级草稿移到项目外或删除；补充/核对 `.gitignore` 覆盖 `build/`、`dist/`、`logs/`、`config/dna/home/cache/`（项目目前不是 git 仓库，按需要）。
- **验收**：清理后项目根目录只剩源码/资源/配置/文档/日志等必要目录；`selftest.py` 与启动不受影响。

---

## 状态追踪

修复时把每条的「状态」改成 `已修复（对话/日期）` 或 `不做（原因）`。建议顺序：**批次 1 → 2 → 3 → 4 → 5 → 7 → 6**（批次 6 的重构最后做，减少与前面功能修改的冲突）。

| 编号 | 标题 | 优先级 | 批次 | 状态 |
| --- | --- | --- | --- | --- |
| A1 | 异环赠礼 unlimit_gift 模板缺失，保护失效 | 高 | 1 | 已修复（对话1，2026-12-19） |
| A2 | 外置角色 `src.*` 别名短路径比较失效（selftest 失败） | 高 | 1 | 已修复（对话1，2026-12-19） |
| A3 | 鸣潮角色循环进度监控连接失败 | 中 | 1 | 已修复（对话1，2026-12-19） |
| A4 | `is_busy` 与 `_any_run_active` 不一致 | 中 | 1 | 已修复（对话1，2026-12-19） |
| A5 | 关游戏/报告收尾阻塞 GUI 线程 | 高 | 2 | 已修复（对话1，2026-12-19） |
| A6 | 「今日」口径与 `daily_reset_hour` 不一致 | 低–中 | 1 | 已修复（对话1，2026-12-19） |
| A7 | 日志来源筛选缺项 + 快捷键日志不进日志页 | 低–中 | 1 | 已修复（对话1，2026-12-19） |
| B1 | DNA `wait_condition` 无间隔抓帧 + sleep 清帧缓存 | 高 | 4 | 已修复（对话2，2026-12-19） |
| B2 | DNA 每日/迷津全帧 OCR 轮询 | 中 | 4 | 已修复（对话2，2026-12-19） |
| B3 | DNA 预览/状态高频 IO + 分辨率锁线程不停 | 中 | 4 | 已修复（对话2，2026-12-19） |
| C1 | 每次运行新建 GPCore，设备/订阅不清理 | 高 | 5 | 已修复（对话2，2026-12-19） |
| C2 | 两套引擎共享/改写进程全局状态 | 高 | 5 | 已修复（对话2，2026-12-19） |
| C3 | 鸣潮引擎 `custom_tasks: True` 副作用 | 低–中 | 5 | 已修复（对话2，2026-12-19） |
| C4 | `GardenRunner` 与 `GardenTask` 重复 | 低–中 | 5 | 已修复（对话2，2026-12-19） |
| C5 | 周常 runner 无看门狗、`"6000"` 判定脆弱 | 中 | 5 | 已修复（对话2，2026-12-19） |
| D1 | 预览管线三次全帧拷贝 + 全尺寸平滑缩放 | 高 | 3 | 已修复（对话1，2026-12-19） |
| D2 | 模板重复解码 + 每次运行重建 | 中 | 3 | 已修复（对话1，2026-12-19） |
| D3 | `find_game_window` 反复枚举窗口+OpenProcess | 中 | 3 | 已修复（对话1，2026-12-19） |
| D4 | `history.json` UI 热路径反复全量解析 | 中 | 2 | 已修复（对话1，2026-12-19） |
| D3-COM | 计划任务 COM 调用同步在 GUI 线程 | 中 | 2 | 已修复（对话1，2026-12-19） |
| E1 | `garden_app.py`/`GardenWindow` 过大、双车道重复 | 中 | 6 | 已修复（对话2，2026-12-19） |
| E2 | `GameTasksPage` 等死代码 | 低 | 6 | 已修复（对话2，2026-12-19） |
| E3 | 异环死代码/重复 UI/启动 eager 初始化 | 中 | 6 | 已修复（对话2，2026-12-19） |
| E4 | 二重螺旋死代码与两套设置编辑器 | 中 | 6 | 已修复（对话2，2026-12-19） |
| F1 | 日志与截图无保留策略 | 中 | 7 | 已修复（对话2，2026-12-19） |
| F2 | 配置备份打包 67 MB 缓存 | 低–中 | 7 | 已修复（对话2，2026-12-19） |
| F3 | 工作区打包产物、空目录与草稿文件 | 低 | 7 | 已修复（对话2，2026-12-19） |

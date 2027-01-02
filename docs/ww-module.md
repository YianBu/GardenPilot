# 鸣潮（WW）模块

每日入口为 `ww_daily`。

鸣潮板块已经从 `garden_app.py` 的内联页面、`garden_pilot/daily_bridge.py` 与 `garden_pilot/runner.py` 拆成独立的 `garden_pilot/ww/` 包；界面布局、文案、交互和引擎执行逻辑保持原有行为。

## 目录结构

| 路径 | 职责 |
| --- | --- |
| `garden_pilot/ww/__init__.py` | 对外导出设置、桥接与路径入口 |
| `garden_pilot/ww/paths.py` | `ENGINE_DIR`、`RUNTIME_DIR`、`ROOT`、配置与日志路径 |
| `garden_pilot/ww/settings.py` | 每日任务默认设置、`config/daily_settings.json` 读写、引擎 JSON 配置生成。运行时使用 `config/ww/`，从 `ww/engine/configs/` 补齐缺少的文件，保留已有本机配置 |
| `garden_pilot/ww/bridge.py` | 启动引擎、日志跟踪、进度监控、启动等待提示与引擎错误转换 |
| `garden_pilot/ww/runtime.py` | `WwEngineWorker`、`WwEngineController` 与线程启动辅助 |
| `garden_pilot/ww/runner.py` | 周常乐园状态机 `GardenRunner` |
| `garden_pilot/ww/ui.py` | `WwPage`、`WwWeeklyPage`，并重新导出 `WwDailyPage`、`WwMiscPage` |
| `garden_pilot/ww/daily_page.py` | `WwDailyPage`：方向 A「运行台」布局的每日任务页（步骤流水线、配置摘要、状态与日志、底部操作条） |
| `garden_pilot/ww/misc_page.py` | `WwMiscPage`：继承 `WeeklyTasksPage` 的杂项页（左侧任务列表、右侧任务面板与「运行任务 / 停止」按钮、底部状态与日志），放置不随每日流程运行的手动工具（当前为「鸣潮-手动标准融合」） |
| `garden_pilot/ww/engine/` | 鸣潮专用引擎：`config.py`、`src/`、`assets/`、`configs/`、`i18n/`、`icons/` |
| `garden_pilot/runtime/` | 多游戏共用的 `gpcore/` 与 `pyappify/` 运行时 |
| `garden_pilot/ui_common.py` | 共享 Qt 组件：`TaskCard`、`TaskBoard`、`WeeklyTaskRow`、`WeeklyTasksPage`、设置行 `setting_row`、状态配色 `status_color` 与帧转换 `frame_to_pixmap` |
| `garden_pilot/daily_bridge.py` | 兼容转发入口，重新导出 `garden_pilot.ww` 的原有名称 |
| `garden_pilot/runner.py` | 周常乐园状态机兼容转发入口 |

## 行为约定

- `WwPage` 保留「日常任务 / 周常任务 / 杂项」三个分段并带 `page_qss("wwPage")` 局部样式（方向 A 黑底胶囊分段栏），`WwWeeklyPage` 因此与每日页同样呈中性配色；`WwWeeklyPage` 的控件顺序、对象名、按钮文案、提示文案和信号触发时机与原页面一致。「杂项」分段（`WwMiscPage`，`add_tab(..., board=False)`，不作为任务板）沿用周常任务页的外观与布局：左侧「杂项」任务列表列出「鸣潮-手动标准融合」，右侧任务面板顶部是标准的「运行任务 / 停止」按钮，下方「说明」区列出风险提示、使用条件与结束位置（隐藏「重置配置」）；底部是共用的状态与日志面板。`WwDailyPage` 的操作条只保留「运行任务」与「停止」。
- 手动标准融合只能从杂项页点击「运行任务」或左侧 ▶ 并在确认弹窗中勾选后运行：`WwMiscPage` 确认后经 `run_requested` 由 `WwModule.build_page()` 临时置位 `misc._fusion_confirmed` 再启动 `ww_fusion` 引擎步骤，`WwModule.engine_executor()` 在确认后消费该标记并把杂项页作为执行器绑定页面，因此融合的运行中状态、日志与停止按钮都显示在杂项页（按钮与其他任务一样显示「运行中…」与「●」）。每日与融合运行期间互斥禁用对方页面入口与每日页「运行任务」按钮。
- `WwDailyPage` 采用方向 A「运行台」布局：左列是执行流程（启动游戏 → 登录并进入大世界 → 领取月卡 → 刷取体力副本 → 领取每日奖励 → 领取邮件 → 领取先约电台，以及勾选的附加任务）与「本次配置」摘要（点「编辑」展开原有设置控件）；右列是状态与流程日志；底部操作条保留 `run_button`（运行任务）与 `stop_button`（停止）。
- 步骤流水线由 `log_view` 新追加的日志行（`RunLogView.line_added`，匹配 `bridge.py` 的「步骤：…」等文案）和 `status_label` 的最终文本驱动；`GardenWindow._set_ww_engine_running()` 调用 `WwDailyPage.set_running()`。对外的控件名（`run_button`、`stop_button`、`status_label`、`log_view`、`target_buttons` 等）与 `settings()` 返回结构不变。鸣潮每日页的流程显示是五个游戏统一参照的样式：以「游戏启动 → 大世界 → 月卡」开头，运行中当前步骤只显示固定简短说明（「正在启动游戏并等待登录…」「等待进入大世界」「正在刷取：<所选目标>」），空闲时在体力副本下方显示所选目标，启动 / 登录实况步骤按逻辑日保留完成进度；「月卡」是可选步骤（日志「发现月卡提示，点击领取」即完成并保存，没出现则记为无需完成，不占编号、不计入完成步数）。其余每日页（异环、二重螺旋、蓝色星原、白银之城）按同一约定由 `garden_pilot/ui_flow.py` 的 `DailyFlowMixin`（含 `_advance_to_step`、`_complete_launch`、`optional_steps`）实现。
- 每日设置仍保存在 `config/daily_settings.json`，页面上的目标、序号、材料与附加任务改动会立即写回（无需先运行任务或创建计划）；引擎任务配置仍写入 `garden_pilot/ww/engine/configs/`；勾选乐园后从周一起随每日检查。只有周进度页确认 6000/6000 才记录本周完成。
- 「活跃度不足时使用声骸箱子」是每日页可选设置（默认关闭，`daily_settings.json` 的 `echo_box` 写入引擎 `DailyTask.json` 的 `Use Echo Box for Daily Echo`）：日常领取完成后若活跃度仍未满 100，从背包特殊分类使用一个声骸箱子获得声骸，再领取日常奖励补足活跃度。引擎侧实现在 `garden_pilot/ww/engine/src/task/EchoBoxMixin.py`，`echo_box_*` 12 张模板位于 `garden_pilot/ww/engine/assets/templates/`。
- 每日附加任务已移除「体力副本后领取版本活动赠礼」：每日页不再提供该复选框，`daily_settings.json` 不再保存 `version_rewards`，引擎 `DailyTask.json` 不再写入 `Claim Version Rewards`（旧键在 `prepare_configs` 时清除），流程日志与步骤流水线也不再出现「版本赠礼」。邮件领取仍单独执行，按新终端信封图标位置与「全部领取」OCR 判定（`garden_pilot/ww/engine/src/task/BaseWWTask.py` 的 `claim_mail`），先约电台免费奖励弹窗会在确认后核验页面返回；外部登录更新等待与重启后窗口复用见 `src/task/BaseWWTask.py` 与 `src/game_launcher.py`。
- 鸣潮窗口在运行前统一调整为 `1920x1080` 客户区：每日引擎在 `bridge.run_engine()` 中调整，后台线程在整个引擎运行期间持续把可见窗口保持在 `1920x1080`（冷启动时游戏会先把隐藏窗口设成 1920x1080，切到可见后又按自身显示设置变成 2560x1440，所以不能调整成功一次就停止）；周常任务在 `GardenWindow.start()`、`GardenRunner.run()` 与 `garden_app.py` 的启动/并行轨道/Worker 中调整；窗口处于最大化时先还原再调整。引擎的 `resize_to` 也以 `(1920, 1080)` 为首选。引擎读取的界面固定等待改为轮询或缩短，以减少每步之间的空等。
- 异环窗口同样在任务开始前统一调整为 `1920x1080` 客户区（`garden_pilot/window.py` 的 `ensure_game_window_size`，单任务、并行轨道 Worker 与异环原版引擎启动前都会调用），因为异环原版引擎只判断 16:9 且不小于 1920x1080，不会把 2560x1440 缩回 1920x1080。
- 每日引擎仍在后台线程中通过 `run_engine()` 执行；启动检查、进度监控、日志转发、停止事件、报告和自动计划衔接沿用原逻辑。
- 关闭游戏会话时（「完成后退出游戏」、计划切换到其它游戏或手动关闭会话）由 `session.close_game_session()` 一并结束游戏与启动器进程：除游戏进程名外，还按 `games.py` 的游戏档案匹配启动器名与可执行文件路径关键字/安装目录，覆盖库洛 `launcher.exe` / `launcher_main.exe` 等启动器及其子进程，不会误杀其它目录的同名程序。异环沿用 `close_nte_session()`（HTGame 与各启动器），蓝色星原、白银之城、鸣潮共用同一套关闭逻辑。
- 周常任务的运行/停止/截图测试仍连接到 `GardenWindow.start()`、`stop()`、`snapshot()`；每日任务的运行/停止仍连接到 `start_ww_daily()` 与 `stop_ww_engine()`，杂项页的手动标准融合经 `start_engine(["ww_fusion"])` 运行、停止同样走 `stop_ww_engine()`。
- `garden_pilot/ww/engine` 保持原引擎内部的 `src.*`、`gpcore`、`config` 导入方式；`garden_pilot/runtime` 提供共享 `gpcore` 与 `pyappify`，异环和二重螺旋引擎也从这里加载同一份 `gpcore`。
- `garden_pilot/daily_bridge.py` 仅作为兼容名称转发，不包含实现。
- `garden_pilot/runner.py` 保留 `GardenRunner` 旧导入路径，实现位于 `garden_pilot/ww/runner.py`。

## 自检

离线自检覆盖设置读写与配置生成、日志文案转换、路径与引擎资源存在性、后台 worker 停止事件、兼容入口以及 `WwPage` 的离屏构造和按钮信号。

```powershell
python -m compileall -q garden_pilot garden_app.py run_garden.py selftest.py
$env:QT_QPA_PLATFORM='offscreen'; python -c "import garden_app"
python selftest.py
```

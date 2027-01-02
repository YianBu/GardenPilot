# GardenPilot 开发约定

## 工程结构

- **入口**：桌面程序 `garden_app.py`；周常乐园命令行入口 `run_garden.py`。
- **任务元数据**：`TaskSpec` 定义在 `garden_pilot/task_spec.py`；`garden_pilot/tasks/registry.py` 汇总 `TASK_SPECS`、计划名称并保留兼容入口。
- **游戏模块**：放在 `garden_pilot/modules/<game>.py`，通过 `task_specs()` 提供任务规格、通过 `build_task()` 构建任务。新游戏按 `docs/new-game-integration.md` 的 GameProfile + GameModule + TaskSpec 结构落地，多游戏共用约定见 `docs/multi-game-projects.md`。
- **新任务**：继承 `garden_pilot/tasks/base.py` 的 `PilotTask`，实现 `run()`，通过 `stop_requested` 响应停止，复用基类的 OCR、点击、等待辅助方法；在对应模块的 `task_specs()` 登记，并在 `selftest.py` 补离线校验。
- **引擎边界**：共享引擎服务集中在 `garden_pilot/runtime/engine/`，覆盖任务派发、设置、截图、输入、OCR 与诊断。`runtime/gpcore/` 和 `runtime/pyappify/` 提供内置引擎兼容接口。不要复制第二份共享运行时、账号体系、更新器或遥测；共享能力与战斗逻辑不要复制到界面层，也不要跨模块引用引擎内部类。各游戏引擎隔离在 `garden_pilot/<game>/`，通过 `modules/<game>.py` 暴露：
  - 鸣潮：引擎在 `garden_pilot/ww/engine/`（登录、月卡、体力副本、声骸与战斗循环）；页面、设置、运行控制和桥接在 `garden_pilot/ww/`；`garden_pilot/daily_bridge.py` 仅为兼容转发入口。
  - 异环：引擎与任务在 `garden_pilot/nte/`；模板在 `assets/templates/nte/`，可调参数在 `config/nte.json`。
  - 二重螺旋：引擎、任务、设置与运行控制在 `garden_pilot/dna/`。
  - 蓝色星原：引擎源码在 `garden_pilot/ap/engine/`，素材、简中翻译、许可证分别放在同级 assets、i18n、licenses 目录，桥接、任务与页面在 `garden_pilot/ap/`，通过共享 `garden_pilot/runtime/engine/headless.py` 无窗口运行；每日任务页可按同名勾选项从每周开始日起优先执行往厄残影（参照异环异象巡礼：独立于委托每日，从设置的每周开始日运行到周日，更早的日期跳过），再执行委托每日，最后按勾选依次执行附加任务（家园每日、每日收菜、制作出售与排在最后的危机讨伐）；往厄残影 / 危机讨伐的详细配置（副本、难度、每周开始日、常驻目标、限时本、自动战斗与测试选项）仍在「周常任务」页，家园大模块单独成页；战斗按上游原版混用（每日 / 周常任务设置里的「使用游戏内自动战斗」默认关闭＝脚本战斗、通关后按 F1 交给游戏托管领奖，开启＝ F1 全程托管；未解锁 F1 的副本走脚本战斗＋走位开箱保底），杂项页是脚本战斗的自动战斗配置（闪避 / 弹反与判定阈值，只保存设置、不运行任务，两条脚本战斗路径共用）；设置 `config/ap.json`；详情见 `docs/ap-module.md`。
  - 白银之城：引擎源码在 `garden_pilot/sp/engine/`，素材、简中翻译、许可证分别放在同级 assets、i18n、licenses 目录，桥接、任务与页面在 `garden_pilot/sp/`；每日任务为一键日常的城市地产、邮件、历练、城中漫游/足迹与侦探行令（不保存执行报告），咖啡工坊为每周一执行的周常任务（无独立页，在周常任务页设置与运行）；设置 `config/sp.json`；详情见 `docs/sp-module.md`。
- **运行编排**：`garden_pilot/orchestration/` 承载运行编排：`plan.py`（任务 key → 计划步骤）、`summary.py`（运行摘要与失败原因）、`hud.py`（悬浮窗快照）、`state.py`（资源占用与跨游戏退出确认）、`executor.py`（`Worker` 与模板缓存）、`steps.py`（统一执行器 `StepExecutor` / `WorkerStepExecutor`）、`schedule.py`（定时计划快照与队列）、`serial.py`（步骤状态与运行锁）、`runtime.py`（PlanRuntime 与关闭计数）、`dispatch.py`（位置和启动交接约束）、`coordinator.py`（无 Qt 的单队列运行周期与终态提交）、`sequence.py`（单队列自动序列的 Qt 适配）。`garden_app.py` 的 `GardenWindow` 用单一 `self._step` 执行器承载单次运行（任务线程 / 模块引擎 / 启动器），对外保留 `worker` / `ww_engine_worker` / `nte_launch_worker` 等只读属性；`garden_pilot/window_start.py` 负责启动与执行器交接，`garden_pilot/window_execution.py` 负责兼容状态属性、任务和引擎的报告收尾。引擎和启动器的实现分别在 `ww/runtime.py`（`WwEngineExecutor`）与 `nte/runtime.py`（`NteLaunchExecutor`），由模块的 `engine_executor()` / `launch_executor()` 返回，共享层不按游戏分支。`garden_pilot/runner.py` 仍是鸣潮周常乐园的旧兼容入口，不要与编排包混淆。
- **Windows 子会话**：`garden_pilot/child_session/` 把游戏自动化（鸣潮 / 异环 / 蓝色星原 / 白银之城与二重螺旋云游戏）放到 Windows 子会话运行，做法：宿主机内嵌本地回环 RDP 控件（`rdp.py`/`view.py`，`ConnectToChildSession`）登录子会话，用会话令牌 / 一次性 SYSTEM 任务 / UAC 助手把 `child_session/runner.py` 启动进子会话；运行器在子会话里执行 `run_worker`（复用 `orchestration.executor.Worker`，运行前调用模块 `prepare_run`；二重螺旋的引擎辅助进程与 Playwright Edge 也因此落在子会话里）、`run_engine`（`ww.bridge.run_engine`）、`launch`（各游戏启动器）与 `close_session`，宿主机只转发日志、状态、停止与结果并按原流程写报告/计划。逐游戏开关在「游戏库」页各游戏卡片右下角的「运行位置」下拉框（「主桌面 / 子会话」，是否提供「子会话」由模块 `supports_child_session` 决定，选择立即写入 `config/child_session.json`，默认主桌面），启用/全局选项/密码/预览在设置页「子会话」分段，密码存 Windows 凭据管理器（失败退回 DPAPI 文件），预览默认只读。新增引擎或启动、关闭路径时沿用 `RunLocation` 绑定和 `route_close` / `run_engine_remote` 路由，禁止重新读取配置切换桌面或从宿主机兜底采集子会话画面；详情见 `docs/child-session.md`。
- **计划与调度**：
  - 计划定义保存在 `garden_pilot/plans.py`（`config/schedule_plans.json`），统一由 GardenPilot 按启动时间触发。一次性计划同样在 `plans.py`（`config/one_off_plans.json`，`OneOffPlan`：游戏 + 日期 + 时间，固定执行该游戏的每日模块），到期时由程序内调度单独执行；当天若有针对某游戏的一次性计划，主计划运行（后台触发、立即运行、`--auto`）会跳过该游戏的任务继续执行其余游戏。隐藏的「计划唤醒」Windows 任务只负责把后台程序拉起到托盘，不保存任务列表（今天及未来的一次性计划时间也加入唤醒时间）；旧 Windows 触发器在唤醒任务创建成功后停用，界面不再提供 Windows 触发时间。
  - 计划任务不再区分每日 / 每周：每个计划按启动时间每天触发，可挂「鸣潮每日」「异环每日」「二重螺旋每日」「蓝色星原每日」「白银之城每日」五个模块；周常内容随对应每日任务执行（鸣潮每日周一检查周常乐园，异环每日按配置在周一 / 周日附带排球之星 / 排球清活力，二重螺旋每日周一检查迷津，蓝色星原每日先执行往厄残影（每周开始日起）再执行委托每日与附加任务、最后执行危机讨伐，白银之城咖啡工坊为每周一执行的周常任务），周常任务仍可在各游戏页面单独运行。
  - 每日入口统一用 `<game>_daily`。鸣潮为 `ww_daily`，异环为 `nte_daily`，异环的每日领取使用 `nte_claim_daily`。
  - 所有计划统一由 `normalize_plan_keys` 和 `build_plan_groups` 按游戏归组并串行执行。所有游戏按计划中首次出现的顺序执行，未勾选、禁用或被一次性计划接管的任务跳过。
  - 编辑器、卡片、定时调度、立即运行、命令行与 MCP 预览共用这一顺序。切换游戏必须确认上一款已退出。各计划共用运行锁，禁止无锁启动。
  - 同一游戏的卡片共用一次游戏会话，行内前一张任务线程结束后继续下一张，不关闭游戏；切换到不同客户端游戏前等待前一款完全退出。
  - 修改计划卡片必须立刻写入计划文件，下一次调度以最新卡片为准。
- **快捷键**：统一在 `garden_pilot/hotkeys.py` 注册和持久化（`config/hotkeys.json`）；设置页只负责编辑，启动 / 停止仍走各页面原有入口。
- **诊断、日志与备份**：运行环境自检在 `garden_pilot/diagnostics.py`；中央日志在 `garden_app.py` 的 `LogsPage`；配置备份在 `garden_pilot/config_backup.py`。新增日志写入点必须同时进入中央日志页。
- **通知**：Server酱 统一实现在 `garden_pilot/notifications.py`，配置保存在 `config/notifications.json`；界面只负责编辑和显示结果，发送、URL 校验和测试走该模块，日志不得输出完整 API URL；细节见 `docs/notifications.md`。计划完成通知受 `app_settings.notify_on_finish` 控制；每日刷新时间用 `daily_reset_hour`。不要恢复「全部任务完成后关机」。

## 公开仓库与隐私边界

仓库是公开的，只提交运行相关的代码、素材、测试与面向使用者的说明文档；以下内容不得提交或上传：

- 会话、线程的交接文档，优化进度、审查评审、问题记录、监控总结等临时工作文档，以及对话原文、压缩摘要、会话/线程 ID。需要长期保留的规则与结论写进对应模块文档或代码，过程记录留在本机（仓库外个人目录或已忽略的 `local_notes/`）。
- 本机绝对路径（用户主目录、桌面/个人资料目录、个人安装目录等）、账号、邮箱、密钥、本机代理地址。文档里的示例路径用占位符（如 `<外层工作区>`、`<本地资料目录>`）或相对路径。
- 含账号、密钥或私人配置的截图、日志、配置与缓存（`config/`、`logs/`、`cache/` 已忽略）。

提交前运行 `python tools/check_public_tree.py`，它会扫描 git 已跟踪的文本文件，命中即先本地清理再提交。

## 移植规则：清洗上游品牌

从其他自动化项目（尤其是 ok 系工具）移植功能时，必须同时完成品牌清洗再提交：

1. **代码标识**：新代码的模块名、类名、函数名、变量名、日志器、配置键、任务 key 不得使用上游命名——包括以 ok 开头且紧跟 `w`、`-`、`_`、`.` 的标识（如上游项目名、`ok-*` 任务与插件、`ok.*` 命名空间）；统一使用 garden_pilot、pilot、gp 等自有前缀。`garden_pilot/ww/engine`、`garden_pilot/runtime` 内部为兼容保留的旧名称不得泄漏到界面、日志、配置文件名或打包产品名。
2. **用户可见内容**：窗口标题、按钮、标签、提示、错误信息、托盘名、打包产品名、README、日志和截图文件名不得出现上游品牌；改用 GardenPilot、任务本身的中文名或中性描述（如“活动关卡”“每日任务”）。
3. **资源与文件**：新增目录、文件名、图标、模板前缀不得携带上游标识；不要复制上游 logo、图标或产品名。
4. **已有例外**：以下内容按原样保留，不属于需要清洗的新增内容——第三方许可证原文（`assets/THIRD_PARTY_LICENSE.txt`，其中的版权声明与项目名不得删改）、社区工坊等指向上游服务的外部 URL（如 `garden_pilot/nte/character_center.py` 与引擎内的目录源）、随附的 `garden_pilot/nte/combat_vendor/` 与 `garden_pilot/nte/app_home/` 资产、`garden_pilot/ap/` 与 `garden_pilot/sp/` 下的原有引擎兼容接口、素材、翻译和许可原文，以及 `docs/` 里的历史记录与本文件的自检模式。除这些兼容区外，代码、界面与文档不得新增上游名称。
5. **提交前自检**（在仓库根目录、PowerShell 中执行；两条 `rg` 的输出都应为空）：

       rg -n -i "\bok[w\-_.]" . --glob "!**/garden_pilot/ww/engine/**" --glob "!**/garden_pilot/runtime/**" --glob "!**/garden_pilot/nte/combat_vendor/**" --glob "!**/garden_pilot/nte/app_home/**" --glob "!**/garden_pilot/ap/engine/**" --glob "!**/garden_pilot/ap/assets/**" --glob "!**/garden_pilot/ap/i18n/**" --glob "!**/garden_pilot/ap/licenses/**" --glob "!**/garden_pilot/sp/engine/**" --glob "!**/garden_pilot/sp/assets/**" --glob "!**/garden_pilot/sp/i18n/**" --glob "!**/garden_pilot/sp/licenses/**" --glob "!**/garden_pilot/nte/character_center.py" --glob "!**/docs/**" --glob "!**/config/**" --glob "!**/cache/**" --glob "!**/logs/**" --glob "!**/tools/**" --glob "!**/build/**" --glob "!**/dist/**" --glob "!**/.venv/**" --glob "!**/__pycache__/**" --glob "!**/THIRD_PARTY_LICENSE.txt" --glob "!AGENTS.md"
       rg -n -i "ok-ww|ok-script|ok-wuthering" garden_pilot/ww/engine garden_pilot/runtime --glob "!**/assets/**" --glob "!**/__pycache__/**"

   第一条只扫描自有源码：上面排除的是兼容区与随附资产、历史文档、运行数据（`config/`、`cache/`、`logs/`）和构建产物；在排除范围之外命中，就必须清洗。第二条确认引擎与共享运行时内部也已脱钩（`assets/` 模板与模型除外）。本机没有 `rg` 时，用 Python 或编辑器按同一模式与排除列表扫描即可。

   同时确认编译、导入与离线自检通过：

       python -m compileall -q garden_pilot garden_app.py run_garden.py
       $env:QT_QPA_PLATFORM="offscreen"; python -c "import garden_app"
       python selftest.py

## 任务约定

- 启动器、普通任务和专用引擎共用 `StepExecutor` 的线程交接。内置引擎通过 `runtime/engine/headless.py` 管理会话，执行限时、停止和无进度判定复用 `RunControl`。二重螺旋保留独立进程，通过同一停止口径等待引擎进程确认退出。游戏内的就绪条件、操作和核验归所属模块。
- `finished` 表示收到执行结果。队列在执行器发出 `closed`、报告完成且资源确认释放后才推进。

- 新增或移植的任务必须出现在对应游戏板块的任务列表（或每日任务配置）中，能被「计划任务」调度，并在 `TaskSpec` 中写清名称、说明、分组、所需能力（OCR、前台输入等）。
- **梦魇巢穴**：该任务已从每日任务和培养目标中移除，不要恢复；4C 声骸的 Boss 传送属于独立功能。
- **关闭会话要连启动器一起关**：所有游戏完成任务后关闭游戏时（「完成后退出游戏」、计划切换游戏、手动关闭会话），必须同时结束该游戏的启动器及其子进程。启动器匹配信息写在 `games.py` 的 `GameProfile.launcher_exe_names` / `launcher_path_markers`，统一走 `session.close_game_session()`；异环沿用 `close_nte_session()`。新增游戏也要声明启动器信息。

## 界面约定

- **主题**：纸上游园（暖纸底 + 墨绿品牌色 + 苔绿交互色 + 琥珀进行中），以 `garden_pilot/ui_theme.py` 为准。页面底 `#F4F2EB`，侧栏 `#FBF9F3`，卡片 `#FFFDF8`，文字 `#1F2A24` / `#57534E`，边框 `#CFC5AE`（控件描边 `#C4B99F`，悬停 `#AFA48A`）；品牌墨绿 `#1B4332`（主按钮、标题），交互苔绿 `#2F7D5B`，悬停 `#276A4D`，浅底 `#E7EFE3`，描边 `#B7CFAF`；进行中含苞琥珀 `#D97706` / 文字 `#B45309`。标题类文字用 `Noto Serif SC` 衬线体，正文用微软雅黑，时间与耗时用 Cascadia Mono。旧的中性浅色靛蓝版与海盐薄荷配色已废弃，不要恢复。状态色与结果徽章的语义色见 `ui_theme.py` 的 SUCCESS / FAILED / STOPPED / RUNNING；五个游戏的信号色见 `GAME_SIGNAL`（鸣潮深蓝 `#1D4ED8`、异环青绿 `#17B0BE`、二重螺旋金色 `#D99A2B`、蓝色星原矢车菊蓝 `#4A7BC8`、白银之城珊瑚红 `#DE6658`，取自各自游戏图标主题色），统一经 `game_signal()` 取用。
- **图标**：模块内不放色块徽章——左侧导航、分段页签、任务卡片保持文字为主的克制样式；唯一例外是「游戏库」页各游戏卡片前的信号色圆点（`GAME_SIGNAL`，`ui_library.py` 的 `signal_dot_pixmap`）。每日任务「执行流程」沿用状态小图标（`ui_flow.py` 的 `StepGlyph` / `StepRow`）：待执行空心灵芝色圆环、进行中琥珀圆环加圆点、完成苔绿实心打勾、失败红色实心叉、已停止米灰方块、无需完成（可选步骤未出现，如小月卡）灰显圆环加短横且不占编号。品牌图标源文件是 `assets/icon.svg`（墨绿圆角块 + 白色描边叶 + 暖金芒），侧栏徽记是 `assets/emblem.svg`，修改 icon.svg 后重新导出 `assets/icon.png`（1024px）与 `assets/icon.ico`（16–256 多尺寸）。
- **文案**：用户可见文案保持简体中文。模块提示使用完整中文短句，并列项用「；」，句末统一「。」；模块页副标题按「每日任务……；周常任务……」的句式描述，任务说明只写自动执行的动作和结果。
- **流程步骤名与执行流程显示**：五个每日页「执行流程」都以「游戏启动 → 大世界 → 月卡 → 各自任务步骤」开头，启动器结束（状态「启动完成」）收尾「游戏启动」，进入引擎等待大世界阶段（状态「启动引擎」或异环的「等待回到大世界」）收尾「大世界」；启动、登录两个实况步骤按逻辑日保留完成进度。步骤名统一为简短名词短语（如「游戏启动」「大世界」「每日奖励」「体力副本」「每日委托」「家园」「家园制作」「重案回顾」「城中漫游」「旅馆」「异象巡礼」「夜航手册」），同类步骤跨模块同名，不用动词开头、不用「·」「/」分隔或「领奖」等异体写法；流程卡片显示名与任务名分开（各页 `_STEP_LABELS`）。运行中当前步骤下方只显示该步骤固定的简短说明（「正在启动游戏并等待登录…」「等待进入大世界」，可刷取步骤为「正在刷取：<所选目标>」），不把原始状态文本写进步骤说明；空闲时在对应步骤下方显示当前所选目标（如鸣潮「体力副本」下的目标摘要）。「月卡」是可选步骤（`DailyFlowMixin.optional_steps = ("monthly",)`，对应登录时的小月卡弹窗；大月卡任务/奖励属于「每日奖励」）：出现即记为完成并按逻辑日保存，没有出现则记为无需完成（`skipped`，灰显短横、说明「未出现月卡提示」），不占编号、不计入完成步数、不阻塞今日完成与印章判定。
- **布局**：左侧导航为 计划任务 / 游戏库 / 运行报告 / 日志 / 设置（启动停「计划任务」）；「游戏库」页是两列游戏卡片（`ui_library.py` 的 `GameLibraryPage`/`GameLibraryCard`：信号色圆点 + 游戏名 + 简介 + 今日状态胶囊「今日已领 / 执行中 / 未成 / 已停 / 待园」+「进入 →」，沿用 `HarvestStamp` 五态），点击卡片进入该游戏页面；游戏页归在「游戏库」导航下（侧栏高亮游戏库，页头显示「← 游戏库」返回按钮），`_show_nav()` 同时接受导航标签和游戏名；侧栏底部是通栏贴边的「纸上游园」江南园林插画（粉墙黛瓦、石桥水榭与竹影）（`ui_rail.py` 的 `RailGardenArt`，纯绘制、不响应鼠标）。「计划任务」页顶部是「今日收获」卡（`ui_common.py` 的 `HarvestCard` / `HarvestStamp`：每款游戏一枚印章显示今日每日任务已领 / 未成 / 已停 / 执行中 / 待园），下方是计划卡片列表和「一次性计划 / 运行进度」底栏（一次性计划面板列出 `OneOffPlan`，支持新建 / 编辑 / 删除，弹窗 `OneOffDialog` 选择游戏、执行日期、执行时间与是否等待上一项任务完成；未勾选等待时到点若有任务在运行则本次跳过，勾选则排队等其结束后执行）；鸣潮用「日常任务 / 周常任务 / 杂项」分段（杂项页放手动标准融合等不随每日流程运行的手动工具），二重螺旋用「每日任务 / 周常任务」分段；异环用「每日任务 / 周常任务 / 羁遇赠礼 / 角色中心」分段；蓝色星原用「每日任务 / 周常任务 / 家园 / 杂项」分段（每日任务页只给往厄残影、危机讨伐两个同名勾选项随每日流程执行；周常任务页保留两个任务的详细设置与单独运行入口；杂项页放战斗模块的自动战斗配置，左侧条目 / 右侧配置页，默认启用、无运行与停止按钮），白银之城用「每日任务 / 周常任务 / 咖啡工坊」分段。每日任务分段是流程卡片（步骤流水线）+ 状态与流程日志；周常任务分段是左侧任务列表 + 右侧设置与日志；大模块（家园、咖啡工坊）单独成页；角色循环作为战斗能力内置，不提供单独配置页。「运行报告」页查看历史报告，「日志」页集中筛选和导出日志，「设置」页按功能分为「快捷键 / 后台与启动 / 子会话 / 通知 / 运行维护 / 主题」分段，配置快捷键、后台、子会话、通知、环境自检和配置备份。
- **快捷键与自动模式**：全局快捷键默认 F9 切换启动 / 停止、F10 仅停止。切换键按当前页面决定启动哪个任务，运行中则停止全部脚本；在「设置」或「计划任务」页触发时，使用最近打开的鸣潮 / 异环 / 二重螺旋页面。新增页面或任务入口时必须接入 `GardenWindow._hotkey_toggle`。自动模式（`--auto`）下不要弹出阻塞式对话框，失败写入日志并退出。

## 游戏模块

- `garden_pilot/games.py` 定义 `GameProfile`：进程名、窗口标题提示、窗口类、基准分辨率、默认输入方式、信号色 `signal_color`。新增游戏先加档案。
- 游戏模块继承 `garden_pilot/modules/base.py` 的 `BaseGameModule`：必须实现 `task_specs()` / `build_task()`，按需声明 `daily_entry()/daily_label()/daily_task_keys()/daily_group_keys()/daily_expansion()`（每日入口与归并口径）、`hoists_daily_label()`、`keeps_window_size`、`launchable_without_window`、`prepare_run()`、`capture_backend_warning()`、`load_templates()`、`build_page()/board_for_keys()/show_tab_for_board()/start_hotkey()`、统一执行器声明 `engine_executor(window, keys)`（有 `kind="engine"` 任务的模块）/ `launch_executor(window, keys)`（支持自动拉起窗口的模块，如异环）、以及打包声明 `bundle_dirs()/bundle_hidden_imports()/bundle_collect_packages()/bundle_pathex()` 等可选钩子。共享层（计划、报告、HUD、导航、运行器、`GardenPilot.spec` 经 `build_manifest.py`）只查询 `REGISTRY` 与模块声明，不要新增按游戏 key 的特判；`selftest.py` 的共享层守门检查会扫描 plans/run_reports/run_hud/ui_common/orchestration(plan,summary,executor) 等文件里的游戏 key 字面量。模块的 `TaskSpec` 从 `garden_pilot/task_spec.py` 导入（不要从 `tasks.spec` 导入，会触发包级循环导入），`TaskSpec.group` 必须属于 `TASK_GROUPS` 受控分组，任务清单用 `TaskSpec.factory`（`"包.模块:类名"` 字符串延迟导入）作唯一事实来源、`build_task` 用 `self.task_class(key)` 解析；周常任务用 `TaskSpec.weekly / weekly_day` 声明，由 `garden_pilot/weekly.py` 统一记录每周完成标记（周一重置，失败不写可补跑，`weekly_due`/`due_weekly_tasks` 为共享调度判断）。模块设置可用 `settings_schema()`（`SettingField`）声明，`GenericGamePage` 自动生成表单并读写 `config/<game>.json`（默认 `load_settings/save_settings`）；`diagnostics()` 返回模块诊断项合并进环境自检；`tray_enabled/start_daily()`、`sync_page_settings()`、`close_note()/close_after_run()` 分别接管托盘快捷入口、创建计划前保存页面设置与运行后关闭会话。页面骨架统一用 `ui_common.SegmentedGamePage`：没有专属页面的模块用 `GenericGamePage` 按 `TaskSpec.group` 自动生成分段页与设置表单。
- **离线自检**：`selftest.py` 是总入口，各游戏套件在 `garden_pilot/ww/selftest.py`、`nte/selftest.py`、`dna/selftest.py`、`ap/selftest.py`、`sp/selftest.py`（各提供 `run()`，由模块 `selftest_path` 声明、`run_module_selftests()` 按 `REGISTRY` 顺序调用），共享 Qt 单例在 `garden_pilot/selftest_kit.py`；共享层守门检查扫描 plans/run_reports/run_hud/ui_common/weekly/build_manifest/orchestration(plan,summary,executor,sequence,steps,state,lanes) 等文件并禁止 `garden_app.py` 出现游戏专属耦合关键词。
- 游戏专属代码统一使用短前缀：鸣潮 `WW`、异环 `NTE`、二重螺旋 `DNA`、蓝色星原 `AP`、白银之城 `SP`。模块类、页面类和专属线程使用同名前缀，例如 `WwModule`、`NteWeeklyPage`、`DnaDailyPage`、`ApPage`、`SpPage`、`WwEngineWorker`；共享基类与通用组件不加游戏前缀。模块和任务文件的首行说明统一写成「游戏中文名（前缀）· 职责」。
- `TaskSpec.game` 决定任务归属；每个游戏板块只显示本模块的任务卡片，运行队列会按模块自动找窗口。
- 共享界面组件：`garden_pilot/ui_common.py`（`TaskCard`、`TaskBoard`、`WeeklyTaskRow`、`WeeklyTasksPage`、`HarvestCard`、`HarvestStamp`，以及 `setting_row`、`option_row`、`status_color`、`frame_to_pixmap`）、`garden_pilot/ui_theme.py`（配色与 `page_qss`）、`garden_pilot/ui_flow.py`（`StepRow`、`StepGlyph`、`StatusDot`、`status_tone`）。共享设置行、选项行、状态配色与帧转换统一复用 `ui_common.py`，不要在页面里重复实现。
- **鸣潮**：页面、设置、运行控制与桥接在 `garden_pilot/ww/`，引擎在 `garden_pilot/ww/engine/`；细节见 `docs/ww-module.md`。
- **异环**：界面在 `garden_pilot/nte/ui/`（`NtePage`、每日 / 周常 / 赠礼 / 角色中心页面与 `NteConfigPageMixin`），启动器后台线程与运行辅助在 `garden_pilot/nte/runtime.py`；`garden_pilot/nte/character_center_ui.py` 保留为角色中心兼容入口。异环-钓鱼、异环-排球之星和异环-排球清活力直接调度 `garden_pilot/nte/combat_vendor/nte_combat/tasks/` 下的完整原版任务，模板在 `garden_pilot/nte/combat_assets/templates/`；不要用简化循环替代，引擎不可用时明确报错。细节见 `docs/nte-module.md`。
- **二重螺旋**：界面在 `garden_pilot/dna/ui/`（`DnaPage`、`DnaDailyRunPage`、每日选项与设置页）；选项行、状态配色与帧转换复用 `ui_common.py` 的 `option_row`、`status_color`、`frame_to_pixmap`。细节见 `docs/dna-module.md`、`docs/dna-daily-requirements.md`、`docs/nte-volleyball-energy.md`。
- **蓝色星原 / 白银之城**：界面在 `garden_pilot/ap/ui/` 与 `garden_pilot/sp/ui/`（每日运行台、周常页、家园大模块页与杂项自动战斗配置页）；引擎在各自 `engine/` 包并由 `garden_pilot/runtime/engine/headless.py` 驱动无头 `gpcore`。细节见 `docs/ap-module.md`、`docs/sp-module.md`。

## 版本与发布

- 版本号在 `garden_pilot/version.py` 的 `VERSION`，从 `1.0.0` 开始；GitHub Release 标签加 `v` 前缀（如 `v1.0.0`）。
- 每次更新发布把版本号加 `0.0.1`，逢十进一（`1.0.9` → `1.1.0`，`1.9.9` → `2.0.0`）。用 `python -m garden_pilot.version bump` 改写版本号，`next` 只查看下一版本。
- 「关于」页（`garden_pilot/ui_about.py`、`garden_pilot/updates.py`）展示项目支持内容、检查更新与爱发电链接。检查更新只读查询 GitHub Releases 最新正式发布；发现新版本后由用户点击「立即更新」才会下载、校验并解压更新包，随后启动 PowerShell 更新助手：等待主进程退出后替换文件并自动重启（打包版替换 `GardenPilot.exe` 与 `_internal`，保留 `config`/`logs`/`cache`；源码运行用 tag 源码包覆盖程序文件并保留 `config`/`logs`/`cache`/`.git`）。不要在启动时自动检查/自动弹窗，不要在用户未点击时后台下载或静默安装。
- 打包版发布必须附带名为 `GardenPilot-v<版本>-win64.zip` 的 Release 附件（顶层目录 `GardenPilot/`，含 `GardenPilot.exe` 与 `_internal/`），否则打包版无法应用内更新；源码运行模式直接下载 `refs/tags/v<版本>.zip`。
- 「设置 → 下载」统一管理检查更新、更新包、游戏包和可选译文的连接方式，保存在本机 `config/updates.json`。默认跟随系统代理或代理环境变量，也可选直连或指定代理。不要在代码或文档中写死本机代理地址。

## 打包约定

- 发行版由主程序和五个可选游戏包组成。主程序只保留元数据与共享依赖；各游戏的运行源码、专属资源及许可由 `tools/build_game_packs.py` 生成独立 ZIP。包安装在应用目录的 `game_packs/`，按当前主程序版本匹配，配置和日志留在各自的数据目录。自动计划遇到缺包应记录原因并继续执行可用游戏。

- 不要主动打包 exe 或运行 PyInstaller；只有用户明确要求时才打包。
- 主许可证 `LICENSE`、统一许可说明 `docs/licenses.md`（见 `docs/licenses.md` 的「发布前核对清单」）随程序放入 `_internal/`，第三方许可原文在 `assets/THIRD_PARTY_LICENSE.txt` 与各游戏的 `licenses/`；发布时不要精简或删除这些文件，也不要移除框架署名与上游链接。

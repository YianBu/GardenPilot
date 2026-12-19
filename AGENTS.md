# GardenPilot 开发约定

## 工程结构

- **入口**：桌面程序 `garden_app.py`；周常乐园命令行入口 `run_garden.py`。
- **任务元数据**：`TaskSpec` 定义在 `garden_pilot/tasks/spec.py`；`garden_pilot/tasks/registry.py` 汇总 `TASK_SPECS`、计划名称并保留兼容入口。
- **游戏模块**：放在 `garden_pilot/modules/<game>.py`，通过 `task_specs()` 提供任务规格、通过 `build_task()` 构建任务。新游戏按 `docs/new-game-integration.md` 的 GameProfile + GameModule + TaskSpec 结构落地，多游戏共用约定见 `docs/multi-game-projects.md`。
- **新任务**：继承 `garden_pilot/tasks/base.py` 的 `PilotTask`，实现 `run()`，通过 `stop_requested` 响应停止，复用基类的 OCR、点击、等待辅助方法；在对应模块的 `task_specs()` 登记，并在 `selftest.py` 补离线校验。
- **引擎边界**：共享运行时 `gpcore` / `pyappify` 在 `garden_pilot/runtime/`，只保留一份，包含截图、输入、OCR、日志、计划、报告与诊断，三个引擎共用。不要复制第二份共享运行时、账号体系、更新器或遥测；共享能力与战斗逻辑不要复制到界面层，也不要跨模块引用引擎内部类。各游戏引擎隔离在 `garden_pilot/<game>/`，通过 `modules/<game>.py` 暴露：
  - 鸣潮：引擎在 `garden_pilot/ww/engine/`（登录、月卡、体力副本、声骸与战斗循环）；页面、设置、运行控制和桥接在 `garden_pilot/ww/`；`garden_pilot/daily_bridge.py` 仅为兼容转发入口。
  - 异环：引擎与任务在 `garden_pilot/nte/`；模板在 `assets/templates/nte/`，可调参数在 `config/nte.json`。
  - 二重螺旋：引擎、任务、设置与运行控制在 `garden_pilot/dna/`。
- **计划与调度**：
  - 计划定义保存在 `garden_pilot/plans.py`（`config/schedule_plans.json`），统一由 GardenPilot 按启动时间触发。隐藏的「计划唤醒」Windows 任务只负责把后台程序拉起到托盘，不保存任务列表；旧 Windows 触发器在唤醒任务创建成功后停用，界面不再提供 Windows 触发时间。
  - 每日计划放「鸣潮每日」「异环每日」「二重螺旋每日」；每周计划放「鸣潮-周常乐园」「异环-排球之星」「异环-排球清活力」「异环-钓鱼」「二重螺旋-迷津」。
  - 计划固定分为「客户端行」和「云游戏行」：鸣潮 / 异环卡片在客户端行，二重螺旋卡片在云游戏行。添加时按游戏自动入行；同一行内同一游戏的卡片必须相邻，添加或拖动后自动归组，行内卡片顺序就是执行顺序。
  - 两行都有任务时在启动时间同时开始、各自行内串行，只有一行时只运行该行。每行各自管理游戏会话、报告和关闭逻辑；行内切换不同客户端游戏仍须等待前一款游戏完全退出；停止全部必须同时停止两行。客户端行与云游戏行并行只在同一计划内生效，独立计划仍共用运行锁排队。
  - 同一游戏的卡片共用一次游戏会话，行内前一张任务线程结束后继续下一张，不关闭游戏。每周计划的游戏组开始前按每日任务的方式拉起游戏并进入大世界，切换游戏或每周计划结束时关闭该游戏进程及启动器。
  - 修改计划卡片必须立刻写入计划文件，下一次调度以最新卡片为准。
- **快捷键**：统一在 `garden_pilot/hotkeys.py` 注册和持久化（`config/hotkeys.json`）；设置页只负责编辑，启动 / 停止仍走各页面原有入口。
- **诊断、日志与备份**：运行环境自检在 `garden_pilot/diagnostics.py`；中央日志在 `garden_app.py` 的 `LogsPage`；配置备份在 `garden_pilot/config_backup.py`。新增日志写入点必须同时进入中央日志页。
- **通知**：Server酱 统一实现在 `garden_pilot/notifications.py`，配置保存在 `config/notifications.json`；界面只负责编辑和显示结果，发送、URL 校验和测试走该模块，日志不得输出完整 API URL；细节见 `docs/notifications.md`。计划完成通知受 `app_settings.notify_on_finish` 控制；每日刷新时间用 `daily_reset_hour`。不要恢复「全部任务完成后关机」。

## 移植规则：清洗上游品牌

从其他自动化项目（尤其是 ok 系工具）移植功能时，必须同时完成品牌清洗再提交：

1. **代码标识**：新代码的模块名、类名、函数名、变量名、日志器、配置键、任务 key 不得使用上游命名——包括以 ok 开头且紧跟 `w`、`-`、`_`、`.` 的标识（如上游项目名、`ok-*` 任务与插件、`ok.*` 命名空间）；统一使用 garden_pilot、pilot、gp 等自有前缀。`garden_pilot/ww/engine`、`garden_pilot/runtime` 内部为兼容保留的旧名称不得泄漏到界面、日志、配置文件名或打包产品名。
2. **用户可见内容**：窗口标题、按钮、标签、提示、错误信息、托盘名、打包产品名、README、日志和截图文件名不得出现上游品牌；改用 GardenPilot、任务本身的中文名或中性描述（如“活动关卡”“每日任务”）。
3. **资源与文件**：新增目录、文件名、图标、模板前缀不得携带上游标识；不要复制上游 logo、图标或产品名。
4. **已有例外**：以下内容按原样保留，不属于需要清洗的新增内容——第三方许可证原文（`assets/THIRD_PARTY_LICENSE.txt`，其中的版权声明与项目名不得删改）、社区工坊等指向上游服务的外部 URL（如 `garden_pilot/nte/character_center.py` 与 vendor 内的目录源）、随附的 `garden_pilot/nte/combat_vendor/` 与 `garden_pilot/nte/app_home/` 资产，以及 `docs/` 里的历史记录与本文件的自检模式。除这些兼容区外，代码、界面与文档不得新增上游名称。
5. **提交前自检**（在仓库根目录、PowerShell 中执行；两条 `rg` 的输出都应为空）：

       rg -n -i "\bok[w\-_.]" . --glob "!**/garden_pilot/ww/engine/**" --glob "!**/garden_pilot/runtime/**" --glob "!**/garden_pilot/nte/combat_vendor/**" --glob "!**/garden_pilot/nte/app_home/**" --glob "!**/garden_pilot/nte/character_center.py" --glob "!**/docs/**" --glob "!**/config/**" --glob "!**/cache/**" --glob "!**/logs/**" --glob "!**/tools/**" --glob "!**/build/**" --glob "!**/dist/**" --glob "!**/.venv/**" --glob "!**/__pycache__/**" --glob "!**/THIRD_PARTY_LICENSE.txt" --glob "!AGENTS.md"
       rg -n -i "ok-ww|ok-script|ok-wuthering" garden_pilot/ww/engine garden_pilot/runtime --glob "!**/assets/**" --glob "!**/__pycache__/**"

   第一条只扫描自有源码：上面排除的是兼容区与随附资产、历史文档、运行数据（`config/`、`cache/`、`logs/`）和构建产物；在排除范围之外命中，就必须清洗。第二条确认引擎与共享运行时内部也已脱钩（`assets/` 模板与模型除外）。本机没有 `rg` 时，用 Python 或编辑器按同一模式与排除列表扫描即可。

   同时确认编译、导入与离线自检通过：

       python -m compileall -q garden_pilot garden_app.py run_garden.py
       $env:QT_QPA_PLATFORM="offscreen"; python -c "import garden_app"
       python selftest.py

## 任务约定

- 新增或移植的任务必须出现在对应游戏板块的任务列表（或每日任务配置）中，能被「计划任务」调度，并在 `TaskSpec` 中写清名称、说明、分组、所需能力（OCR、前台输入等）与图标（`icon` 字段，见「界面约定」）。
- **梦魇巢穴**：该任务已从每日任务和培养目标中移除，不要恢复；4C 声骸的 Boss 传送属于独立功能。

## 界面约定

- **主题**：中性浅色 + 靛蓝强调色，以 `garden_pilot/ui_theme.py` 为准。页面底 `#F4F5F7`，侧栏与卡片 `#FFFFFF`，文字 `#18181B` / `#52525B`，边框 `#E4E6EB`；强调色靛蓝 `#4F46E5`，悬停 `#4338CA`，浅底 `#EEF0FF`，描边 `#C7D2FE`。旧的海盐薄荷配色（`#3a97ad` 等）已废弃，不要恢复。状态色：运行中 `#4F46E5`、成功 `#16A34A`、失败 `#DC2626`、停止 `#A1A1AA`；结果徽章的语义色见 `ui_theme.py` 的 SUCCESS / FAILED / STOPPED。
- **图标**：使用方向 B 的色块徽章——`garden_pilot/ui_icons.py` 定义 24 网格描边字形、9 组色调与映射。流程步骤经 `STEP_BADGES`（由 `ui_flow.py` 的 `StepBadge` 渲染，含待执行 / 进行中 / 完成 / 失败 / 停止状态），任务卡片读 `TaskSpec.icon`，左侧导航用 `NAV_BADGES`，分段页签用 `badge_icon()`。新增字形或步骤先在 `ui_icons.py` 注册；品牌图标源文件是 `assets/icon.svg`，修改后重新导出 `assets/icon.png`（1024px）与 `assets/icon.ico`（16–256 多尺寸）。
- **文案**：用户可见文案保持简体中文。模块提示使用完整中文短句，并列项用「；」，句末统一「。」；模块页副标题按「每日任务……；周常任务……」的句式描述，任务说明只写自动执行的动作和结果。
- **布局**：左侧导航为 计划任务 / 鸣潮 / 异环 / 二重螺旋 / 运行报告 / 日志 / 设置。「计划任务」页管理启动时间和任务卡片；鸣潮、二重螺旋用「每日任务 / 周常任务」分段；异环用「每日任务 / 周常任务 / 羁遇赠礼 / 角色中心」分段。每日任务分段是流程卡片（步骤徽章流水线）+ 状态与流程日志；周常任务分段是左侧任务列表 + 右侧设置与日志；角色循环作为战斗能力内置，不提供单独配置页。「运行报告」页查看历史报告，「日志」页集中筛选和导出日志，「设置」页配置快捷键、后台、环境自检和配置备份。
- **快捷键与自动模式**：全局快捷键默认 F9 切换启动 / 停止、F10 仅停止。切换键按当前页面决定启动哪个任务，运行中则停止全部脚本；在「设置」或「计划任务」页触发时，使用最近打开的鸣潮 / 异环 / 二重螺旋页面。新增页面或任务入口时必须接入 `GardenWindow._hotkey_toggle`。自动模式（`--auto`）下不要弹出阻塞式对话框，失败写入日志并退出。

## 游戏模块

- `garden_pilot/games.py` 定义 `GameProfile`：进程名、窗口标题提示、窗口类、基准分辨率、默认输入方式。新增游戏先加档案。
- 游戏专属代码统一使用短前缀：鸣潮 `WW`、异环 `NTE`、二重螺旋 `DNA`。模块类、页面类和专属线程使用同名前缀，例如 `WwModule`、`NteWeeklyPage`、`DnaDailyPage`、`WwEngineWorker`；共享基类与通用组件不加游戏前缀。模块和任务文件的首行说明统一写成「游戏中文名（前缀）· 职责」。
- `TaskSpec.game` 决定任务归属；每个游戏板块只显示本模块的任务卡片，运行队列会按模块自动找窗口。
- 共享界面组件：`garden_pilot/ui_common.py`（`TaskCard`、`TaskBoard`、`WeeklyTaskRow`、`WeeklyTasksPage`，以及 `setting_row`、`option_row`、`status_color`、`frame_to_pixmap`）、`garden_pilot/ui_theme.py`（配色与 `page_qss`）、`garden_pilot/ui_flow.py`（`StepRow`、`StepBadge`、`StatusDot`、`status_tone`）、`garden_pilot/ui_icons.py`（徽章图标）。共享设置行、选项行、状态配色与帧转换统一复用 `ui_common.py`，不要在页面里重复实现。
- **鸣潮**：页面、设置、运行控制与桥接在 `garden_pilot/ww/`，引擎在 `garden_pilot/ww/engine/`；细节见 `docs/ww-module.md`。
- **异环**：界面在 `garden_pilot/nte/ui/`（`NtePage`、每日 / 周常 / 赠礼 / 角色中心页面与 `NteConfigPageMixin`），启动器后台线程与运行辅助在 `garden_pilot/nte/runtime.py`；`garden_pilot/nte/character_center_ui.py` 保留为角色中心兼容入口。异环-钓鱼、异环-排球之星和异环-排球清活力直接调度 `garden_pilot/nte/combat_vendor/nte_combat/tasks/` 下的完整原版任务，模板在 `garden_pilot/nte/combat_assets/templates/`；不要用简化循环替代，引擎不可用时明确报错。细节见 `docs/nte-module.md`。
- **二重螺旋**：界面在 `garden_pilot/dna/ui/`（`DnaPage`、`DnaDailyRunPage`、每日选项与设置页）；选项行、状态配色与帧转换复用 `ui_common.py` 的 `option_row`、`status_color`、`frame_to_pixmap`。细节见 `docs/dna-module.md`、`docs/dna-daily-requirements.md`、`docs/nte-volleyball-energy.md`。

## 打包约定

- 不要主动打包 exe 或运行 PyInstaller；只有用户明确要求时才打包。

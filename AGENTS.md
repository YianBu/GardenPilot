# GardenPilot 开发约定

## 工程结构

- 源码入口是 garden_app.py，周常乐园命令行入口是 run_garden.py。
- 新游戏模块放在 garden_pilot/modules/<game>.py，任务规格由模块的 task_specs() 提供；garden_pilot/tasks/registry.py 只保留 TaskSpec、计划名称和兼容入口。
- 新任务放进对应游戏模块或 garden_pilot/tasks/，并在模块的 task_specs() 或注册表兼容入口中登记。
- 任务应继承 PilotTask，实现 run()，通过 stop_requested 响应停止，并使用基类的 OCR、点击、等待辅助方法。
- 鸣潮每日任务的登录、月卡、体力副本、声骸和战斗循环由 garden_pilot/ww/engine 提供，页面、设置、运行控制和引擎桥接位于 garden_pilot/ww/；garden_pilot/daily_bridge.py 保留为兼容转发入口。gpcore 与 pyappify 共享运行时位于 garden_pilot/runtime/，供鸣潮/异环/二重螺旋引擎共用。其他游戏的引擎与任务放在 garden_pilot/<game>/，通过 modules/<game>.py 暴露。共享截图、输入、OCR、日志、计划和报告继续复用基础模块，不要在界面层重复实现战斗逻辑。
- 计划定义保存在 garden_pilot/plans.py（config/schedule_plans.json），统一由 GardenPilot 按启动时间触发；隐藏的「计划唤醒」Windows 任务只负责把后台程序拉起到托盘，不保存任务列表；旧 Windows 触发器在唤醒任务创建成功后停用，界面不再提供 Windows 触发时间。
- 每日计划放「鸣潮每日」「异环每日」「二重螺旋每日」；每周计划放「鸣潮-周常乐园」「异环-排球之星」「异环-排球清活力」「异环-钓鱼」「二重螺旋-迷津」。计划固定分为「客户端行」和「云游戏行」两行：鸣潮/异环卡片在客户端行，二重螺旋卡片在云游戏行；添加时按游戏自动入行，同一条行内同一游戏的卡片必须相邻，添加或拖动后自动归组，行内卡片顺序就是该行执行顺序。两行都有任务时在启动时间同时开始、各自行内串行，只有一行时只运行该行；每行各自管理游戏会话、报告和关闭逻辑，行内切换不同客户端游戏仍须等待前一款游戏完全退出，停止全部必须同时停止两行。客户端行与云游戏行并行只在同一计划内生效，独立计划仍共用运行锁排队。同一游戏的卡片共用一次游戏会话，行内前一张任务线程结束后继续下一张，不关闭游戏；每周计划的游戏组开始前按每日任务的方式拉起游戏并进入大世界，切换游戏或每周计划结束时关闭该游戏进程及启动器。修改计划卡片必须立刻写入计划文件，下一次调度以最新卡片为准。
- 全局快捷键统一在 garden_pilot/hotkeys.py 注册和持久化（config/hotkeys.json）；设置页只负责编辑，启动 / 停止仍走各页面原有入口。
- 运行环境自检在 garden_pilot/diagnostics.py；中央日志在 garden_app.py 的 LogsPage；配置备份在 garden_pilot/config_backup.py。新增日志写入点必须同时进入中央日志页。
- 计划完成通知受 app_settings.notify_on_finish 控制；每日刷新时间用 daily_reset_hour。不要恢复「全部任务完成后关机」。
- Server酱通知的统一实现在 garden_pilot/notifications.py，配置保存在 config/notifications.json；界面只负责编辑和显示结果，发送、URL 校验和测试走该模块，日志不得输出完整 API URL。
- 新游戏接入的通用流程、模块模板和验收清单见 docs/new-game-integration.md；新增游戏优先按该文档的 GameProfile + GameModule + TaskSpec 结构落地。

## 移植规则：清洗上游品牌

从其他自动化项目（尤其是 ok 系项目）移植功能时，必须同时完成品牌清洗再提交：

1. **代码标识**：新代码的模块名、类名、函数名、变量名、日志器、配置键、任务 key 不得包含 ok、okww、ok-script、ok_tasks、ok-ef 或 ok.* 命名空间；统一使用 garden_pilot、pilot、gp 等自有前缀。garden_pilot/ww/engine 与 garden_pilot/runtime 内部为兼容保留的旧名称不得泄漏到界面、日志、配置文件名或打包产品名。
2. **用户可见内容**：窗口标题、按钮、标签、提示、错误信息、托盘名、打包产品名、README、日志和截图文件名不得出现上游品牌；改用 GardenPilot、任务本身的中文名或中性描述（如“活动关卡”“每日任务”）。
3. **资源与文件**：新增目录、文件名、图标、模板前缀不得携带上游标识；不要复制上游 logo、图标或产品名。
4. **引擎边界**：共享运行时只保留一份，包含截图、输入、OCR、日志、计划、报告和诊断；每个游戏模块可以带自己的引擎，但必须隔离在 garden_pilot/<game>/ 并通过 modules/<game>.py 暴露，不要跨模块引用引擎内部类。不要复制第二份共享运行时、账号体系、更新器或遥测。
5. **法律例外**：第三方许可证原文（assets/THIRD_PARTY_LICENSE.txt）必须保留，其中的版权声明与项目名不得删改。这是唯一允许出现上游名称的位置。
6. **提交前自检**（在仓库根目录执行，输出应为空）：

       rg -n -i "\bok(w|-|_|\.)|ok-script|ok_tasks|okww|ok-ef" . --glob "!**/garden_pilot/ww/engine/**" --glob "!**/garden_pilot/runtime/**" --glob "!**/THIRD_PARTY_LICENSE.txt" --glob "!build/**" --glob "!dist/**" --glob "!**/.venv/**" --glob "!**/__pycache__/**"
       rg -n -i "ok-ww|ok-script|OK-WW|ok-wuthering" garden_pilot/ww/engine garden_pilot/runtime --glob "!**/assets/**" --glob "!**/__pycache__/**"

   同时确认：

       python -m compileall -q garden_pilot garden_app.py run_garden.py
       QT_QPA_PLATFORM=offscreen python -c "import garden_app"

7. **任务完整性**：新增或移植的任务必须出现在对应游戏板块的任务列表中（或每日任务配置中），能被「计划任务」调度，并在 TaskSpec 中写清名称、说明、分组、所需能力（OCR、前台输入等）。
8. **梦魇巢穴**：该任务已从每日任务和培养目标中移除，不要恢复；4C 声骸的 Boss 传送属于独立功能。

## 界面约定

- 主题为海盐薄荷浅色配色：页面底 #edf9f8，侧栏 #e0f4f2，卡片 #ffffff，文字 #1b3635，边框 #c9e6e3；按钮与强调色使用中等深度的海蓝青 #3a97ad，悬停 #4aaec0，避免深海军蓝和高饱和霓虹色。状态色：运行中 #3a97ad、成功 #217a5c、失败 #b84a5a、停止 #a07a32。
- 模块提示文案使用完整中文短句；并列项用「；」，句末统一「。」。模块页副标题按「每日任务……；周常任务……」的句式描述，任务说明只写自动执行的动作和结果。
- 布局为左侧导航（计划任务 / 鸣潮 / 异环 / 二重螺旋 / 运行报告 / 日志 / 设置）。「计划任务」页管理启动时间和任务卡片；「鸣潮」和「二重螺旋」页用「每日任务 / 周常任务」分段；「异环」页用「每日任务 / 周常任务 / 羁遇赠礼 / 角色中心」分段；三个游戏页统一采用左侧任务列表、右侧设置与日志的布局。「运行报告」页查看历史报告；「日志」页集中筛选和导出日志；「设置」页配置快捷键、后台、环境自检和配置备份。
- 每日任务分段为设置表单 + 流程日志，角色循环作为战斗能力内置，不提供单独配置页。
- 全局快捷键默认 F9 切换启动 / 停止、F10 仅停止。切换键按当前页面决定启动哪个任务；运行中则停止全部脚本。在「设置」或「计划任务」页触发时，使用最近打开的鸣潮 / 异环 / 二重螺旋页面。新增页面或任务入口时必须接入 GardenWindow._hotkey_toggle。
- 自动模式（--auto）下不要弹出阻塞式对话框；失败写入日志并退出。
- 用户可见文案保持简体中文，状态色：运行中紫色、成功绿色、失败红色、停止琥珀色。

## 游戏模块

- `garden_pilot/games.py` 定义 `GameProfile`：进程名、窗口标题提示、窗口类、基准分辨率、默认输入方式。新增游戏先加档案。
- 游戏专属代码统一使用短前缀：鸣潮 `WW`、异环 `NTE`、二重螺旋 `DNA`。模块类、页面类和专属线程使用同名前缀，例如 `WwModule`、`NteWeeklyPage`、`DnaDailyPage`、`WwEngineWorker`；共享基类与通用组件不加游戏前缀。模块和任务文件的首行说明统一写成「游戏中文名（前缀）· 职责」。
- `TaskSpec.game` 决定任务归属；每个游戏板块只显示本模块的任务卡片，运行队列会按模块自动找窗口。
- 异环任务在 `garden_pilot/nte/`，模板在 `assets/templates/nte/`，可调参数在 `config/nte.json`。
- 鸣潮页面、设置、运行控制和桥接在 `garden_pilot/ww/`，引擎在 `garden_pilot/ww/engine/`；共享 `gpcore` / `pyappify` 运行时在 `garden_pilot/runtime/`，共享 Qt 任务组件在 `garden_pilot/ui_common.py`。
- 异环界面在 `garden_pilot/nte/ui/`（`NtePage`、每日/周常/赠礼/角色中心页面与 `NteConfigPageMixin`），启动器后台线程与运行辅助在 `garden_pilot/nte/runtime.py`；`garden_pilot/nte/character_center_ui.py` 保留为角色中心兼容入口。共享设置行与帧转换统一使用 `garden_pilot/ui_common.py` 的 `setting_row`、`frame_to_pixmap`。
- 二重螺旋界面在 `garden_pilot/dna/ui/`（`DnaPage`、`DnaDailyRunPage`、每日选项与设置页），引擎、任务、设置与运行控制在 `garden_pilot/dna/`；选项行、状态配色与帧转换复用 `garden_pilot/ui_common.py` 的 `option_row`、`status_color`、`frame_to_pixmap`。
- 异环-钓鱼、异环-排球之星和异环-排球清活力直接调度 `garden_pilot/nte/combat_vendor/nte_combat/tasks/` 下的完整原版任务，模板在 `garden_pilot/nte/combat_assets/templates/`；不要用简化循环替代，引擎不可用时明确报错。
- 新增任务时同步 `tasks/registry.py` 的 `TASK_SPECS`，并在 `selftest.py` 加离线校验。


## 打包约定

- 不要主动打包 exe 或运行 PyInstaller；只有用户明确要求时才打包。


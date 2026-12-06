# GardenPilot 开发约定

## 工程结构

- 源码入口是 garden_app.py，周常乐园命令行入口是 run_garden.py。
- 新任务放进 garden_pilot/tasks/，并在 garden_pilot/tasks/registry.py 的 TASK_SPECS 注册。
- 任务应继承 PilotTask，实现 run()，通过 stop_requested 响应停止，并使用基类的 OCR、点击、等待辅助方法。
- 每日任务的登录、月卡、体力副本、声骸和战斗循环由 garden_pilot/engine 提供，GardenPilot 通过 garden_pilot/daily_bridge.py 调用；不要在界面层重复实现战斗逻辑。
- 计划定义保存在 garden_pilot/plans.py（config/schedule_plans.json），统一由 GardenPilot 按启动时间触发；旧 Windows 触发器会被停用，界面不再提供 Windows 触发时间。
- 每日计划只放「鸣潮每日」「异环每日」；每周计划放「鸣潮周常乐园」「排球之星」「自动钓鱼」。任务小卡片的顺序就是执行顺序，前一张结束并关闭对应游戏后再执行下一张。
- 全局快捷键统一在 garden_pilot/hotkeys.py 注册和持久化（config/hotkeys.json）；设置页只负责编辑，启动 / 停止仍走各页面原有入口。
- 运行环境自检在 garden_pilot/diagnostics.py；中央日志在 garden_app.py 的 LogsPage；配置备份在 garden_pilot/config_backup.py。新增日志写入点必须同时进入中央日志页。
- 计划完成通知受 app_settings.notify_on_finish 控制；每日刷新时间用 daily_reset_hour。不要恢复「全部任务完成后关机」。

## 移植规则：清洗上游品牌

从其他自动化项目（尤其是 ok 系项目）移植功能时，必须同时完成品牌清洗再提交：

1. **代码标识**：新代码的模块名、类名、函数名、变量名、日志器、配置键、任务 key 不得包含 ok、okww、ok-script、ok_tasks、ok-ef 或 ok.* 命名空间；统一使用 garden_pilot、pilot、gp 等自有前缀。garden_pilot/engine 内部为兼容保留的旧名称不得泄漏到界面、日志、配置文件名或打包产品名。
2. **用户可见内容**：窗口标题、按钮、标签、提示、错误信息、托盘名、打包产品名、README、日志和截图文件名不得出现上游品牌；改用 GardenPilot、任务本身的中文名或中性描述（如“活动关卡”“每日任务”）。
3. **资源与文件**：新增目录、文件名、图标、模板前缀不得携带上游标识；不要复制上游 logo、图标或产品名。
4. **引擎边界**：每日任务只使用 garden_pilot/engine 这一份移植引擎，入口包名为 gpcore；不要复制第二份上游运行时、账号体系、更新器或遥测。新增任务优先扩展该引擎，界面层只做配置与日志。
5. **法律例外**：第三方许可证原文（assets/THIRD_PARTY_LICENSE.txt）必须保留，其中的版权声明与项目名不得删改。这是唯一允许出现上游名称的位置。
6. **提交前自检**（在仓库根目录执行，输出应为空）：

       rg -n -i "\bok(w|-|_|\.)|ok-script|ok_tasks|okww|ok-ef" . --glob "!**/garden_pilot/engine/**" --glob "!**/THIRD_PARTY_LICENSE.txt" --glob "!build/**" --glob "!dist/**" --glob "!**/.venv/**" --glob "!**/__pycache__/**"
       rg -n -i "ok-ww|ok-script|OK-WW|ok-wuthering" garden_pilot/engine --glob "!assets/**" --glob "!**/__pycache__/**"

   同时确认：

       python -m compileall -q garden_pilot garden_app.py run_garden.py
       QT_QPA_PLATFORM=offscreen python -c "import garden_app"

7. **任务完整性**：新增或移植的任务必须出现在对应游戏板块的任务列表中（或每日任务配置中），能被「计划任务」调度，并在 TaskSpec 中写清名称、说明、分组、所需能力（OCR、前台输入等）。
8. **梦魇巢穴**：该任务已从每日任务和培养目标中移除，不要恢复；4C 声骸的 Boss 传送属于独立功能。

## 界面约定

- 主题为海盐薄荷浅色配色：页面底 #edf9f8，侧栏 #e0f4f2，卡片 #ffffff，文字 #1b3635，边框 #c9e6e3；按钮与强调色使用中等深度的海蓝青 #3a97ad，悬停 #4aaec0，避免深海军蓝和高饱和霓虹色。状态色：运行中 #3a97ad、成功 #217a5c、失败 #b84a5a、停止 #a07a32。
- 布局为左侧导航（计划任务 / 鸣潮 / 异环 / 运行报告 / 日志 / 设置）。「计划任务」页管理启动时间和任务卡片；「鸣潮」页用「每日任务 / 其他任务」分段，分别放每日任务设置表单和带有鸣潮标签的任务卡片；「异环」页直接放带有异环标签的任务卡片；「运行报告」页查看历史报告；「日志」页集中筛选和导出日志；「设置」页配置快捷键、后台、环境自检和配置备份。
- 每日任务分段为设置表单 + 流程日志，角色循环作为战斗能力内置，不提供单独配置页。
- 全局快捷键默认 F9 切换启动 / 停止、F10 仅停止。切换键按当前页面决定启动哪个任务；运行中则停止全部脚本。在「设置」或「计划任务」页触发时，使用最近打开的鸣潮 / 异环页面。新增页面或任务入口时必须接入 GardenWindow._hotkey_toggle。
- 自动模式（--auto）下不要弹出阻塞式对话框；失败写入日志并退出。
- 用户可见文案保持简体中文，状态色：运行中紫色、成功绿色、失败红色、停止琥珀色。

## 游戏模块

- `garden_pilot/games.py` 定义 `GameProfile`：进程名、窗口标题提示、窗口类、基准分辨率、默认输入方式。新增游戏先加档案。
- `TaskSpec.game` 决定任务归属；鸣潮和异环板块各自只显示本模块的任务卡片，运行队列会按模块自动找窗口。
- 异环任务在 `garden_pilot/nte/`，模板在 `assets/templates/nte/`，可调参数在 `config/nte.json`。
- 异环自动钓鱼和排球之星直接调度 `garden_pilot/nte/combat_vendor/nte_combat/tasks/` 下的完整原版任务，模板在 `garden_pilot/nte/combat_assets/templates/`；不要用简化循环替代，引擎不可用时明确报错。
- 新增任务时同步 `tasks/registry.py` 的 `TASK_SPECS`，并在 `selftest.py` 加离线校验。


## 打包约定

- 不要主动打包 exe 或运行 PyInstaller；只有用户明确要求时才打包。


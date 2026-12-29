# 蓝色星原（AP）模块

蓝色星原（`ap`）板块把上游开源脚本项目（基于脚本框架的蓝色星原自动化）的一键日常能力接入 GardenPilot：
每日任务为**家园每日、委托每日、每日收菜、一键家园订单**，周常任务暂未接入。
上游完整源码与素材放在 `garden_pilot/ap/vendor/`（兼容区），由共享 `gpcore` 运行时无窗口执行。

## 模块结构

| 路径 | 职责 |
| --- | --- |
| `garden_pilot/modules/ap.py` | `ApModule`：任务规格、计划模块、页面与打包声明 |
| `garden_pilot/ap/engine_config.py` | 无头 `gpcore` 配置、上游任务目录（`TASK_CLASSES`）、配置注入 |
| `garden_pilot/ap/runtime.py` | 设置 → 上游任务配置键映射，调用 `vendor_engine.run_headless_task` |
| `garden_pilot/ap/tasks.py` | `ApEngineTask` 及 5 个任务包装（`ap_daily` 与 4 个子任务） |
| `garden_pilot/ap/settings.py` | `config/ap.json` 读写与校验 |
| `garden_pilot/ap/ui/` | `ApPage` 分段页：每日任务运行台、周常任务占位、家园大模块页 |
| `garden_pilot/ap/vendor/ap_engine/` | 上游源码（导入重命名为 `gpcore.*` / `ap_engine.*`） |
| `garden_pilot/ap/vendor/assets/` | 上游模板、家园数据、语言与 OCR 修正数据 |
| `garden_pilot/ap/vendor/_shims/` | 缺失可选依赖的回退实现（`json5` / `opencc` / `pyautogui`） |

`garden_pilot/vendor_engine.py` 为 AP / SP 共用：创建无头 `GPCore` 会话、转发引擎日志、
停止与超时看门狗、读取任务错误与 `info` 进度。

## 任务

| key | 名称 | 分组 | 说明 |
| --- | --- | --- | --- |
| `ap_daily` | 蓝色星原每日 | 每日任务 | 一键日常核心：执行勾选的委托每日（上游 `DailyTask`）；完成后按 `extra_tasks` 展开家园每日 / 每日收菜 / 一键家园订单作为附加任务依次运行（`daily_expansion`，与异环附加任务同机制） |
| `ap_home_daily` | 家园每日 | 每日任务 | 收菜；按设置自动买种子 / 自动添加种子 / 闪亮奇珍。不进入孵化界面（自动孵化 / 自动孵蛋不执行） |
| `ap_commission_daily` | 委托每日 | 每日任务 | 消耗体力刷选定委托，按倍率领取；可切换游戏内自动战斗。每日页按上游四类（基础材料 / 首领挑战 / 武备获取 / 活动委托）拆成互斥的委托类型复选框，勾选后在该类的委托关卡中单选一个；都不勾选时不执行委托每日 |
| `ap_claim_daily` | 每日收菜 | 每日任务 | 邮件、每日惊喜盒子、日常/周常活跃、大月卡 |
| `ap_home_order` | 一键家园订单 | 每日任务 | 提交可交付订单，缺料加入家园终端。数量条 OCR 丢失斜杠（如把 `0/60` 读成 `0160`）时会按候选切分并结合订单总数与图标核对，不再直接报错 |

### 输入方式与后台点击

鼠标点击与滚轮默认不激活窗口、不抢前台，走异环 `NTEInteraction.click` 那套「先移动、再点击」的防拖拽流程（`GameInteraction.use_cursor_placement = True`）：`try_activate` 只投递 `WM_ACTIVATE`，然后把系统光标移到落点 `CLICK_SETTLE = 0.035` 秒 → 落点补 `WM_MOUSEMOVE` → 按下/抬起同坐标、期间光标不动 → 抬起后等 `CLICK_RESTORE_DELAY = 0.1` 秒再 `_restore_cursor` 恢复原位（`keep_cursor=True` 不保存/不恢复）；滚轮同样先停靠光标再投递 `WM_MOUSEWHEEL`。蓝色星原的 Unity 界面只在系统光标真正位于窗口内时才响应投递的鼠标消息：2026-12-24 19:54 实测 `use_cursor_placement = False`（纯窗口消息、不移光标）点击活动列表「祖灵战歌」18 次全部无效，因此默认必须移动光标；纯消息分支仅保留作对照。拖拽移动时同步移动系统光标。键盘输入仍由 `pynput` 发送，只有真正发键时才把游戏窗口切到前台。游戏启动与登录点击仍会按需置前。

发键前需要把游戏窗口置前（`ap_engine/interaction/mouse.py::ensure_foreground`）：被系统前台锁或用户正在操作其它窗口挡住时，会在 3 秒内轮换「直接 `SetForegroundWindow` / Alt 键重试 / `AttachThreadInput` 附加输入线程后置前」重试，仍失败才抛 `InputFocusError` 并写入警告日志。委托每日战斗循环遇到 `InputFocusError`（前台暂时被占）时不再终止整个委托，而是下一帧重试。

`ap_daily` 是计划模块（`蓝色星原每日`），每日入口展开的子任务 key 由
`AP_DAILY_KEYS` 声明并在报告/通知里归并为「蓝色星原每日」。
每日页编辑区的「每日任务后运行的附加任务」复选框（`extra_checks`）对应 `extra_tasks`：
勾选的家园每日 / 每日收菜 / 一键家园订单在委托每日完成后作为独立任务执行，
计划任务通过 `daily_expansion("ap_daily")` 自动附带；运行台执行流程按「委托每日 → 附加任务」顺序推进。

## 自动启动并进入游戏

AP 从冷启动接入每日任务：`ApModule.launchable_without_window = True` 且
`launch_checks_existing_window = True`（窗口已在运行时也先做一次更新/登录检查），由
`ApLaunchExecutor`（`ap/runtime.py`）在后台线程执行 `ap/launcher.py` 的 `launch_ap()`：

1. `game_paths.find_ap_game_exe()` 定位游戏本体：优先 `config/game_paths.json` 的 `ap`，
   其次桌面快捷方式「蓝色星原：旅谣.lnk」，最后扫描各盘 `AzurPromilia/AzurPromilia_Game/AzurPromilia.exe`；
2. 与上游 ok-ap 相同，用 `os.startfile(AzurPromilia.exe, "open", "-start=azurpromilia_launcher", ...)`
   直接启动游戏本体（不打开官网 Electron 启动器）；
3. 等待游戏窗口（冷启动约 40–60 秒）；启动阶段会检查游戏内资源更新提示
   （`confirm_button_1920x1080_1161_659.png` 确认按钮模板 + 正文区域 OCR 命中上游
   `lang/login.json` 的 `resource_update` 多语言文案，如「需要更新 516.00M 的游戏资源」），
   命中后点击「确定」并给更新留出最长 30 分钟等待（期间仍可停止），游戏更新重启/出现重启提示时继续确认；
4. 用内置模板 `login_setting_1920x1080_1825_466.png`
   识别「开始旅程」标题界面，置前窗口后点击底部空白区 `(0.500, 0.892)`；
5. 在右上角用 `char_button_1920x1080_1842_32.png` 识别角色按钮，彩色未通过时用灰度复核，两者阈值均为 0.80。
   登录后直接落在家园也可完成启动检查，无需先按 H 离开家园。
   GardenPilot 随即启动任务线程接上每日任务第一步（`开始任务: 委托每日`）。
   截图参考鸣潮启动器 `ww/launcher_start.py::_frame` 的做法：每一轮用一次性截图会话现抓一帧
   （`_grab_frame`：WGC 建会话来抓一帧后立刻关闭，拿不到有效画面/全黑帧时换 PrintWindow 再抓），
   不长期持有同一个 WGC 会话；点击「开始旅程」后超过 10 秒仍认不出主界面时会再用 PrintWindow
   画面兜底确认一次；等待日志附带「主界面匹配 0.xx」分数，超过 20 秒仍未认出会在 `logs/`
   保存一张 `ap_launcher_wait_*.jpg` 诊断截图。

游戏窗口已在运行时同样走上述检查：停在更新提示或「开始旅程」会处理更新/点击进入；
已在主界面立即返回；停在其它无法识别的界面时短暂观察约 8 秒后按原逻辑跳过启动，交给任务处理。

启动日志写入 `logs/ap_launcher.log`。游戏本体以管理员权限运行，自动启动与点击需要以管理员身份运行 GardenPilot。

## 家园大模块页

侧栏「蓝色星原」页签为「每日任务 / 周常任务 / 家园」。**家园**页对应上游大模块，
可直接运行「家园每日」与「一键家园订单」：

- 家园每日先收菜，可另外启用自动买种子、自动添加种子、按产物比例调整耕作小屋和闪亮奇珍。不会自动孵蛋或出售物品。
- 自动买种子只购买勾选的种类。可选填库存门槛，合计耕作小屋和背包库存，低于门槛才购买。**一次仍会买满当日余量**。门槛为 0 时沿用原来的限购方式。
- 按比例调整会暂时代替自动添加，可能取出和放入种子。每种作物的现有产量除以设置的比例，数值低的优先。比例为 0 的作物不参与，全部为 0 时跳过。关闭后恢复原先的自动添加选择。「恢复默认」按钮把各作物比例还原为预设值。
- 一键家园订单先收取上一批产物并提交现货，缺料时只安排当下能开工的制作，下次再收取。普通订单和元素石炉转换沿用各自开关。
- 特殊订单按完整标题识别，第一项为「烟花工坊大采购」。按钮显示「材料不足」时刷新，核对剩余次数后重扫看板，出现「提交订单」就交并复核剩余订单数。

### 生产计划和旧账本

一键家园订单使用离线配方表与 SciPy 求解器。程序先核对库存，再按本次看板替换订单计划。开启自动制作时，每次最多确认一批开工，随后退出。关闭自动制作时仍可提交已有材料的订单。要只查看看板，请使用测试页的订单预览。

新计划按当前账号保存在家园数据目录的 `production_accounts.json`。原有 `terminal.json` 有未完成任务或启用的补货规则时，继续使用原流程。新旧账本都有待办时暂停，请先核对游戏内的生产槽。看板识别不全或选单超时时，保留已有计划。若开工回执不明，当天阻止重复开工。

## 配置（config/ap.json）

| 键 | 默认 | 说明 |
| --- | --- | --- |
| `daily_tasks` | `ap_commission_daily` | 核心一键日常执行的子任务 key（目前只有委托每日；委托类型全不选时为空） |
| `extra_tasks` | 家园每日、每日收菜、一键家园订单 | 每日任务完成后作为独立任务依次执行的附加任务 key（顺序按 `EXTRA_TASK_KEYS`）；旧版只有 `daily_tasks` 的配置读取时会自动把其中附加任务迁入此字段 |
| `home_auto_buy_seeds` | false | 自动买种子开关 |
| `home_seeds` | `[]` | 勾选的每日限购种子名 |
| `home_seed_threshold` | 0 | 种子库存门槛，0 表示不限 |
| `home_auto_add_seeds` | false | 自动添加种子 |
| `home_adjust_farm` | false | 按产物比例调整耕作小屋 |
| `home_crop_ratios` | 预设比例 | 作物名到 0 至 99999 整数的映射 |
| `home_shiny_treasure` | false | 闪亮奇珍 |
| `commission_target` | 银光闪闪 | 委托每日目标；所属分类决定每日页勾选哪个委托类型，分类由 `COMMISSION_GROUPS` 按上游定义 |
| `commission_in_game_auto` | false | 使用游戏内自动战斗 |
| `order_submit_normal` | false | 提交普通订单 |
| `order_use_kiln` | false | 使用元素石炉转换 |
| `order_auto_craft` | true | 自动开始制作并提交 |

引擎运行数据在 `config/ap/engine/`（配置、user_data、缓存、截图），日志在
`logs/ap_engine.log` 与 `logs/ap_engine_error.log`。

## 引擎与素材

- 上游项目 v0.11.7（AGPL-3.0，见 `ap/vendor/LICENSE` 与 `NOTICE.md`），源码已重命名为
  `ap_engine`，Windows 子会话相关模块以禁用桩替代（GardenPilot 不实现子会话）。
- 战斗与委托按上游原版逻辑执行（脚本战斗 + 可选游戏内自动战斗）。
- 上游的独立触发任务「自动战斗」（`tasks/trigger/auto_combat_task.py`，常驻检测战斗并自动打，可选闪避/弹反）未接入 GardenPilot（无头配置 `trigger_tasks` 为空）；委托每日的脚本战斗复用同一套 `Combat` 角色循环，「使用游戏内自动战斗」则切换为游戏内 F1 托管。
- 素材根目录固定为 `garden_pilot/ap/vendor/assets`，不从其他游戏引擎回退。
- 打包声明：`ApModule.bundle_dirs()` 收集 `ap/vendor` 到 `garden_pilot/ap/vendor`。
- 关闭会话时 `session.close_game_session()` 除 `AzurPromilia.exe` 外还会结束安装目录下的官网启动器 `launcher.exe`（含 Electron 子进程）。

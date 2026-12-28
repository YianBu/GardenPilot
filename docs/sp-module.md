# 白银之城（SP）模块

空闲行程和精力按画面上的「余额/上限」整体读取，允许补给后暂时超过自然上限。结算前后上限不一致时停止核验，保留待核记录。读取到更高上限不会增加配置中的共享预算或体力药用量，咖啡自动领取仍以每轮 75 次为限。

白银之城（`sp`）板块把上游开源脚本项目（ok-sp，基于脚本框架的白银之城自动化）的一键日常、
希尔伯特旅馆与咖啡工坊接入 GardenPilot：
每日任务以**体力刷本为主任务优先执行**：先跑**重案回顾（每周最多 3 次，每次 60 精力）**，
再跑**培养目标 / 所选分类副本**；之后是城市地产、邮件、城中漫游/足迹、侦探行令等
**每日任务后运行的附加任务**，随后领取主菜单的**声望奖励 / 成就奖励**（每日免费奖励，可单独关闭）；
周常任务为**咖啡工坊、希尔伯特旅馆**。
上游完整源码与素材放在 `garden_pilot/sp/vendor/`（兼容区，当前基线 ok-sp v0.0.39 + 3 个提交，2026-12-27），
由共享 `gpcore` 运行时无窗口执行。

## 模块结构

| 路径 | 职责 |
| --- | --- |
| `garden_pilot/modules/sp.py` | `SpModule`：任务规格、计划模块、页面与打包声明 |
| `garden_pilot/sp/engine_config.py` | 无头 `gpcore` 配置、上游任务目录（`TASK_CLASSES`）与配置注入 |
| `garden_pilot/sp/runtime.py` | 设置 → 一键日常 / 咖啡工坊 / 旅馆 / 重案回顾配置键映射、窗口绑定、结果判定 |
| `garden_pilot/sp/tasks.py` | `SpEngineTask` 及 11 个任务包装（每日入口、5 个模块、2 个免费奖励、2 个周常、重案回顾） |
| `garden_pilot/sp/settings.py` | `config/sp.json` 读写、迁移与 `daily_actions` 每日主任务分派 |
| `garden_pilot/sp/ui/` | `SpPage` 分段页：每日任务运行台、周常任务页（含旅馆设置面板） |
| `garden_pilot/sp/vendor/sp_engine/` | 上游源码（导入重命名为 `gpcore.*` / `sp_engine.*`） |
| `garden_pilot/sp/vendor/assets/` | 上游 `features.json`、模板（380 张）、角色素材与 `models/yolox_nano.onnx` |
| `garden_pilot/sp/vendor/licenses/` | 上游随附的第三方许可证 |

## 任务

| key | 名称 | 分组 | 说明 |
| --- | --- | --- | --- |
| `sp_daily` | 白银之城每日 | 每日任务 | 每日主任务：重案回顾（每周最多 3 次，本周做完即跳过）→ 培养目标 / 选定分类副本；之后按勾选执行附加任务、免费奖励与到期周常；固定不保存执行报告 |
| `sp_training` | 历练 | 每日任务 | 体力刷本：按培养目标列表优先选副本，没有时回退所选分类与副本；自动战斗，按实时精力自动消耗领奖，不使用稳定剂 |
| `sp_weekly_review` | 白银之城-重案回顾（每周） | 每日任务 | 重案回顾（每周最多 3 次、每次 60 精力，两个周本共用次数）：勾了培养目标且其列表里有重案回顾行时优先打该行副本，否则打所选副本；阶段固定最高已解锁；3 次结算（或读到 0/3）后写本周完成标记，之后每日跳过 |
| `sp_estate` | 城市地产 | 每日任务 | 附加任务：城中动向 → 地产，按核验流程领取普通收益（清零后的自然回升按上游 `#404` 连续两帧核验） |
| `sp_mail` | 邮件 | 每日任务 | 附加任务：仅在「领取全部」核验通过后领取一次 |
| `sp_roam` | 城中漫游/足迹 | 每日任务 | 附加任务：读取任务行与足迹档位，领取已完成项目与礼盒 |
| `sp_detective` | 侦探行令 | 每日任务 | 附加任务：纪事 → 行录，按核验条件一键收取；周经验达上限后跳过纪事照常领行录 |
| `sp_reputation` | 声望奖励 | 每日任务 | 每日免费奖励：主菜单 → 履迹，逐档领取可领的免费声望奖励 |
| `sp_achievement` | 成就奖励 | 每日任务 | 每日免费奖励：主菜单第二页 → 成就总览，点「全部领取」 |
| `sp_coffee` | 白银之城-咖啡工坊 | 周常任务 | 周一起随每日检查：按订单选料制作，按当前关实际标价（4/6/15/20 空闲行程）自动领取，直至剩余不足该关单笔消耗 |
| `sp_hotel` | 白银之城-旅馆 | 周常任务 | 希尔伯特旅馆（周常，`weekly_day=None`）：按所选层级、难度与选牌策略刷取并退房结算；`hotel_mode` 三档（关闭 / 周常 / 周常+日常）决定是否替代每日主任务 |

`sp_daily` 是计划模块（`白银之城每日`），`daily_actions` 按设置与本周状态给出今日展开顺序：
- 旅馆接管日（`hotel_mode` 为 `weekly` / `daily` 且 `hotel_state.hotel_takes_over` 为真）：主任务槽只有 `sp_hotel`，不排重案回顾/历练；
- 其它日子：`sp_weekly_review`（配置了要打且本周未完成）→ `sp_daily`（勾了培养目标或选了有效分类副本）→ 附加任务 → 每日免费奖励 → 到期咖啡工坊；
  旧版「旅馆每周随每日检查」只在旅馆未启用接管模式时追加在末尾。
- 「配置了要打重案回顾」以 `settings.weekly_review_configured(settings)` 为准：勾了重案回顾 **或** 勾了培养目标。
- 重案回顾完成标记写 `logs/weekly_<周一日期>_sp_weekly_review.done`（`weekly.py`，周一 05:00 换周）；
  只有 3 次核验结算或详情页读到 0/3 才写，精力不足提前结束/待核验都不写。任务声明 `weekly=True, weekly_day=None`：
  `is_weekly_task`/`mark_weekly_done` 可用，但不走周常日补跑、不自动写标记。
- 旅馆 `sp_hotel` 同样声明 `weekly=True, weekly_day=None`，材料进度由 `sp/hotel_state.py` 的周状态文件
  `logs/weekly_hotel_<周一日期>.json` 管理（字段 `week` / `progress` / `reached_on` / `review_day` / `updated_at` / `source`）。

上游 `DailyUnifiedTask` 的「保存执行报告」固定为关闭，不写入上游报告目录。
每日入口展开的子任务 key 由 `SP_DAILY_KEYS` 声明并在报告/通知里归并为「白银之城每日」。

## 页面

侧栏「白银之城」页签为「每日任务 / 周常任务」：

- **每日任务**：方向 A 运行台，展示步骤（重案回顾主任务排第一、历练第二，随后是勾选的附加任务、免费奖励与到期的咖啡工坊/旅馆）。
  编辑区包含：
  - 「每日主任务（体力刷本，优先执行）」，控件顺序：**培养目标** → **重案回顾（每周最多 3 次 · 副本下拉）** →
    **日常筹备 / 潜质探索 / 行装整顿 / 手法积累**（互斥四选一）→ **副本**下拉（对应所选分类）→
    另起一行 **仅显示当前危情等级所需材料**（默认打开，同步游戏内同名开关；未勾培养目标时灰显但保留勾选）。
    - 培养目标与重案回顾是独立复选：只勾培养目标时，培养目标列表里有重案回顾行也会先打对应的重案回顾本；
      列表没有重案回顾行才用重案回顾下拉所选本（没勾重案回顾就跳过重案回顾）。
    - 重案回顾阶段固定「最高已解锁」（界面隐藏）；一次只打一种本，把本周剩余次数（最多 3 次）打完。
    - 消耗精力领奖固定开启，引擎按「全部消耗」计划逐场读取实时精力：余额 ≥60 双倍、30～59 单倍、
      不足 30 停止；**不使用体力药/稳定剂**，不设预留精力。
  - 「每日任务后运行的附加任务」：城市地产、邮件、城中漫游/足迹、侦探行令；以及「完成后退出游戏并关闭启动器」。
  - 「每日免费奖励（随每日运行）」：声望奖励、成就奖励（默认都勾选）。
  - 「战斗方式（原版简化模式）」：左键长按普攻、右键格挡、Shift 闪避；一键日常总超时。
- **周常任务**：
  - 咖啡工坊设置：仅总超时；引擎按当前关实际标价（4/6/15/20）自动领取并核验到账，余额不足单笔消耗时退出。
  - 希尔伯特旅馆设置：旅馆模式（关闭 / 周常 / 周常+日常，默认关闭）、旅馆层级（辉煌岁月 / 窃语与秘辛 / 摩登时代）、
    难度（最低 / 难度 I～V / 最高 / 最高-X，选最高-X 时可设降低档数 1～4）、选牌策略（生存优先 / 输出优先 / 固定中间）、刷取次数（1～99）、
    自动点会员特权、领取旅馆免费奖励、自动领取宝箱奖励、四层速刷、
    旅馆自动选人、选人后自动登记、目标阵容（1~4 号位角色名，留空自动选人）、总超时。
    固定「单倍领取 / 双倍领取」选项已移除：住宿激励始终按弹窗实时精力自动选倍率（≥120 双倍 120、60～119 单倍 60、<60 放弃）。
    周常 / 周常+日常模式下固定：每天一轮完整旅馆、自动领取 5/12 与 12/12 住宿激励、领取每周报酬与积分兑换、关闭四层速刷、
    结束后退回大世界；界面上的刷取次数 / 免费奖励 / 宝箱领奖 / 四层速刷随之灰显。

## 配置（config/sp.json）

| 键 | 默认 | 说明 |
| --- | --- | --- |
| `schema_version` | 2 | 配置版本（旧版无此键时按 v1 迁移：`training_goal_only` 重置为默认打开，旧的「重案回顾」分类与周本次数迁移） |
| `daily_tasks` | `["sp_weekly_review"]` | 每日主任务 key（由开关推导写回：`sp_weekly_review` / `sp_training`） |
| `extra_tasks` | 城市地产、邮件、城中漫游/足迹 | 每日任务后运行的附加任务 key（`sp_estate` / `sp_mail` / `sp_roam` / `sp_detective`） |
| `claim_reputation` / `claim_achievement` | true / true | 每日免费奖励：邮件后领取声望奖励 / 成就奖励 |
| `auto_authorized` | true | 自动执行授权（上游默认开启） |
| `daily_timeout` | 600 | 一键日常总超时（秒） |
| `weekly_review_enabled` | true | 重案回顾（每日主任务）：是否勾选重案回顾 |
| `weekly_review_dungeon` | 永恒与瞬息 | 重案回顾副本下拉（永恒与瞬息 / 告别与焚毁）；培养目标列表有重案回顾行时优先用该行副本 |
| `weekly_review_timeout` | 600 | 重案回顾（每周）总超时（秒） |
| `training_target` | 不刷 | 历练分类（不刷 / 日常筹备 / 潜质探索 / 行装整顿 / 手法积累） |
| `training_dungeons` | `{}` | 各分类选中的副本（选定后自动按实时精力消耗领奖）；按培养目标时作为回退副本 |
| `training_by_goal` | false | 培养目标：读游戏内「培养目标」列表选副本（重案回顾行优先、其余选第一个可直达的普通本；没有可打的回退所选分类与副本，未选分类则本步结束）；不使用稳定剂 |
| `training_goal_only` | true | 读培养目标列表前把游戏内「仅显示当前危情等级所需材料」拨到与该设置一致（默认打开；旧版存的 false 不沿用） |
| `combat_hold_attack` | true | 左键长按普攻 |
| `combat_parry` | false | 右键格挡（时缓中央化解提示） |
| `combat_dodge` | true | Shift 闪避（时缓中央闪避提示） |
| `coffee_timeout` | 1800 | 咖啡工坊总超时（秒） |
| `hotel_mode` | off | 旅馆模式：`off` 关闭（只在周常页手动运行）/ `weekly` 周常（达标前替代每日主任务：不排重案回顾与历练，达标当天回大世界补跑常规历练）/ `daily` 周常+日常（达标后每天继续跑旅馆，达标次日为重案回顾日时不打旅馆）。旧 `hotel_weekly=true` 迁移为 `weekly` 后移除 |
| `hotel_level` / `hotel_difficulty` / `hotel_policy_mode` | 辉煌岁月 / 最低 / 生存优先 | 旅馆层级、难度与选牌策略 |
| `hotel_difficulty_offset` | 1 | 难度选「最高-X」时降低的档数（1～4） |
| `hotel_run_count` | 1 | 关闭模式下的连续刷取次数（1～99）；周常 / 周常+日常固定 1 轮 |
| `hotel_perks` / `hotel_free` | true / true | 每轮开打前自动点会员特权 / 退房后领取旅馆免费奖励（每周报酬与积分兑换；接管模式固定开启） |
| `hotel_claim_reward` | false | 关闭模式下自动领取住宿激励宝箱（按实时精力自动选单倍/双倍，消耗精力）；接管模式固定开启 |
| `hotel_four_floor` | false | 关闭模式下四层速刷（第四层精英房后结束本局）；接管模式固定关闭 |
| `hotel_auto_roster` / `hotel_auto_register` / `hotel_lineup` | false / true / `""` | 自动选人、选人后自动登记、目标阵容（1~4 号位角色名） |
| `hotel_timeout` | 1800 | 旅馆总超时（秒，60～5400） |

已移除的旧字段（读取时忽略）：`weekly_review_mode`、`weekly_review_eternal`、`weekly_review_farewell`、`weekly_review_stage`、
`hotel_reward_mult`、`hotel_weekly`（读取时 `hotel_weekly=true` 迁移为 `hotel_mode="weekly"`）。
引擎运行数据在 `config/sp/engine/`，日志在 `logs/sp_engine.log` 与
`logs/sp_engine_error.log`。

## 兼容区（重案回顾与培养目标）

- `sp_engine/daily_flow/modules/garden_weekly_review.py`（新）：`GardenWeeklyReviewModule` 在 `WeeklyReviewModule`
  之上实现「每周最多 3 次、一次只打一种本」：可选先读培养目标列表（有重案回顾行就改打该行副本，否则用下拉副本）；
  每场开打前读大世界右上角精力，不足 60 不再进入；详情页读到 0/3 或本次核验领取 3 场记为本周完成；
  结果写入 `task.info`：`重案回顾本周完成`、`重案回顾进度`、`重案回顾本次副本`。`WeeklyReviewTask.build_modules` 改为使用它。
- `sp_engine/daily_flow/modules/training_goal.py`：`Goal` 增加 `weekly` 字段（培养目标列表里的重案回顾行），
  新增 `prefer_weekly()`（只读列表、拨开关、退回大世界）。
- 一键日常历练由 `daily_training.py` 调用 `training_goal.Selection` 选本。只勾培养目标时传空清单，
  没有可打目标就核对返回并跳过。有手选副本才允许回退。切换目标前必须确认尚未入场、没有待核验记录并且已经退出。
- `daily_flow/reconnect.py` 识别网络重连提示，等待最多 60 秒。等待时间不计入任务时钟，
  恢复后重新取帧，已提交的领奖仍需核验。
- `sp/runtime.py`：`weekly_review_config` 以「次数消耗 + 所选副本 3 次 + 另一本 0 次 + 阶段最高已解锁 + 按培养目标选副本/仅显示当前危情等级所需材料」
  驱动引擎；`_weekly_review_outcome` 用进度文本作步骤证据；`run_sp_task` 在任务运行前发现本周已完成标记时直接返回成功（不启动引擎）。
- `sp_engine/tasks/WeeklyReviewTask.py`：`按培养目标选副本` / `仅显示当前危情等级所需材料` 补进 `task_settings.arrange` 的高级设置列表
  （原先未归类会让引擎初始化 onetime_tasks 直接抛 `设置项未归类`，导致所有 SP 任务无法启动）。

## 兼容区（希尔伯特旅馆的三档模式与兜底）

- `sp/hotel_state.py`（新）：周状态 `logs/weekly_hotel_<周一日期>.json` 与 `load_hotel_week_state()` / `record_result()` /
  `hotel_takes_over()` / `hotel_review_day()`。`reached_on` 仅在核验到功绩进度 ≥3000 **且**领完每周报酬后写入；
  `review_day = reached_on + 1 天`（配置了重案回顾且达标日非周日时）；`daily` 模式在重案回顾日（次日，重案回顾未完成前续日）不接管。
- `sp_engine/daily_flow/modules/hotel_door.py`：12/12 首领房左上角「进度」被大字「首领战斗」覆盖（OCR 读成「进关领战斗」），
  放宽房号解析——有旅馆层级 HUD 时接受无「进度」标签的 `N/12`（分母限 12，避免误认战斗计数），`counter()` 同步放宽，
  并在常规读数失败时整块放大 1.5 倍重读。
- `sp_engine/daily_flow/modules/hotel.py`：房号 OCR 漏读时凭当前房清晰的 `开启战斗` / `退房离店` F 提示继续；
  实在无法继续时走兜底 `bail()`：Esc →「保留进度」→ 回安全页 → `go_home` 回大世界，`task.info['旅馆兜底']` 记录
  `已保留进度并退回大世界` / `已退回大世界`；兜底也失败时写 `task.info['旅馆兜底失败']`，由 `runtime` 判定失败并关闭白银之城客户端。
  5/12 等中途房住宿激励精力不足：放弃 → Esc →「退出战斗」→ 确认 →「住宿中止」退出 → 回大世界；
  12/12 末房精力不足：直接放弃并照常退房结算（该房计入 `short_rooms`，本轮仍算完成）。总超时异常也会尝试保留进度兜底。
- `sp_engine/daily_flow/modules/hotel_reward.py`：`choose_multiple()` 按实时精力自动选倍率（≥120 双倍 120、60～119 单倍 60、<60 放弃），
  不再读取固定倍率配置；`detect_offer()` 返回 `Offer`（带倍率）或 `Short`（精力不足）。
- 每轮旅馆入场前，在主菜单、待办、旅馆大厅、登记或续订等页面连续两帧核对右上角精力。低于单次住宿激励所需的 60 点时跳过本轮并核实已回到大世界，继续后续日常，不补跑历练。读不清时在下一页重读，直到入场仍未确认则沿用领奖弹窗的实时核验。已在房内的任务不会因这项检查中断。
- 住宿激励寻路仅在首帧漏读时参考一秒内的宝箱方向，按 F 前仍须在新画面核对交互提示。寻找时限为 60 秒，看到标记后最多再留 20 秒靠近，单次寻路总时长不超过 80 秒。
- 积分兑换入口需同时确认大厅、红点和等级标记。入口识别失败时保留识别文字并尝试截图。已通关但免费奖励未确认时，日志会提示到大厅核对，重试每日任务会跳过已完成的旅馆。
- `sp_engine/daily_flow/modules/hotel_free.py`：读大厅左侧与每周报酬页的功绩进度写入 `task.info['旅馆功绩进度']`（`N/3000`），
  每周报酬结果写 `task.info['旅馆每周报酬']`（`已领取` / `已核验领完` / `无红点` 等），并导出 `WEEKLY_DONE_STATES`、`parse_weekly_progress()`。
- `sp_engine/daily_flow/modules/hotel_bail.py`（新）：`save_and_home()`（保留进度 → `HomeRun` 回大世界）、
  `quit_run()`（退出战斗 → 确认 → 住宿中止退出 → 安全页）、`go_home()`；都只点核验过的按钮，失败抛 `BailFailed`。
- `sp_engine/daily_flow/modules/hotel_progress.py`：`HotelRound` 新增 `short_rooms` / `aborted` / `resumed`；
  中途放弃（`aborted`）不算完成一轮，末房精力不足（`short_rooms`）仍算完成。
- `sp_engine/tasks/HotelTask.py`：新增配置键 `接管策略`（`关闭` / `周常` / `周常+日常`）、`每周报酬目标`（3000）、
  `本周已达标`、`完成后返回大世界`。接管模式每日一轮完整旅馆（关闭四层速刷、自动领奖、自动领每周报酬）；
  只有本次是从「保留进度」续订重打的，才会在完成后按策略再开一把新的（周常未达标再开一把；日常模式续打后再开一把新的）；
  达标日结束后由 `SpHotelTask` 当天补跑 `sp_daily`（`min_entry_energy=60`：入场页精力 0～59 直接跳过不进入战斗）。
- `sp_engine/daily_flow/modules/training_run.py`：新增 `MIN_ENTRY = 最低入场精力（0不用）`，入场页核对后低于该值时跳过本次历练并退回大世界。
- `sp/runtime.py`：`hotel_config()` 按三档输出配置（接管策略 / 目标 / 本周已达标 / 是否回大世界）；`_hotel_outcome()`
  判定完成、软兜底（失败但已安全返回，可继续后续任务）、硬兜底（`已安全返回=False` 并关闭白银之城客户端，其他游戏不受影响），
  维护本周状态，并在周常达标日或软兜底后设置 `旅馆需补跑历练` / `补跑历练最低精力`。
- `sp/tasks.py`：`SpHotelTask` 在旅馆结束后按 `旅馆需补跑历练` 调用 `run_sp_task("sp_daily", min_entry_energy=...)` 补跑历练，
  合并步骤结果与结果说明。

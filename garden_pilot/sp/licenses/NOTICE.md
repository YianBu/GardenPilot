# 第三方源码说明（白银之城内置引擎）

- `../engine/`、`../assets/` 来自上游开源项目 ok-sp（白银之城自动化，基于 ok-script；
  GardenPilot 引擎同步至上游 **v0.0.40 + 主线提交**，`1ca0b56`，2026-12-28 定向合入网络重连、
  一键日常按培养目标选副本、历练双倍/小窗结算与战斗识别修复；模板与素材本批无变更），
  许可证 GNU Affero General Public License v3.0，全文见本目录 `LICENSE`；
  其余第三方组件许可（含抽卡统计、YOLOX-Nano 模型与 ok-script）见本目录及 `THIRD_PARTY.md`。
- 为适配 GardenPilot 内置运行时，导入语句由上游 `ok.*` / `src.*` 重命名为 `gpcore.*` / `garden_pilot.sp.engine.*`，
  并对路径常量、窗口交互基类与配置入口做了最小修改；Windows 子会话相关模块未被启用。
- 同步范围：上游 `src/` 全量（含新增的希尔伯特旅馆 `hotel*.py`/`HotelTask`、自动重案回顾
  `weekly_review*.py`/`WeeklyReviewTask`、声望与成就奖励 `menu_rewards.py`、模式切换弹窗
  `mode_prompt.py`、月卡弹窗 `monthly_card.py`、历练消耗计划 `consumption_plan.py`、转视角校准
  `turn_rate.py`、战后寻宝 `training_reward_walk.py`/`marker_walk.py`、`key_vision.py`/`menu.py` 等），
  以及上游 `assets/`（当前 380 张模板、角色图片、`models/yolox_nano.onnx` 与 `templates.sha256`）。
- GardenPilot 兼容区修改：
  - 路径：`_paths.py` 统一提供 `assets/` 与 `config/sp/engine/` 目录；`journal.py`、`local_profile.py`、
    `daily_resume.py`、`char_recog.py`、`battle_mode.py`、`vine_resume.py`、`weekly_review.py`、
    `gacha/records.py`、`daily_flow/axis.py`、`estate_window.py` 的默认路径改为 `_paths` 常量；
    `config.py` 的 `my_app` 指向 `garden_pilot.sp.engine.preview`；`windows.py`/`wgc_compat.py` 改用
    `gpcore.util.window`；`preview.py` 在无主窗口的无头运行时直接返回，不弹结果窗口。
  - 启动：`launcher.py` 保留 GardenPilot 的 `start_game`/`launcher_path`（官方启动器签名核验与路径覆盖）
    与 `install_task_entry` 标题页进入钩子，`enter_game` 采用上游最新版本（每日首次进入的月卡弹窗
    自动领取并关闭 `#379`/`#533`、游戏刚启动仍在加载时等待 `#536`）；`child_title.py` 的标题进入任务表
    加入 `WeeklyReviewTask`。`install_task_entry` 不再强制切前台，仅尽力把窗口置前。
  - 后台键鼠（参考异环）：`estate_live.py` 的 `check()` 只核对绑定/F10/窗口身份，菜单点击与 Esc 以窗口消息
    投递（`post_click`/`post_key`，光标短暂落位后还原、不抢回用户挪走的鼠标）；真实键鼠路径
    （战斗/转向/滚动/活动按键）改走 `check_foreground()`，`prepare_foreground()` 仅在动作前尝试激活。
    `estate_input.py` 同样使用窗口消息点击；`compat_interaction/` 提供兼容 `keep_on_top` 的 pynput 基类。
  - 历练：一键日常的自动历练改走上游 `training_goal.Selection` 选本（`daily_training.py`）：只勾「培养目标」未手选
    副本时 `sp/runtime.py` 传入空清单、`daily_training.py` 读列表后只打可直达的副本，读不到可打目标就核对返回并跳过，
    不再回退到占位副本；原本地 `garden_training.py::DailyTrainingGoalAll` 已随上游实现删除。
    保留本地宽幅精力读取（`training_vision._entry_balance`/`_list_balance`）、入场页 2 秒补读与
    自然恢复容差（`training_run._entry_energy_ok`）、测试模式在入场前停止（`PREVIEW_ONLY`/
    `TrainingPreview`，`daily_training.py` 的三种执行器均处理）、战后超过速率上限/亮墙下奖励图标
    复核（`training_reward_vision.py` 的 `GLOW_BOX`/`SIDE_BOX`/右箭头补认）以及 `training_reward_search.py`
    的 `AIM_RETRY_CAP`（对准转向连续回中/触边上限，不再与原地补找共用 25 次计数）。
  - 战斗：`combat.py` 保留 `_training_counter`（历练倒计时内区分 0/1 与 1/1）并接入 `Player`/`training_visible`；
    训练战后连续两帧确认回到大世界即提前返回；看到首个中央提示立即取下一帧复核；战斗前准备前台，
    守卫使用 `check_foreground()`。
  - 咖啡与活动：`reward_budget.py` 定义自动领取哨兵 `AUTO_CLAIMS = 自动（剩余行程≥单笔消耗）`
    与上限 `AUTO_IDLE_MAX_CLAIMS = 75`，`claim_allowed` 接受该哨兵；`activities.py` 的咖啡自动模式
    逐笔按当前关实际标价（`COSTS = 4/6/15/20`）核验，余额不足单笔消耗时点退出并回到大世界；
    `ActivityTask.py` 为该哨兵启用独立领取记录。`coffee.py` 火候按钮亮态阈值按实机取 190；
    `activity_nav.py`/`estate_live.py` 对咖啡导航允许手动按键不中止（`manual_check`）。
  - 重案回顾（每周，GardenPilot 每日主任务）：新增 `daily_flow/modules/garden_weekly_review.py`
    （`GardenWeeklyReviewModule`）：在 `WeeklyReviewModule` 之上实现每周最多 3 次、一次只打一种本；
    可选先读培养目标列表（`training_goal.prefer_weekly`）有重案回顾行就改打该行副本，否则用所选副本；
    每场开打前读大世界右上角精力不足 60 即停；详情页读到 0/3 或本次核验领取 3 场记为本周完成，
    结果写 `task.info`（`重案回顾本周完成` / `重案回顾进度` / `重案回顾本次副本`）。
    `WeeklyReviewTask.build_modules` 改用该模块；`training_goal.Goal` 增加 `weekly` 字段识别培养目标列表里的
    重案回顾行，`prefer_weekly` 只读列表、必要时拨开关并退回大世界。
    `WeeklyReviewTask` 把 `按培养目标选副本` / `仅显示当前危情等级所需材料` 补进 `task_settings.arrange` 的高级列表
    （否则引擎初始化 onetime_tasks 会因「设置项未归类」直接报错）。
  - 希尔伯特旅馆（GardenPilot 三档模式与兜底）：`hotel_door.py` 放宽房号解析——首领房 12/12 的「进度」被大字
    「首领战斗」覆盖时，有旅馆层级 HUD 也接受无「进度」标签的 `N/12`（分母限 12），紧凑房号同步放宽并在失败时放大 1.5 倍重读；
    `hotel.py` 房号漏读时按可见的「开启战斗」/「退房离店」F 提示继续，实在无法继续时 `bail()` 走「保留进度 → 退回大世界」兜底，
    兜底也失败时写 `旅馆兜底失败` 由运行方判定失败并关闭客户端；中途房（5/12）住宿激励精力不足时放弃→Esc→退出战斗→确认→
    住宿中止退出→回大世界，末房 12/12 精力不足时直接放弃并照常退房结算；总超时异常也会尝试保留进度兜底。
    `hotel_reward.py` 改为只按弹窗实时精力自动选倍率（≥120 双倍 120、60～119 单倍 60、<60 放弃），不再使用固定倍率配置；
    `hotel_free.py` 读取大厅/每周报酬页的功绩进度与每周报酬领取状态写入 `task.info`；新增 `hotel_bail.py`
    （保留进度/退出战斗/住宿中止退出/`HomeRun` 回大世界）；`hotel_progress.py` 的 `HotelRound` 记录
    `short_rooms`/`aborted`/`resumed`；`HotelTask.py` 新增 `接管策略`（关闭/周常/周常+日常）、`每周报酬目标`、
    `本周已达标`、`完成后返回大世界` 配置，接管模式每日一轮完整旅馆，仅在本次为「保留进度续订」重打时按策略再开一把，
    结束后退回大世界。`training_run.py` 新增 `最低入场精力（0不用）`（旅馆达标日补跑历练时剩 0～59 精力直接跳过）。
  - 网络重连（上游 #603/#552）：新增 `daily_flow/reconnect.py` 与 `frame_gate.read_frame`，识别重连提示后松开按键并
    最多等待 60 秒，等待时间不计入任务时钟，恢复后丢弃断线前的旧帧重新取帧；各模块按上游改用 `read_frame`/
    `wait_reconnect`，并合入本地对 `reward_ui.NativeReader` 独立新帧证据、`estate_live` 后台输入等补丁。
  - 旧记录归档（#600）：新增 `daily_flow/modules/key_watch.py`，`menu_rewards.py` 的 `MenuReward.check_pending` 在声望/成就停在
    翻页或选级且记录逐字节一致、连续确认回到主菜单后自动归档旧记录，不再挡住追加任务；`gift.account_mark` 移到
    `checkpoint_identity.py`。`menu_rewards._menu_level` 压暗主菜单底纹，避免声望等级 43 被读成 843。
  - 旅馆（P1）：`hotel_wait.PauseWait` 统一四层速刷退出与保留进度重进的暂停菜单等待（`hotel.py`/`hotel_special.py`）；靠墙领箱后
    转正看不到门标时换角度再找、找门先看一圈、左上角房号/难度读不清时小转角重读；待办/大厅/登记页入场前精力不足直接跳过。
  - 其他（P1）：地产领取待核验时安全退回后继续一键日常（`estate.py`/`reward_ui.py`/`orchestrator.py`/`DailyUnifiedTask.py`）；
    未购付费行令领完只点「确认」关弹窗（`detective_reader.py`/`pc_cycle.py`/`actions.py`/`click_policy.py` 等）；骑马时也能启动
    （`battle_mode.py`/`key_vision.py`/`pc_ui.py`）；后台松开按键只发给按下时的窗口（`estate_live.py`）；启动失败说明
    （`failure.py`/`game_start.py`/`windows.py`）。本地 AUTO 领奖、后台键鼠、`ESC_RETRIES` 等补丁保留，
    `reward_ui.NativeReader` 合并 `exit_page` 取帧分支；未移植 #609（空闲上限非 300 的余额读取）与 #547（足迹补到 100）。
  - 其他：`estate_run.py` 在返回阶段页面已确认却仍停原页时补按 Esc（`ESC_RETRIES = 2`）；
    `pc_cycle.py` 主菜单返回改用 `leave_with_retry` 补按 Esc。
- 上游素材、模板与数据仅用于本项目的自动化流程，未修改其内容。

- 2026-12-30，GardenPilot 将源码、识别素材、翻译与许可分别归入本游戏模块的 engine、assets、i18n 与 licenses 目录。共享运行时负责无头执行。原有版权与授权声明保留。

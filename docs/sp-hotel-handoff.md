# 白银之城（SP）· 旅馆替代历练 / 日常模式 · 会话交接记录

> 用途：`ddf545df`（会话名「oksp 上游更新内容」）在做旅馆改造，2026-12-27 16:54 上下文满被自动压缩。
> 本文件记录双方（旅馆会话 / 重案回顾会话 `857fe497`）在 2026-12-27 15:45–16:56 的聊天要点、已确认规则、
> 接口与分工、排障结论和当前状态，供压缩后或换会话后照此续做。**规则措辞有歧义时以“用户消息原文”为准。**

## 1. 背景

- 旅馆接入（随 ok-sp v0.0.39+3 同步）已完成：`sp_hotel` 周常任务、`HotelTask`、`sp/ui/hotel.py` 等。
- 新需求（用户 15:45 起）：旅馆既是周常也可作为日常；周常模式替代每日历练直到功绩满 3000；
  日常模式达标后继续每天跑旅馆；自动按精力领奖；与重案回顾错开（重案回顾日）；以及旅馆 12/12 末房抛锚的兜底处理。

## 2. 用户消息原文（关键几条，按时间顺序）

- 15:45（首条）：
  > 旅馆有领奖环节吗，另外旅馆既是周常也可以作为日常，若以周常运行，则替代从周一开始的历练刷取，直到每周奖励领完，即报酬到3000，之后则正常走选定的历练刷取，这个作为可选项开启。每周报酬领取入口在图2左边第二个每周报酬。若是日常任务则作为类历练执行，因为打一把能领取两次奖励，每一次都可以选单双倍，单倍消耗60体力，周常也是正常领奖，你看看还有没有不理解的，没有的话可以先给我列个你觉得的顺序或者说流程，我看看有没有问题
- 16:07：
  > 一的 2）这点不用担心，点一下一个可领档位就全部领取了
  > 二点，日常模式相当于周常模式达标后的后续几天也不跑正常历练，而是依旧跑旅馆，
  > 三点，跑一遍完整旅馆足够清完精力了，注意是完整的旅馆
  > 使用领奖自动按精力去领取
  > 周常每天刷一轮，因为精力只够支撑完整的一轮，多了浪费，周常正常领奖
  > 可以保留
  > 四，这点是额外的，因为我在修改重案回顾的相关内容，这也是每周要刷的，但这也要消耗精力，所以需要和旅馆错开，若配置里选择了要打重案回顾，则在打完周常模式的后一天作为打重案回顾的一天，这天不打旅馆，这一天的具体安排我会跟做重案回顾的对话聊
  > 看看还有没有问题
- 16:22：
  > 原来的「单倍领取 / 双倍领取」固定选项 不用保留
  > 1、三档开关的设计没问题
  > 2、直接跳过重案回顾日，因为重案回顾也是每周一刷新，不过应该不太会出现这种情况，常规差不多两到三次完整的旅馆跑完，进度就满3000了
  > 3、另一边具体你可以看下 857fe497-5f3b-417b-904d-701c7fe5ebdf 这个会话的聊天记录，有不懂再问我
  > 4、这种情况应该不太会出现，正常每天都只打一次，这次精力基本是满的，若出现这种情况，则直接放弃，并中止
  > 不过还有个问题，旅馆运行目前还不太稳定，我刚刚跑了一次原版的，在最后一层直接停住报错然后抛锚了，帮我想想遇到这种抛锚的情况如何处理合适
- 16:42：
  > 兜底里的 保留进度，在旅馆过程中实在无法运行下去的情况下，走保留进度这条路，然后回安全页后再走流程回大世界去走日常历练的相关，这样至少本日的运行不会出问题，然后我基本会在当天修复，第二天如果是继续跑的，周常模式则跑完领取奖励看看是否已经满3000，满了就回大世界去跑常规日常历练，日常模式则再开一把，这把若是中间一次的领奖体力不足了就放弃领奖并ESC 退出战斗然后点退出即可回安全页，然后走流程回大世界，继续执行接下来的任务
  > 有没有不清楚的
- 16:49：
  > 3）这一点，若在12/12，则直接放弃领奖走结算即可，不需要走esc退出了
  > 1、跑选定的普通历练
  > 2、当天开始，主要是要消耗多余精力。没满则再开一把，中间领奖判定同上
  > 3、继续打即可，先把旧的打完再开一把新的，日常模式抛锚与周常模式同样处理
  > 4、如果完全无法进行下去了，则直接判定失败然后退出游戏，不要干扰后续游戏的运行，这样修好后单跑他一个就好了
  > 5、没问题
- 16:54（助手 16:50 三问的答复）：
  > 1、对的
  > 2、达标且只剩0-59就不用跑普通了
  > 3、不用，每天正常只用打一把，只有要续上一次没完成的才可能要多打一把

其中 16:50 助手的三问是：①「退出游戏」= 关闭白银之城游戏客户端（GardenPilot 退出游戏会话，连同启动器），标记旅馆失败，当天白银之城后续任务不再运行、其他游戏不受影响；② 日常模式达标后的正常日子，一天跑完旅馆（基本耗尽，剩 0–59）后直接结束、不补跑普通历练，只有抛锚兜底当天才改跑普通历练；③ 周常模式「没满则再开一把」是否是同一天循环多把。

## 3. 已确认规则（整理版）

### 3.1 三档开关与替代规则
- 设置项 `hotel_mode`：`"off"` / `"weekly"` / `"daily"`（界面上：关闭 / 周常 / 周常+日常），默认 `"off"`；旧字段 `hotel_weekly=True` 迁移为 `"weekly"` 后移除 `hotel_weekly`。
- `关闭`：只在周常页手动运行旅馆；每日主任务照旧（重案回顾 → 培养目标/分类副本）。
- `周常`：周一 05:00 起，本周功绩 < 3000 时每天用「完整旅馆 1 轮」替代当日历练（不跑重案回顾/培养目标/分类副本）；
  达标后当周后续日恢复正常历练/重案回顾主链。
- `周常+日常`：同上直到达标；达标后当周后续日**继续每天跑旅馆**（不回普通历练）。
- 周常 / 日常接管模式下：强制完整 12 层（忽略「四层速刷」）、每天固定 1 轮（忽略刷取次数 > 1）；
  周常/日常都正常领住宿激励宝箱（自动倍率）；层级/难度/自动选人/选牌策略/会员特权等仍按设置。
- 达标 = 功绩进度 ≥ 3000 且每周报酬（6 档）领完；回大厅后「每周报酬」「积分兑换」红点点一次即领完所有可领档位（不用改循环）。

### 3.2 自动倍率（取消固定单倍/双倍）
- 领奖倍率只保留「自动（按实时精力）」：每个住宿激励弹窗实读当前精力 → ≥120 选双倍（120）、60–119 选单倍（60）、<60 点「放弃」。
- 本轮第一次宝箱前就不足 60：直接放弃并中止本次旅馆（后续细化见 3.4）。

### 3.3 混合规则（周常/日常、重案回顾日、达标日）
- 常规 2～3 次完整旅馆即满 3000。
- 达标日次日 = 「重案回顾日」（仅当 `weekly_review_configured(settings)` 即勾了重案回顾 或 勾了培养目标；达标日为周日则不设，次日周一重置）。
  重案回顾日不排/不跑旅馆；重案回顾日当天与之后由重案回顾主链决定（见第 4 节）。
- 周常+日常模式下，重案回顾日若重案回顾当天没打完：次日继续当重案回顾日（旅馆继续跳过），直到重案回顾本周完成或换周。

### 3.4 抛锚 / 精力不足 / 续跑（16:42–16:54 最终口径）
- **治本修复**（尚未落地）：12/12 末房识别根因见第 5 节，先修 `hotel_door` / `hotel.py`。
- **能认出暂停菜单但实在无法继续**（保留进度兜底）：
  1. Esc → 核对「暂停中 / 继续 / 保留进度 / 退出战斗」→ 点「保留进度」；
  2. 回安全页 → 走现有返回流程回大世界；
  3. 当天改跑**选定的普通历练**（消耗多余精力），然后继续当天其余任务（附加任务等）；
  4. 不写达标（不写 `reached_on` / `review_day`），进度按已读到的记录。
- **完全无法进行下去**（连暂停菜单/当前画面都认不出）：直接判定失败 → **退出游戏**（关闭白银之城客户端/退出游戏会话，连同启动器；不影响其他游戏）；当天白银之城后续任务不再运行；修好后用户单独跑旅馆任务即可。
- **中途领奖精力不足（自动倍率 < 60）**：
  - 5/12（第四层精英房）：放弃该宝箱 → Esc →「退出战斗」→ 确认 →「住宿中止」页点「退出」→ 回安全页 → 回大世界 → 继续接下来的任务（第一次宝箱前就不足 60 也一样走这条）。
  - 12/12（末房）：直接放弃领奖，**不走 Esc 退出**，直接走退房离店正常结算退出。
- **保留进度续跑**：下次进旅馆存在旧的「保留进度」→ 先继续打完旧的（先旧后新），领奖并读每周报酬进度。
  - 旧的打完后，周常模式：达标（≥3000 且周报酬领完）→ 当天回大世界跑选定的普通历练消耗多余精力；没满 → 当天再开一把新的（中途领奖判定同上）。
  - 日常模式：达标后依旧每天跑旅馆；先打完旧的，再开一把新的；抛锚与周常模式同样处理（保留进度 → 回大世界 → 跑普通历练）。
  - 每天正常只打一把，不做同一天无限循环多把；只有要续上一次没完成的才可能多打一把。
- **达标且只剩 0–59 精力**：不用再跑普通历练（直接结束主任务，继续附加任务等）。

## 4. 与重案回顾会话（`857fe497`）的接口与分工

### 4.1 旅馆周状态文件（旅馆侧实现 `garden_pilot/sp/hotel_state.py`）
- 路径：`garden_pilot.paths.LOG_DIR / f"weekly_hotel_{week_start.isoformat()}.json"`（周一 05:00，与 `weekly.py` 同一 `LOG_DIR` / `week_key()` / `week_start()`）。
- 字段：`{"week": "2026-12-28", "progress": 2700, "reached_on": null|"YYYY-MM-DD", "review_day": null|"YYYY-MM-DD", "updated_at": "...", "source": "hotel"}`。
- `reached_on` 只在核验成功结束且进度 ≥3000 并领完每周报酬后写；`review_day = reached_on + 1 天`（仅当 `weekly_review_configured(settings)` 且 reached_on 非周日）。失败/中止只更新 progress，不写 reached_on/review_day。
- 函数：
  - `load_hotel_week_state(moment=None) -> dict`（文件不存在返回全空默认，week 为本周 week_start）。
  - `hotel_takes_over(settings, moment=None) -> bool`：`hotel_mode` 非 weekly/daily → False；本周无 `reached_on` → True；`weekly` → False；`daily` → 若 `weekly_review_configured(settings)` 为真 且 `weekly.weekly_done('sp_weekly_review', moment)` 为 False 且 `logical_date(moment).isoformat() > reached_on` → False（重案回顾日续日，旅馆跳过），否则 True。
- 重案回顾完成标记（重案回顾侧写）：`logs/weekly_<week>_sp_weekly_review.done`，`weekly.mark_weekly_done("sp_weekly_review")`；条件：3 次核验结算或详情页读到 0/3；周一 05:00 换周。

### 4.2 “配置了要打重案回顾”的判定
- 以重案回顾侧 `garden_pilot/sp/settings.py::weekly_review_configured(settings)` 为准：`weekly_review_enabled or training_by_goal`（勾重案回顾 或 勾培养目标）。
- 旧的 `weekly_review_mode / weekly_review_eternal / weekly_review_farewell / weekly_review_stage` 已删除，旅馆侧不要再用。

### 4.3 每日主任务分派（重案回顾侧已实现，`sp/settings.py::daily_actions`）
- 已落地（重案回顾会话，16:50 左右完成并测试通过）：
  - `daily_actions(settings=None, moment=None)`：延迟 `importlib.import_module("garden_pilot.sp.hotel_state")` 调 `hotel_takes_over(settings, moment)`；模块不存在/异常 → 不接管。
  - 接管（True）→ `["sp_hotel", ...附加任务..., 声望/成就?, 到期咖啡]`；不接管 → `[sp_weekly_review?, sp_daily?, ...]`。
  - 末尾旧补跑 `sp_hotel`：仅当 `getattr(settings, "hotel_mode", "off")` 不在 `("weekly","daily")` 且 `weekly_due("sp_hotel")` 且 `getattr(settings,"hotel_weekly",False)` 时追加（`sp_hotel` 已改 `weekly_day=None`，`weekly_due` 恒 False，所以实际上不会再追加）。
  - `modules/sp.py`：`sp_hotel` TaskSpec 已改 `weekly=True, weekly_day=None`（group 仍「周常任务」）；`sp_weekly_review` 移到「每日任务」、`weekly=True, weekly_day=None`；`SP_WEEKLY_KEYS = {sp_coffee, sp_hotel}`；`SpModule.daily_actions()` 调用 `settings.daily_actions(load_settings(...))`。
  - `sp/tasks.py`：`SpHotelTask` 未动；`SpEngineTask.run` 只给 `sp_weekly_review` 加了写 `weekly.mark_weekly_done("sp_weekly_review")` 的分支。
  - `sp/runtime.py`：`hotel_config(settings)` 原样保留（configs 里仍传 `"HotelTask": hotel_config(settings)`）；旅馆结果分支（`mode == "hotel"` 读 `info["结果"]` 含 `｜已核验：`/`｜已结束：`）原样保留。重案回顾会话改了 `training_ready`、`daily_unified_config`、`weekly_review_config`、`run_sp_task` 的 weekly_review 分支。
  - `sp/settings.py`：hotel_* 字段与常量原样保留（含 `hotel_weekly`，待旅馆侧加 `hotel_mode` 并迁移移除）；`load_settings` 的 `_INT_BOUNDS` 模块级字典与 HOTEL_* 校验循环可扩展。
  - `sp/ui/weekly.py`：周常页只剩咖啡/旅馆两行（`_build_settings_page` 只建 SpCoffeeSettings / SpHotelSettings）；`sp/ui/weekly_review.py` 已删除；`sp/ui/daily.py` 已重排主任务区，未碰 `sp/ui/hotel.py`。
  - tests：`garden_pilot/sp/selftest.py`、`tests/test_sp_training.py`（20 项）、根 `selftest.py`、`garden_pilot/selftest_flow.py` 已更新；`tests/golden/refactor_baseline.json` 已按重案回顾改动 update 过一次（旅馆侧改完要再 update）。docs/sp-module.md 已更新重案回顾/周常/每日部分（旅馆段落留给旅馆侧）。

### 4.4 文件分工（避开互相覆盖）
- 旅馆侧（`ddf545df`）：vendor 旅馆引擎（`hotel_reward.py` 只留自动倍率、`hotel.py`/`hotel_door.py` 12/12 识别与保留进度/退出战斗/住宿中止退出、多把/续打循环）、新增 `garden_pilot/sp/hotel_state.py`、`sp/ui/hotel.py`、`sp/settings.py` 的 `hotel_*` 字段（`hotel_mode` 三档，移除固定倍率选项等）与校验/迁移、`sp/runtime.py::hotel_config` 及旅馆结果/进度回传写 `hotel_state`、旅馆相关测试。
- 重案回顾侧（已落地）：`daily_actions` 分派、`sp/ui/daily.py`、`sp/ui/weekly.py`、`modules/sp.py`、`sp/tasks.py`、`sp/runtime.py` 的重案回顾/主任务链部分、`sp/settings.py` 的重案回顾字段与 `weekly_review_configured`、vendor `training_goal.py`/`garden_training.py`/`garden_weekly_review.py`/`WeeklyReviewTask.py`。

## 5. 旅馆 12/12 末房抛锚排障记录（16:30–16:40）

- 现场：用户跑原版 `C:\Users\Administrator\Desktop\ok-sp-win32-Windows-full-v0.0.39`，日志 `ok-sp\data\apps\ok-sp\working\logs\ok-script.log`，截图 `...\working\screenshots\2026-12-27_15-31-58-948_旅馆待接手_original.png`。
- 日志最后：`已读到末房，未核实成功结算或领奖。请检查当前界面`、结果「已到末房，未确认结算画面」；15:31:58 截图显示人站在 12/12 房战前的「F 开启战斗」沙漏——根本没按 F 开打，不是战斗卡死。
- 根因：12/12 房左上角标题变成别的字样（OCR 读成「进启领战斗 / 进关领战斗」），`12/12` 本身清楚；上游 `hotel_door.parse_progress()` / `counter()` 要求房号旁必须出现“进度”二字，此页没有「进度」标签 → `room_evidence()` 返回 `(None, None)` → `hotel.py::propose()` 永远给不出「开启旅馆战斗」→ 每 0.12s 等页面稳定约 28s → 超时停手。OCR 复现：`hotel_entry.room_start(截图)` 返回 True（F 提示在）而 `room_evidence` 为 `(None, None)`。
- 修复方案（16:34 助手建议，用户认可后未落地）：`hotel_door` 放宽房号解析——左上角同时有旅馆层级 HUD（辉煌岁月层级/…难度）时，无「进度」标签的 `N/12` 也认（分母限 12，避免误认战斗里的 10/10）；紧裁区 `counter()` 同步放宽（匹配结尾 `N/12`）；`hotel.py` 已知当前房间时即使本帧房号 OCR 漏读，只要画面出现 `room_start`（F 开启战斗）等当前房可做提示也照样执行；对房号区放大（1.5x/2x）补读。
- 上游现成识别件可接：`hotel_special.pause_save_action`（暂停中/继续/保留进度/退出战斗→点「保留进度」）、`pause_quit_action`（点「退出战斗」）、`quit_confirm_action`、`abort_summary_exit`（住宿中止页点「退出」）。
- 注意：GardenPilot 里旅馆失败若 `已安全返回=False`，编排器会把当天后续步骤标「未确认可继续的界面」跳过——这正是要用「保留进度 → 回大世界」或「退出游戏」规则处理的原因。

## 6. 当前状态（截至 2026-12-27 17:35）

- **17:30 旅馆侧已完成实现并验证**（`hotel_state.py`、`hotel_mode`、`hotel_config` 三档、`SpHotelTask` 达标/软兜底后补跑 `sp_daily`、vendor `hotel*.py`（12/12 房号识别、自动按实时精力领奖、5/12 放弃退出、保留进度兜底、硬兜底关 SP 客户端、续打后再开一把、`training_run.MIN_ENTRY`）、`ui/hotel.py`、`docs/sp-module.md`、`NOTICE.md`、`sp/selftest.py`、`tests/test_sp_hotel.py`），并在 17:30 用整棵树刷新了 `tests/golden/refactor_baseline.json`。17:33 重案回顾侧复核：compileall、`garden_pilot.sp.selftest`（走 `run()`）、`unittest discover -s tests -t .` 373 项、根 `selftest.py` 全过（仅离线验证，实机待验）。
- 以下为 16:57 时的原始记录，留作过程参考：
- 旅馆会话在 16:54–16:55 被自动压缩（系统摘要已保留规则大意），16:56 已恢复并开始「核对旅馆运行与每日编排的衔接点」。
- 旅馆侧代码**尚未动工**（`garden_pilot/sp/hotel_state.py` 不存在；vendor 旅馆文件未改；近期改动只有重案回顾侧的）。工作区里引擎已是 ok-sp v0.0.39+3。
- `config/sp.json` 在 16:56 被新界面保存过（已是 v2 字段；`weekly_review_enabled: true`、`training_goal_only: true`、`hotel_weekly: true`、`hotel_difficulty: 难度 IV`、`hotel_policy_mode: 输出优先`、`hotel_auto_roster: true`、`hotel_claim_reward: true` 等）。注意 `sp_hotel` 已 `weekly_day=None`，`hotel_weekly` 在旅馆侧送货前不会自动触发每日旅馆。
- 待办：旅馆侧按第 3 节全部实现；完成后再次 `python -m garden_pilot.selftest_refactor --update` 刷新 golden，并更新 `docs/sp-module.md` 旅馆段落；若 `hotel_weekly` 字段被移除，重案回顾侧 `sp/selftest.py::check_sp_module_specs` 里用 `hasattr(_settings(), "hotel_weekly")` 守护的旧用例会自动跳过。

## 7. 常用验证命令（GardenPilot 目录）

- `python -m compileall -q garden_pilot`
- `QT_QPA_PLATFORM=offscreen python -c "from garden_pilot.sp.selftest import check_sp; check_sp()"`（PowerShell：`$env:QT_QPA_PLATFORM='offscreen'`）
- `$env:QT_QPA_PLATFORM='offscreen'; python selftest.py`
- `$env:QT_QPA_PLATFORM='offscreen'; python -m unittest discover -s tests -t .`
- `$env:QT_QPA_PLATFORM='offscreen'; python -m garden_pilot.selftest_refactor --update`（仅在确认是有意改动后）
- venv Python：`C:\Users\Administrator\Desktop\GardenPilot\.venv\Scripts\python.exe`；运行中的 GardenPilot 需重启才加载新代码。

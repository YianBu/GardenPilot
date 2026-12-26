# 白银之城（SP）模块

白银之城（`sp`）板块把上游开源脚本项目（基于脚本框架的白银之城自动化）的一键日常与咖啡工坊接入 GardenPilot：
每日任务以**体力刷本（历练）为主任务优先执行**，城市地产、邮件、城中漫游/足迹、侦探行令为
**每日任务后运行的附加任务**（不含保存执行报告），周常任务为**从周一起随每日检查的咖啡工坊**。
上游完整源码与素材放在 `garden_pilot/sp/vendor/`（兼容区），由共享 `gpcore` 运行时无窗口执行。

## 模块结构

| 路径 | 职责 |
| --- | --- |
| `garden_pilot/modules/sp.py` | `SpModule`：任务规格、计划模块、页面与打包声明 |
| `garden_pilot/sp/engine_config.py` | 无头 `gpcore` 配置、上游任务目录（`TASK_CLASSES`）与配置注入 |
| `garden_pilot/sp/runtime.py` | 设置 → 一键日常 / 咖啡工坊配置键映射、窗口绑定、结果判定 |
| `garden_pilot/sp/tasks.py` | `SpEngineTask` 及 7 个任务包装（每日入口、5 个模块、咖啡工坊） |
| `garden_pilot/sp/settings.py` | `config/sp.json` 读写与校验 |
| `garden_pilot/sp/ui/` | `SpPage` 分段页：每日任务运行台、周常任务页 |
| `garden_pilot/sp/vendor/sp_engine/` | 上游源码（导入重命名为 `gpcore.*` / `sp_engine.*`） |
| `garden_pilot/sp/vendor/assets/` | 上游 `features.json`、模板与角色素材 |
| `garden_pilot/sp/vendor/licenses/` | 上游随附的第三方许可证 |

## 任务

| key | 名称 | 分组 | 说明 |
| --- | --- | --- | --- |
| `sp_daily` | 白银之城每日 | 每日任务 | 每日主任务：先执行体力刷本（历练，可选按培养目标选副本）；完成后按勾选依次执行城市地产、邮件、城中漫游/足迹、侦探行令附加任务；固定不保存执行报告 |
| `sp_training` | 历练 | 每日任务 | 每日主任务（体力优先）：选择分类与副本（可勾选按培养目标选副本，无可用目标时回退所选副本，不使用稳定剂）、自动战斗，按实时精力自动消耗领奖 |
| `sp_estate` | 城市地产 | 每日任务 | 附加任务：城中动向 → 地产，按核验流程领取普通收益 |
| `sp_mail` | 邮件 | 每日任务 | 附加任务：仅在「领取全部」核验通过后领取一次 |
| `sp_roam` | 城中漫游/足迹 | 每日任务 | 附加任务：读取任务行与足迹档位，领取已完成项目与礼盒 |
| `sp_detective` | 侦探行令 | 每日任务 | 附加任务：纪事 → 行录，按核验条件一键收取 |
| `sp_coffee` | 白银之城-咖啡工坊 | 周常任务 | 周一起随每日检查：从咖啡机/营业列表/制作中启动，自动领取直至剩余行程不足 20 |

`sp_daily` 是计划模块（`白银之城每日`），运行时只启用历练（未选分类/副本时跳过主任务并返回完成）；
附加任务以各自的 key 独立运行（每次一个模块），由 `daily_expansion("sp_daily")` 按配置的
`extra_tasks` 顺序附带执行，因此运行台流程为「历练主任务 → 附加任务逐个完成」。每日入口展开的
子任务 key 由 `SP_DAILY_KEYS` 声明并在报告/通知里归并为「白银之城每日」。上游 `DailyUnifiedTask`
的「保存执行报告」固定为关闭，不写入上游报告目录。咖啡工坊声明 `weekly=True, weekly_day=0`，
周一开始随每日检查，直至确认剩余行程不足 20 且没有待核验的领取。周一 05:00 刷新时上周进度失效。
未勾选历练时，计划和页面都只展开启用的附加项及到期的咖啡工坊。

## 页面

侧栏「白银之城」页签为「每日任务 / 周常任务」：

- **每日任务**：方向 A 运行台，展示 5 个步骤（历练主任务排第一，随后是勾选的附加任务）；编辑区顶部
  是「每日主任务：历练（体力刷本，优先执行）」，选项按运行优先级从上到下排列：最上是「按培养目标选副本
  （优先执行；没有可用目标时回退到下方所选分类与副本）」与子选项「仅显示当前危情等级所需材料（同步游戏内
  同名开关）」。勾选后每次历练先读游戏内「培养目标」列表，选第一个标价 30 且能直达的副本（列表可下翻，
  不能直达且已回到大世界的会跳过试下一个）；没有可用目标时回退到下方所选分类与副本。其下是「回退目标：
  所选分类与副本」——互斥分类复选框（日常筹备 / 潜质探索 / 行装整顿 / 手法积累 / 重案回顾），都不勾选即
  「不刷」且不写入 `sp_training`（此时不运行主任务，单勾「按培养目标选副本」也不会执行历练），勾选后展开
  该分类的副本下拉框（即使主要靠培养目标选副本，也要先选好回退分类与副本才启用历练）；不再提供授权、倍率、
  场数、预算、预留精力选项——消耗精力领奖固定开启，引擎每场按实时精力余额自动选择双倍（≥60）或单倍
  （30～59），直到余额不足 30。**不接入稳定剂**（上游体力药/稳定剂补充模块与设置键均未移植，不读取、不点击、
  不扣药）。其下是「每日任务后运行的附加任务」复选框（城市地产、邮件、城中漫游/足迹、侦探行令），完成
  历练后按勾选顺序独立执行。另有战斗方式（左键长按普攻、右键格挡、Shift 闪避）与总超时。
- **周常任务**：咖啡工坊行（周一起随每日检查），右侧为咖啡工坊设置（仅总超时），▶ 直接运行。
  领取次数与切关/末关选项均不再是配置项：引擎自动领取，每笔消耗 20 空闲行程并核验到账，
  直到剩余行程不足 20，已领奖结算后自动重开当前关。

## 配置（config/sp.json）

| 键 | 默认 | 说明 |
| --- | --- | --- |
| `daily_tasks` | `[]` | 每日主任务 key：仅历练 `sp_training`（选中历练分类时写入，不刷为空） |
| `extra_tasks` | 城市地产、邮件、城中漫游/足迹 | 每日任务后运行的附加任务 key（`sp_estate` / `sp_mail` / `sp_roam` / `sp_detective`） |
| `auto_authorized` | true | 自动执行授权（上游默认开启） |
| `daily_timeout` | 600 | 一键日常总超时（秒） |
| `training_target` | 不刷 | 历练分类（不刷 / 日常筹备 / 潜质探索 / 行装整顿 / 手法积累 / 重案回顾） |
| `training_dungeons` | `{}` | 各分类选中的副本（选定后自动按实时精力消耗领奖）；按培养目标时作为回退副本 |
| `training_by_goal` | false | 按游戏内「培养目标」列表选第一个可打的副本（无可用目标时回退到所选分类与副本；不使用稳定剂） |
| `training_goal_only` | false | 读培养目标列表前把游戏内「仅显示当前危情等级所需材料」拨到与该设置一致（仅 `training_by_goal=true` 时生效） |
| `combat_hold_attack` | true | 左键长按普攻 |
| `combat_parry` | false | 右键格挡（时缓中央化解提示） |
| `combat_dodge` | true | Shift 闪避（时缓中央闪避提示） |
| `coffee_timeout` | 1800 | 咖啡工坊总超时（秒） |

引擎运行数据在 `config/sp/engine/`，日志在 `logs/sp_engine.log` 与
`logs/sp_engine_error.log`。

## 引擎与素材

- 上游项目 v0.0.37（AGPL-3.0，见 `sp/vendor/LICENSE`、`NOTICE.md` 与 `licenses/`），
  源码已重命名为 `sp_engine`。GardenPilot 的 vendor 以 v0.0.33 为底并已移植 v0.0.35 与
  v0.0.37 的相关改动（其余文件仍为对应旧版）。为兼容 gpcore，窗口交互基类采用随附的新版
  `sp_engine/compat_interaction/`；Windows 子会话未启用。
- 2026-12-25 从 v0.0.35 同步到 v0.0.37 的部分：战斗识别（新模块 `fight_icon.py`/`finisher.py`/`qte.py`
  与 5 张新模板 `sp_auto_fight_*`/`sp_auto_combat_e_small`；中央化解/闪避提示图标≥0.90 即可响应、
  `SECOND_LOOK` 二次快看、相邻帧配对、简化模式亮背景、火光/红滤镜容差、`0/1` 直读与 `10/10` 连续两帧收尾、
  不再原地等 12 秒）；历练（`camera_turn.turn` + `estate_live.training_turn` 固定鼠标单位 1000/3000 分段转向、
  宝箱图标轮廓匹配 `mark_shape`、续战等入口提示 5 秒 `ENTRANCE_WAIT`、精力自然恢复 ≤2 点统一容差
  `regenerated()`、2K 列表与标价 30 的 OCR 回退、F 键帽内部比对）；城中漫游（一次领到列表下方任务时
  `SWEPT`/`Arrival` 等足迹稳定 1.5 秒再确认到账，`roam.py`/`roam_paging.py`/`pc_cycle.py`/`daily.py`）；
  咖啡领奖（`coffee_reward.py` 缺项重读最多 6 次约 2 秒并记入「领奖前复核」，保留本地自动领取语义）。
  按培养目标选副本按上游独立历练流程移植（`training_goal.py` + `estate_live.goal_scroll` +
  `DailyTraining._run_by_goal`），**未移植稳定剂 `energy_refill.py` 及其配置**。未移植：启动器
  `game_start.py` 重构（本地 `sp/launcher.py` 仍调用 v0.0.35 的 `launcher.start_game`/`install_task_entry`）、
  实时辅助、自动悬赏、每日送礼、抽卡总结、自动刷狼人、720p/2K/4K 启动与测试基础设施等。
- 其他从 v0.0.33 同步到 v0.0.35 的部分：战斗（格挡/闪避四入口统一判定、提示复发重装甲与断帧衔接、
  目标行被强光压暗时的衔接、光标遮挡有限复核、闪避选项改名 `Shift 闪避（时缓中央闪避提示）`）、
  城市地产（收益自然增长容差、里程碑到账核验、客户区缩放换算）、城中漫游（读数/覆盖说明与可选翻页，
  翻页默认关闭）、历练识别改进（奖励强光轮廓定位 `glow_marker`、左上角 H 键内部比对、战后精力自然恢复
  ≤2 点容差、近点对准次数随前进重置）、若干识别阈值放宽。其余上游改动（统一失败说明
  `failure.py`/`stop_outcome.py`、`task_settings.py`、4K 模板缩放 `template_scale.py`、启动调窗
  `startup_resize.py`、骑术/旅馆/红藤相关、GUI 总览与子会话）未移植。
- 窗口分辨率：`SpModule.keeps_window_size = True`，任务开始前由 GardenPilot
  `ensure_game_window_size` 把白银之城客户区调整为 `1920×1080`，运行期间 `watch_game_window_size`
  持续拉回（与鸣潮/异环一致）。
- 历练保留 GardenPilot 的实时自动倍率（`领取倍率=自动（按实时精力）`，每场按余额选 60/30，直到
  不足 30），**不采用**上游 v0.0.35 的预算/预留续战与一键日常「自动历练」开关；咖啡同样保留
  「领取次数=自动（剩余行程≥单笔消耗）」（`reward_budget.py`、`coffee_reward.py`、`activities.py`）：
  结算与到账页读取当前行程，只要 ≥20 就自动领取并重开下一局，不足即结束。
- 历练入场精力核对（GardenPilot 兼容区）：列表/难度/入场页右上精力改为宽幅区域优先读取
  （`training_vision._list_balance/_entry_balance/_balance_span`，宽幅未读到再退回原窄区域），避免窄区域
  切掉首位数字读成小值；入场页读数未读到或与列表基线差 ≤2（自然恢复/OCR 抖动）时短时间内补读新帧
  （`_entry_energy_ok`、`ENERGY_REGEN_MAX=2`），仍不符才跳过，并把「列表读数 / 入场页读数 / 计划消耗」
  记到任务信息「历练入场核对」。
- 战斗方式沿用原版简化模式设置；咖啡工坊、历练等识别模板均来自 `sp/vendor/assets`。
- 后台键鼠（GardenPilot 兼容区，参考异环 `NTEInteraction`）：`LiveInput` 的日常菜单点击/按 Esc 改为
  窗口消息投递（`post_click`：光标短暂落位 + `WM_ACTIVATE`/`WM_MOUSEMOVE`/`WM_LBUTTONDOWN`/`WM_LBUTTONUP`，
  点击期间用户挪走鼠标则不还原；`post_key` 投递 `WM_KEYDOWN`/`WM_KEYUP`），不再要求游戏窗口在前台，
  也不检查光标偏移/遮挡/人工按键，任务运行时可以正常使用鼠标。真实键鼠动作（战斗按住、历练 WASD/转向、
  咖啡工坊按键等）仍通过 `check_foreground` 要求游戏独占前台。主菜单转场中 Esc 被忽略时，城市地产与
  国服奖励流程会在确认仍停在原页后补按 Esc（`estate_run.ESC_RETRIES`、`pc_cycle.leave_with_retry`）。
- 打包声明：`SpModule.bundle_dirs()` 收集 `sp/vendor` 到 `garden_pilot/sp/vendor`。

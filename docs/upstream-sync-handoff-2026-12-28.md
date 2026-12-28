# 上游同步交接（2026-12-28 核对，待移植）

> 状态：**只完成拉取与比对，未改动任何 GardenPilot 代码 / vendor / 模板。**
> 本文给接手移植的同学：列出各上游 2026-12-28 拉取到的更新、与 GardenPilot 现有流程有关且可优化的条目、精确的 commit / 文件对应、本地补丁冲突提醒和验证要求。

## 0. 结论速览

| 游戏 | 本地基线 | 上游最新 | 差异规模 | 重点 |
| --- | --- | --- | --- | --- |
| 鸣潮 ww | v4.0.1（12-23 移植） | v4.0.2（`41c879d`，12-27）+ master `d038f29`（12-28 09:13） | `v4.0.1..origin/master` 24 提交；src+assets 67 文件 +2262/-83，新增 6 个 src 文件、42 张模板 | 乐园判定、培养、日常弹窗、F2 序号、声骸融合、4C 大改 |
| 异环 nte | v1.5.12 底子 + 12-22 部分移植 v1.6.3 | v1.6.7 = `2526436`（12-27 18:13，main 即此提交） | `v1.6.3..origin/main` 35 提交；src 55 文件 +671/-2955 | 追猎/界域/约会/每日领取小修 |
| 白银之城 sp | `ed751e3`（v0.0.39+3，12-27 整包同步） | v0.0.40 = `92ec6e8`（12-27 22:19）+ main `1ca0b56`（12-28 09:32） | `ed751e3..origin/main` 64 提交；src 150 文件 +8759/-2291；**无模板/资产变更** | 网络重连、按培养目标选副本、历练/战斗识别、足迹补到 100 |
| 蓝色星原 ap | v0.11.7（12-22 接入） | v0.12.3 = `189889d`（12-27 13:38，main 即此提交） | `v0.11.7..origin/main` 61 提交；非测试 232 文件 +21683/-5978，新增 35 个 / 删除 3 个 src 与任务文件、35 个新增素材 | 家园整体重构（删 `HomeOrderTask`/`SeedShopTask`/`HomeHatchTask`）；上游**没有任何危机讨伐/往日残影/周常任务** |

建议施工顺序：**ww P0（小改、每天在跑）→ nte P0（小改）→ sp P0（历练/战斗/培养目标）→ sp 重连（大）→ ap 家园（单独评估）**。

---

## 1. 上游仓库、缓存克隆与取数方法

缓存克隆（均在 `C:\Users\Administrator\Desktop\GardenPilot\cache\`，partial clone `--filter=blob:none --no-checkout`，已 fetch 到上面列出的最新提交；各自 `.git/config` 已写入 `http.proxy=http://127.0.0.1:7890` 与 `http.sslBackend=openssl`）：

- `cache/ww-upstream` ← `https://github.com/ok-oldking/ok-wuthering-waves.git`（默认分支 `master`）
- `cache/nte-upstream` ← `https://github.com/BnanZ0/ok-nte.git`（`main`）
- `cache/sp-upstream` ← `https://github.com/Xicheng-Z/ok-sp.git`（`main`）
- `cache/ap-upstream` ← `https://github.com/longer-sausage/ok-ap.git`（`main`，另有 `dev` 等分支）

常用命令（在 `C:\Users\Administrator\Desktop\GardenPilot` 下执行）：

```powershell
# 提交列表
git -C cache/ww-upstream log --oneline v4.0.1..origin/master
# 单提交改动文件
git -C cache/ww-upstream show --stat <sha>
# 看某个提交对某文件的 diff / 整文件
git -C cache/ww-upstream show <sha> -- src/task/GardenTask.py
git -C cache/ww-upstream show origin/master:src/task/GardenTask.py
# 导出单文件补丁
git -C cache/ww-upstream diff <sha>^ <sha> -- src/task/GardenTask.py
```

网络注意：

- 直连 github.com 失败（Git 2.56 schannel `CRYPT_E_REVOCATION_OFFLINE`）；必须走本机 SDKDNS 代理 `127.0.0.1:7890`，git 用 `-c http.proxy=http://127.0.0.1:7890 -c http.sslBackend=openssl`（克隆已把这两项写进本地 config，正常 `git fetch/show` 不用再传）。若 7890 没在监听，先让用户开 SDKDNS，用完不要替用户改系统代理。
- `api.github.com` 匿名访问被限流（403 rate limit），不要依赖 API，用 git 克隆即可。
- partial clone 第一次 `show`/`diff` 需要 blob 时会自动经上面配置的代理回源，稍慢属正常。

---

## 2. 通用移植规则

1. **不要整包覆盖 vendor**：本地有大量 GardenPilot 定制补丁（见 §7），按条目挑 commit / 手工合并。
2. **包名与导入改写**（各 vendor 已改过名，复制上游代码时必须同步改写，包括字符串里的模块名）：
   - ww：上游 `src/…` 原样放到 `garden_pilot/ww/engine/src/…`，`assets/templates/…` 放到 `garden_pilot/ww/engine/assets/templates/…`；`ok.` 导入在 ww 里是多少？——ww 引擎保持 `from ok …` 吗？本仓库 ww 引擎通过 `gpcore` 兼容层运行，改 ww 文件前先看同文件现有 import 写法，不要引入第三方 `ok` 包。
   - nte：上游 `src/` → `nte_combat/`（`src.tasks.onetime.X` → `nte_combat.tasks.X`，`src.combat.` → `nte_combat.combat.`，`src.tasks.daily.` → `nte_combat.tasks.daily.`，`src.interaction.` → `nte_combat.interaction.`，`src.scene.` → `nte_combat.scene.`，`src.char.core.` → `nte_combat.char.core.`），`ok.` → `gpcore.`。本地 vendor 根：`garden_pilot/nte/combat_vendor/nte_combat/`。
   - sp：上游 `src/` 整树 → `sp_engine/`，`ok.` → `gpcore.`。本地 vendor 根：`garden_pilot/sp/vendor/sp_engine/`。
   - ap：上游 `src/` → `ap_engine/`，`ok.` → `gpcore.`。本地 vendor 根：`garden_pilot/ap/vendor/ap_engine/`；素材 `garden_pilot/ap/vendor/assets/`（另有 `ap_engine/tasks/...` 导入名）。
3. 模板素材：ww 模板进 `garden_pilot/ww/engine/assets/templates/`；nte 模板进 `garden_pilot/nte/combat_assets/templates/`（模板查找统一走 `garden_pilot/nte/assets.py`，CLAUDE.md 硬约束）；sp 本批无模板变动；ap 素材进 `garden_pilot/ap/vendor/assets/` 并同步 `ap/assets.py` 能识别的 `char_portraits/index.json` 等。
4. 不接上游的 GUI / 多账号 / 云游戏 / 子会话 / 外部触发任务等（见各节「不适用」）；遵守 CLAUDE.md 的品牌清洗与硬性约束。
5. 修改前先看 `git -C GardenPilot status --porcelain`：工作区**已有其他会话留下的未提交改动**（包括 `garden_pilot/ap/runtime.py`、`ap/selftest.py`、`ap/ui/*.py`、`ap/ui/weekly.py`、`garden_app.py`、`README.md` 等），不要 `git checkout --`/`git reset`/整文件覆盖，只做定向 Edit；不要提交不属于本次的文件。

---

## 3. 鸣潮 ok-ww 清单

上游范围：`v4.0.1..origin/master`。v4.0.2 标签 = `41c879d`（12-27）；其后 11 个提交已上 master 但**尚未发版**。
GardenPilot 接入点：`ww/settings.py`（`prepare_configs` 写 `DailyTask.json` 等）、`ww/bridge.py`（日志/阶段翻译）、`ww/runner.py`、`ww/garden_logic.py`、`modules/ww.py`（`daily` 每日 + `garden` 周常乐园）。引擎实际会跑：DailyTask（按 `Which to Farm`：Cultivation / Tacet / Forgery / Simulation；附加任务 `Check Weekly Garden`、`Merge Echo If discarded > 1000`、`Teleport and Farm 4C Echo`；`Use Echo Box for Daily Echo`，月卡/版本赠礼等）、AutoLoginTask、CultivationTask、FarmEchoTask、MergeEchoTask、TacetTask、DomainTask、GardenTask、EchoBoxMixin、BaseWWTask/BaseCombatTask、AutoCombatTask（角色模式 `mode="character"`）。本地 `ww/engine/src/task/` 已删除 `NightmareNestTask.py`。

### P0 建议先做（低风险、直接对口每天在跑的流程）

| 上游 commit | 内容 | 上游文件 → 本地落点 | 备注 |
| --- | --- | --- | --- |
| `5bdfab6` (#1983) | 周常乐园判定重写：不再只匹配 `6000` 字样，改为解析「(本)游历值 x/6000」/「已达上限」，区分当前游历值与 6000 上限，读不清抛 `RuntimeError` 停手 | `src/task/GardenTask.py` → `ww/engine/src/task/GardenTask.py` | 直接对口 `ww_garden` 和每日的 `Check Weekly Garden`。本地 12-28 在 `ww/bridge.py`/`ww/garden_logic.py` 做过乐园置信度/看门狗修复，核对桥接对新错误文案/日志是否需翻译；别动 `garden_logic.py` |
| `d70fd91` (#1937) | 培养材料名简繁归一比较 | `src/task/CultivationTask.py` | 对口 `Which to Farm=Cultivation Target` |
| `48aa20d` (#1975) | 两行换行的声骸名 + 增加滚动次数 | `src/task/CultivationTask.py` | 同上 |
| `566a870` (#1976) | 打开培养挑战时确认抢先体验提示 | `src/task/CultivationTask.py` | 同上 |
| `a14ba3e` (#1985) | 第 8 张卡被裁切时定位第 5 个奖励 | `src/task/CultivationTask.py` | 同上 |
| `7c9b640` (#1986) | 改用 `game_lang` 判断语言而不是 app UI locale（headless/非 zh_CN） | `src/task/CultivationTask.py`、`src/task/DailyTask.py` | 同上；注意本地 `DailyTask.py` 有旧坐标 `claim_mail` 覆盖，合并保留 |
| `bdd7ca0` (#1972) | 关闭先约电台领奖结算弹窗，避免误报跳过奖励 | `src/task/BaseWWTask.py`、`src/task/DailyTask.py` | `MultiAccountDailyTask.py` 部分不适用；BaseWWTask 本地有 `in_team` 补丁要保留 |
| `142c366` (#1974) | 待领的七日赠礼一次领一个 | `src/task/DailyTask.py` | |
| `3d96776` (#1936) | 登录结束后才弹出的月卡也能补领 | `src/task/AutoLoginTask.py` | |
| `e922da8` (#1922) | 声骸箱子接受英文「Valuables」背包页签 | `src/task/EchoBoxMixin.py` | 对应 `echo_box` 开关 |
| `3d10d04` (#1987) | 修复 F2 战歌重奏第 4 项误点第 5 项、两类首领数量过期 | `src/task/BaseWWTask.py`、`src/task/FarmEchoTask.py` | 对口 Tacet/4C |
| `972dc30` (#1988) | 修复 F2 无音区遗漏新联邦首组导致的序号偏移、末项越界 | `src/task/TacetTask.py` | 对口 `Which to Farm=Tacet Suppression` |

### P1 可选（改动较大 / 依赖新目标配置体系）

| 上游 commit | 内容 | 文件 | 备注 |
| --- | --- | --- | --- |
| `10f05e1` (#1938) | 宝箱图标缩小搜索未命中时用全尺寸再匹配 | `src/task/BaseWWTask.py` | 基础工具，很多刷取任务受益，建议随 P0 一起 |
| `ada0e6a` (#1668) | 副本没走到宝箱时恢复副本流程 | `src/task/DomainTask.py` | 4C/副本路径 |
| `7ec9d6b` (#1968) | 手动声骸融合改进：连续确认、结算后重新全选并停留在融合页 | `src/Labels.py`、`src/task/MergeEchoTask.py`、**新增** `src/task/standard_fusion.py`（206 行）；模板 `assets/templates/echo_fusion_discard_1920x1080_149_134.png`、`echo_fusion_minus_1920x1080_147_72.png` | 对应附加任务 `Merge Echo If discarded > 1000`（`merge_echo`，默认关）；核对 `Labels.py` 本地是否改过 |
| `7f169dd` (#1965) | 4C 刷声骸整合大改：Boss 名称/透明头像选择、F2 传送、战斗配置联动、芬莱克拾取 | `src/Labels.py`、`src/task/BaseWWTask.py`、`src/task/FarmEchoTask.py`、**新增** `src/task/boss_picker.py`（411 行）、`src/gui/TargetEditor.py`、`src/gui/MultiAccountConfigTab.py`；新增 37 张 `boss_picker_*` + 3 张 `guide_*` 模板 | 对应 `farm_4c`（默认关）；`boss_picker.py`/`FarmEchoTask` 依赖 `guide_targets.py`；GUI 文件 GardenPilot 不用，但配置键/默认值要核对 `ww/settings.py` 的 `FarmEchoTask.json` 映射（`Teleport to Boss` 等是否有变化） |
| `1774580` (#1978) | 按图标/名称多选聚落、单选无音区，跳过未开放地图 | **新增** `src/task/guide_targets.py`（289 行）、`src/task/DailyTask.py`、`src/task/TacetTask.py`、`src/Labels.py`、`src/gui/GuideTargetPicker.py` | 上游同提交还改了 `NightmareNestTask.py`（本地已删，跳过）；需检查 `guide_targets.py` 是否依赖 GUI/配置存储，以及 GardenPilot 无该选择 UI 时默认配置行为 |

### 不适用（不要搬）

- `0345484` (#1993) 换声骸主属性超时：`ChangeEchoTask.py`，GardenPilot 未接换声骸。
- `e8dd219` (#1971) <1080p 满协奏环判定：我们固定 1080p。
- `3563500` (#1979) 多账号配置对话框宽度、`MultiAccountConfigDialog.py`/`MultiAccountConfigTab.py` 多账号部分、`MultiAccountDailyTask.py`。
- `41c879d` 锁 ok-script 3.0.35（我们走 gpcore 兼容层，不要动依赖）、`pyproject.toml`/`requirements.txt`/`i18n`。
- `946ffa5` (#1967) 云鸣潮 4C 重启浏览器、`d038f29` (#1958) 云游戏鼠标锁定、`config.py` 仅新增云游戏 `Mouse Lock Mode` 选项、`src/cloud_restart.py`/`src/cloud_compat.py`。
- 新增的 `src/gui/GuideTargetPicker.py` 等 PySide GUI 不进 GardenPilot（仅作了解配置结构）。

---

## 4. 异环 ok-nte 清单

上游范围：`v1.6.3..origin/main`（= v1.6.7 `2526436`，35 提交）。
**重要前提**：本地 `nte/combat_vendor/nte_combat/` 是 **v1.5.12 底子 + 12-22 选择性移植的部分 v1.6.3 文件**，不是完整 v1.6.3；合并前先读本地同名文件确认当前实现，按 diff 手工改，不要直接覆盖整个文件。本地映射：上游 `src/tasks/daily/X.py`→`nte_combat/tasks/daily/X.py`；`src/tasks/onetime/X.py`→`nte_combat/tasks/X.py`（注意本地无 `onetime/` 目录）；`src/tasks/BaseNTETask.py`→`nte_combat/tasks/BaseNTETask.py`；`src/combat/X.py`→`nte_combat/combat/X.py`；`src/interaction/`→`nte_combat/interaction/`；`src/scene/`→`nte_combat/scene/`；`src/char/core/`→`nte_combat/char/core/`；`src/char/custom/`→`nte_combat/char/custom/`；`src/tasks/mixin/`→`nte_combat/tasks/mixin/`；`src/Labels.py`→`nte_combat/Labels.py`；上游 `assets/templates/*` → 本地 `garden_pilot/nte/combat_assets/templates/`。
GardenPilot 接入点：`nte/combat_runner.py`（`run_daily_nte_task` 的 daily/coffee/store/cinema，`run_fish_frenzy_task`、`run_anomaly_*` 等）、`nte/assets.py`、`nte/runtime.py`、`nte/character_center.py`、`nte/combat_vendor/nte_combat/config.py`（`version` 字段仍为 v1.5.12，别当基线依据）。

### P0 建议先做

| 上游 commit | 内容 | 文件 → 本地落点 | 备注 |
| --- | --- | --- | --- |
| `6117e0a` (#505) | 异象追猎领奖后等待队伍恢复的超时设为 `time_out=12`（原来用默认超时，易误报领奖失败） | `src/tasks/onetime/AnomalyHunter.py` → `nte_combat/tasks/AnomalyHunter.py` | 实际只改 1 行（`if self.wait_until(self.is_in_team, pre_action=..., time_out=12):`）；对口 `nte_hunter` |
| `a12ffd9` | 异象界域连续领奖失败上限 `MAX_CLAIM_ATTEMPTS = 3`，失败计数并在成功后清零，达到上限记录警告并 `return False` | `src/tasks/onetime/AnomalyTask.py` → `nte_combat/tasks/AnomalyTask.py` | 对口 `nte_anomaly_domain` |
| `a56b243` (#497)、`b851b1e` (#484)、`24c0e12` | 影院约会：目标名 `_normalize_target`（NFKC+去空白）匹配、找不到时打印 OCR 候选名；识别「完成今日约会 0/1」直接报告成功并返回 `None`；已完成日期返回 `None` | `src/tasks/daily/CinemaDateTask.py` → `nte_combat/tasks/daily/CinemaDateTask.py` | 对口 `nte_cinema`（`run_daily_nte_task(mode="cinema")`）；注意 `7d5b486` 的「跳过选项」已被 `0469797` revert，不要搬 `_open_date_invite` 之外的跳过逻辑；`_open_date_invite` 签名改为返回 bool |
| `48e3f87` (#501)、`7fef0b7` (#502)、`330351f` | 每日领取 F1 活动奖励 / 100 活跃度奖励领取逻辑重写（点领奖框后等面板消失→再点→核对 `f1_activity_claimed` 的 100 框，未确认写入失败原因），活动面板关闭等待不再超时报错 | `src/tasks/daily/DailyClaimTask.py` → `nte_combat/tasks/daily/DailyClaimTask.py`；`src/Labels.py` → `nte_combat/Labels.py`；**新增模板** `box_f1_activity_100_2560x1440_2157_283.png`、`box_f1_activity_claim_2560x1440_465_1056.png` → `garden_pilot/nte/combat_assets/templates/` | 对口 `nte_daily`（`mode="daily"`，已开 邮件/活跃度奖励/环期任务奖励）。本地 `DailyClaimTask.py` 若有自改需手工合；新增 `Labels.box_f1_activity_100`/`box_f1_activity_claim` 要与模板一致 |

### P1 可选

| 上游 commit | 内容 | 文件 → 本地落点 | 备注 |
| --- | --- | --- | --- |
| `de875b5` | 异象巡礼拆分规划/执行，新增 `run_pilgrimage(targets)` 与 `_run_queue`/`_read_reward_budget` | `src/tasks/onetime/AnomalyPilgrimage.py` → `nte_combat/tasks/AnomalyPilgrimage.py` | 主要为日常编排/插件服务；如只跑 `nte_pilgrimage` 收益有限，可随 P0 顺手 |
| `70827e8`、`1f27ff8` | 异环每日按游戏刷新日记录每个子任务成功/跳过，重跑跳过已完成（`_game_day`/`DailyRoutineSuccess` 配置/`重置今日日常记录` 按钮/`already_done` 状态），批量失败向上传播 | `src/tasks/daily/DailyRoutineTask.py` → `nte_combat/tasks/daily/DailyRoutineTask.py` | 与 GardenPilot 12-27 的宿主机层「每日执行流程进度保留与重跑跳过」（`daily-flow-progress` 机制）功能重叠；`nte_routine` 经 `run_daily_routine_task` 运行时需确认不被两套跳过逻辑冲突。可不搬或只搬失败传播 |
| `4371c3a` | 点击时用 `update_mouse_pos(x, y, activate=False)` 同步鼠标位置和目标窗口（替代裸 `MAKELONG(x, y)`） | `src/interaction/NTEInteraction.py` → `nte_combat/interaction/NTEInteraction.py` | 本地 `NTEInteraction` 有 `use_cursor_placement` 防拖拽补丁（True）+ `allow_auto_activate`；只合并 `click_pos = self.update_mouse_pos(x, y, activate=False)` 等必要改动，保留本地方法 |
| `384431f`、`4770147`、`6cfab2a` | 敌人锁定时动态提前结束（`CombatCheck.on_target_enemy` hook）、HUD 偏移复用/999 夜 `DSDUIOffsetMixin` 动态校准 | `src/combat/BaseCombatTask.py`、`src/combat/CombatCheck.py`、**新增** `src/tasks/mixin/DSDUIOffsetMixin.py` → `nte_combat/tasks/mixin/DSDUIOffsetMixin.py` | 前者对所有战斗任务可选；后者是 999 夜活动界面特定，低优先，搬则注意 `combat/BaseCombatTask.py` 本地版本可能已有差异 |
| `2526436` + `5ffbade`/`d69e199`/`6fb0959`/`1bbbc0a` (#506) | 队伍自动匹配预设（按出战阵容匹配 impl）、角色工厂统一实例化入口、持久化到数据库 | `src/char/core/CharFactory.py`、`src/char/custom/CustomCharDb.py`、`src/char/custom/CustomCharManager.py`、`src/combat/BaseCombatTask.py`、`src/ui/TeamManagerTab.py` | 需与 GardenPilot `nte/character_center.py`/`character_center_ui.py` 的队伍管理和外置角色/工坊安装配合，改动大，可选；不搬则不动这 5 个文件 |
| `8a07719`、`b99ebcb` | 场景队伍状态变更检测；键盘映射侧键支持 | `src/scene/NTEScene.py`；`src/interaction/keyboard_layout.py` | 低优先 |
| `e8dd219` 同类的 `a48fff3` | 仅 debug 任务队伍扫描 | `src/tasks/debug/DebugCharTask.py` | 不搬 |

### 不要搬 / 不适用

- `ea43725`/`1f27ff8` 里的 ok-script 3.0.32/3.0.33 依赖升级（走 gpcore）。
- `7d5b486`（已 revert 的影院跳过选项）、`0469797`（revert）、其它 CI/文档/`i18n`/`pyproject`/`requirements`/`uv.lock`。
- `976dc30`? 无——ww 的；nte 的 `ok_templates/` 不进 vendor。

---

## 5. 白银之城 ok-sp 清单

上游范围：`ed751e3..origin/main`（64 提交；v0.0.40 = `92ec6e8`，main = `1ca0b56`）。**本批没有模板/资产改动**（`assets/`、`templates.sha256` 都未变）。
本地 vendor = 12-27 整包同步到 `ed751e3` 后重新落回了本地补丁（§7）。上游路径 `src/…` 对应本地 `garden_pilot/sp/vendor/sp_engine/…`，导入已改写为 `sp_engine.`/`gpcore.`。
GardenPilot 接入点：`modules/sp.py`（`sp_daily` + `sp_training`/`sp_estate`/`sp_mail`/`sp_roam`/`sp_detective`/`sp_reputation`/`sp_achievement`/`sp_coffee`/`sp_hotel`/`sp_weekly_review`/`sp_training_preview`）、`sp/runtime.py`（`daily_unified_config`/`coffee_config`/`hotel_config`/`weekly_review_config`）、`sp/settings.py`、`sp/launcher.py`、`sp/tasks.py`、`sp/ui/*`。

### P0 建议先做

| 上游 commit | 内容 | 主要涉及文件（上游 → 本地同名） | 备注 |
| --- | --- | --- | --- |
| `942056e` (#603) + `bba7277` (#552) | **网络重连时所有任务先松手等待，恢复后接着做**：新增 `src/daily_flow/reconnect.py`（142 行，`task_clock` 等）、`frame_gate.py`（新增 `read_frame`，`gate.resumed` 时重置帧状态）；`launcher.py`、`orchestrator.py`、`activities.py`、`battle_mode.py`、`mode_prompt.py`、`daily_flow/modules/` 下 `combat.py`(+50)、`daily_training.py`、`estate.py`、`estate_assist.py`、`gift.py`、`hotel*.py`、`qte.py`、`reward_cycle.py`、`reward_ui.py`、`street_hunt.py`、`training_goal.py`、`training_nav.py`、`training_return.py`、`training_run.py`、`weekly_review_runner.py`(+60)、`bounty.py`、`coffee_idle.py`、`key_watch` 等 40+ 文件；`child_session_runtime.py`/`child_title.py` 部分不适用 | 稳定性大项，建议独立一批。牵涉面广，需先合 `reconnect.py`/`frame_gate.py` 基础，再逐文件套用并把 §7 的本地补丁（estate_live/launcher/training_run/combat/coffee/activities/failure 等）回放 |
| `1769a8b` (#566) | **一键日常的自动历练支持按培养目标选副本**：`daily_flow/modules/daily_training.py`(+146)、`training_goal.py`(+40)、`training_options.py`、`training_run.py`、`consumption_plan.py`、`daily_checkpoint_runtime.py`、`daily_order.py`、`daily_presets.py`、`failure.py`、`roam_runner.py`、`tasks/DailyUnifiedTask.py`、`tasks/TrainingTask.py`、`consumption_ui.py`、`daily_extended_ui.py`、`daily_preset_dialog.py` 等（GUI 文件 `consumption_ui`/`daily_extended_ui`/`daily_preset_dialog`/`look/desk.py` 我们不接） | GardenPilot 12-27 自写了 `sp_engine/daily_flow/modules/garden_training.py::DailyTrainingGoalAll`（`DailyUnifiedTask.build_modules` 在 `training_by_goal` 时用；上游 main 已不支持旧 daily 选副本）。移植后改为走上游实现、删除/精简本地下子类，并同步 `sp/runtime.py` 映射与 `tests/test_sp_training.py`；保留本地 AUTO 倍率补丁（`training_run.py` 的 `AUTO`/`_gp_auto_cost`/`run_training`/`run_rounds`） |
| `3850977` (#574) | 历练认出单排双倍奖励、补查小窗口结算文字 | `daily_flow/modules/training_vision.py`、`training_run.py` 等（见 `git show --stat 3850977`） | 对口 `sp_training`；`training_vision.py` 本地有宽幅读精力补丁、`training_run.py` 本地补丁多，手工合 |
| `ba4d137` (#596)、`43c5e01` (#585) | 站在亮地面上也能认出正在战斗；图案线条细/光环颜色淡的绝技亮着也认得出 | `daily_flow/modules/fight_icon.py`、`combat.py` 等 | 对口历练/战斗；`combat.py` 本地有 `_training_counter`/`training_visible(features)`/`check_foreground`/`prepare_foreground` 等补丁，需手工合 |

### P1 可选（按价值从高到低）

| 上游 commit | 内容 | 主要文件 | 备注 |
| --- | --- | --- | --- |
| `44f5674` (#547) | 一键日常结束后按授权把足迹补到 100：新增 `src/daily_flow/roam_runner.py`(264)、`modules/roam_list.py`(161)；大改 `roam_topup.py`、`modules/roam.py`(+189)、`pc_cycle.py`、`reward_cycle.py`、`estate_live.py`、`extras.py`、`daily_checkpoint_runtime.py`、`failure.py`、`daily_presets.py`、`tasks/DailyUnifiedTask.py` | `sp/settings.py` 目前没有「足迹补到 100」类授权项，需要新增设置 + UI 复选框 + `sp/runtime.py` 写映射；`roam_topup.py` 的只读建议流程被重构，注意与现有漫游流程兼容 |
| `b3a540f` (#571) | 足迹礼盒未核验就中断时，下次运行先只读核对这一笔，不再一直锁住漫游 | `modules/roam.py`、`roam_topup.py` 等 | 需 `git show --stat b3a540f` 确认全部文件；漫游稳定性 |
| `eee71b2` (#548) | 城市地产领取待核验时，安全退回后继续一键日常 | `tasks/DailyUnifiedTask.py`、`estate_runner.py`、`estate.py` 等 | 对口 `sp_estate`；注意 `estate_run.py` 本地 `ESC_RETRIES=2` 与 `estate_live.py` 后台键鼠补丁 |
| `b4e5886` (#600)、`dbf9a86` (#584) | 声望/成就翻页残留记录回主菜单自动归档不再挡追加任务（`modules/menu_rewards.py` +100、`modules/roam.py` 等）；过滤主菜单声望等级底纹，避免 43 误读成 843 | `modules/menu_rewards.py`、`roam.py` 等；#584 文件见 `git show --stat dbf9a86` | 对口 12-27 新加的 `sp_reputation`/`sp_achievement`；12-28 本地记录过「SP 声望 OCR」修复，先核对是否重复 |
| `3a022dd` (#589) | 没买付费行令的玩家领完侦探行令后只点「确认」关弹窗，不再停住 | `daily_flow/actions.py`、`click_policy.py`、`contracts.py`、`modules/detective_reader.py`、`pc_cycle.py`、`pc_ui.py`、`reward_cycle.py`、`reward_types.py` | 对口 `sp_detective`；`pc_cycle.py` 本地有 `leave_with_retry` 补丁 |
| `69e1234` (#609) | 空闲行程上限不是 300 的账号也能读余额领奖 | `daily_flow/reward_budget.py`、`modules/idle_balance.py`、`coffee_reward.py`、`training_run.py` 等 | 对咖啡自动领取、历练 AUTO 余额读取相关；本地 `reward_budget.py`/`coffee_reward.py` 补丁多，需手工合 |
| `7d4364b` (#597)、`cd69a17` (#581)、`e8932c1` (#553)、`bea0a61` (#551) | 旅馆：四层速刷领完宝箱稳退、靠墙领箱转正找不到门标换角度、找门先看一圈、房号/难度读不清先转视角 | `modules/hotel.py`(+191)、`hotel_wait.py`、`hotel_walk.py`、`hotel_sight.py`、`hotel_special.py`、`hotel_reward.py`、`hotel.py` 等 | 对口 `sp_hotel` |
| `d28d46b` (#606) | 骑着马也能启动任务，不再报「未确认战斗的简化模式设置」 | `daily_flow/battle_mode.py`、`key_vision.py`、`modules/pc_ui.py` | 本地 `battle_mode.py` 有 `_paths` 补丁，小改 |
| `4d8675b` (#554) | 后台松开按键/鼠标键时只发给按下时的那个窗口 | `estate_live.py` 等（见 `git show --stat 4d8675b`） | 本地 `estate_live.py` 自己改成了 `post_click`/`post_key`（PostMessage），先核对是否已覆盖/是否冲突 |
| `2605336` (#583) | 游戏启动失败时说明怎样手动打开/检查窗口 | `game_start.py`、`launcher.py`、`daily_flow/failure.py` 等 | 本地 `sp/launcher.py` 与 vendor `launcher.py`（保留 `start_game`/`install_task_entry`）有定制，低优先 |
| `1456cf2` (#544) | 新界面点开「自动重案回顾」不再闪退 | `look/` 新界面相关 | 我们 `sp_weekly_review` 走 `WeeklyReviewTask`，多半不适用，确认后跳过 |

### 不适用 / 不要搬

- 红藤秘弈一大批：`a805b3e`(#531)、`9163931`(#569)、`ce20213`、`665a8e6`、`79341dc`、`dcb274b`、`d13a8bb`、`7a379bd`、`70cb8f7`、`9efdd48`、`c98b3c3`、`d4d39921`、`ff02609`、`bd36c8d`、`7d4...`、`bba7277` 的红藤部分、`1ca0b56`(#618 上一局商店记录)、`vine_*`/`vine_engine/highscore.py` 等（GardenPilot 未接红藤）。
- 自动采集：`d6cefb4`(#602)、`modules/gather.py`/`gather_routes.py`/`gather_walk.py`、`tasks/GatherTask.py`、`modules/key_watch.py` 相关（新功能，未计划接入）。
- 创意工坊/打轴/小地图/录像：`fdf2268`、`3a8cd13`、`80d082a`、`5af26f6`、`5758185`、`axis_*.py`、`workshop*.py`、`look/workshop.py`、`look/axis_preview.py`、`daily_flow/minimap_lock.py`、`1aa2735`、`exploration/calibrate.py`/`chest_read.py`/`chest_view.py`、`2e3548f`/`994df7d`/`5e533fd` 等离线实验。
- 子会话 `5762168`(#578)、在线更新 `98d13d6`(#579)、连接面板文案 `c683cec`、日志小窗 `b551c66`(#550)、测试/文档/CI（`9b2db22`、`3d2342d`、`f36bd0a`、`a934b3f`、`2773bae`、`ff42b70`、`90d6ca9`、`f6ea28d`、`https...` 等）。

---

## 6. 蓝色星原 ok-ap 清单

上游范围：`v0.11.7..origin/main`（61 提交；main = v0.12.3 `189889d`）。
本地 vendor：`garden_pilot/ap/vendor/ap_engine/`（上游 `src/` → `ap_engine/`），素材 `garden_pilot/ap/vendor/assets/`。
GardenPilot 接入点：`ap/engine_config.py`（`TASK_CLASSES`：`ap_daily`→`daily_task.DailyTask`、`ap_home_daily`→`home_daily_task.HomeDailyTask`、`ap_commission_daily`→`commission_daily_task.CommissionDailyTask`、`ap_claim_daily`→`claim_daily_task.ClaimDailyTask`、`ap_home_order`→`home_order_task.HomeOrderTask`；`ONETIME_TASKS` 还注册了 `home_hatch_task.HomeHatchTask`、`home_incubate_task.HomeIncubateTask`、`seed_shop_task.SeedShopTask`、`home_inventory_task.HomeProductionTask`）、`ap/runtime.py::task_configs`、`ap/settings.py`、`ap/tasks.py`、`modules/ap.py`、`ap/ui/*`、`ap/launcher.py`、`ap/assets.py`。

### 主题一：家园整体重构（改动最大，单独一轮评估）

上游把家园终端/调度器/规划器重写了：

- `e8aae32` (#391) 重构家园终端；`1a3b506` (#407) 高级家园每日与重构家园终端调度器。**删除** `src/tasks/onetime/home_order_task.py`、`src/tasks/onetime/seed_shop_task.py`、`src/tasks/onetime/home_hatch_task.py`；**新增** `src/tasks/daily/daily_queue.py`、`src/tasks/daily/home_config.py`、`src/tasks/home_production.py`、`src/data/home_seeds.py`、`src/data/home_tabs.py`、`src/home/building_session.py`、`src/home/farm_hut.py`、`src/home/market.py`、`src/home/sales.py`、`src/home/seed_plan.py`、`src/home/seed_shop.py`、`src/home/travel.py`、`src/home/optimization/`（14 个文件的求解器包）、`src/image/home_farm_hut.py`、`src/image/home_sales.py`、`src/gui/home_daily_tab.py` 等。
- 与现有流程直接相关的修复（如只挑单点，优先这些）：
  - `931b44b` 普通订单材料不足自动刷新（`src/home/orders/board.py` +212；GardenPilot 12-24 自写过 `Card.refresh_button` 坐标、`OrderBoard.refresh_infeasible`、`home_order_task._process_orders` 3 轮 scan→fulfil→refresh，可对比替换）
  - `73182dc` (#431) 订单看板从下排打开先滚回首排；`1c29f57` (#406) 订单库存条斜杠误识别，按最大有效需求备货；`8e9cf79` 订单看板图标尺寸/倾角
  - `c2def12` 统一多尺度星级识别（`src/image/home_items.py`、`src/home/...`）；`babc5db` 放宽背包左侧半透明页签栏暗度阈值
  - `a171b5e` 收紧建筑队列折角识别并排除非详情页，修复收菜误按 Esc 超时；`31ca27b` (#419) 生产规划预算提高至 1.5 秒并修正降级缺料/失败归因；`f65209d` 延长家园一键领取循环超时；`598e589` (#396) 处理元素微粒上限确认弹窗；`f353972` (#400) 进入建筑前等待危机讨伐通知消失
  - `a9c27d2`、`fe3635b` 耕作小屋多作物支配偏序轮选/存取容错（`home/farm_hut.py`、`image/home_farm_hut.py`）
  - `735...` 其余见 `git log --oneline v0.11.7..origin/main -- src/home src/tasks/onetime/home_daily_task.py`
- **桥接改造要求**：整块同步后 `ap/engine_config.py` 的 `ap_home_order`/`SeedShopTask`/`HomeHatchTask` 映射会失效（类被删），`ap/runtime.py::task_configs` 里 `SeedShopTask`/`HomeOrderTask`/`HomeDailyTask` 的键名与开关也要按新任务体系重写（`daily_task.py` 新默认值：`家园每日`/`孵化奇波` 为 True，新增 `src/core/config_migration.py` 的 `migrate_home_daily`）；`ap/settings.py`/`ap/ui/home.py` 的买种子/订单选项映射到新配置（`home/seed_shop.py`、`home_config.py` 等）。同时保留 §7 本地 AP 补丁。
- 新能力（按行情制作出售、高级家园每日、耕作小屋、孵蛋、家园规划 npz 离线数据 `assets/data/home_planner.npz`/`home_planner_meta.json`、`assets/lang/home_sales.json`、`assets/kibo/special/*`）是否接入需产品确认，GardenPilot 当前只暴露「家园每日 / 一键家园订单 / 自动买种子 / 自动添加种子 / 闪亮奇珍」。

### 主题二：可直接搬的小改动

| 上游 commit | 内容 | 文件 → 本地落点 | 备注 |
| --- | --- | --- | --- |
| `06ee234` | 统一 `handle_confirm` 确认弹窗与「不再提示」勾选处理 | `src/core/base_game_task.py`(+141)、`src/core/base_mixin/_typing.py`、`ui_mixin.py`、`map_mixin.py`、`tasks/onetime/claim_daily_task.py` 等 | 让每日收菜的确认弹窗更稳；依赖新 `BaseGameTask` 方法，可连同 `claim_daily_task.py` 一起搬（其 diff 只是把 `confirm_button_2/3` 换成 `confirm_dialog_action`/`handle_confirm`）；`home/*`/`chiyo`/`kibo`/`skip_dialog_task` 的改动随各自模块，不硬凑。注意本地 `claim_daily_task` 我们只传 `删除已读邮件=False` |
| `d32bbb8` | 从游戏资源提取角色/皮肤透明头像，支持星临者默认战斗照片 | `src/data/char_templates.py`、`src/image/team_portraits.py`；`assets/char_portraits/*.webp`（新增约 33 个，如 `default_femalehead3.webp`、`default_malehead3.webp`、`tex_icon_hero_*.webp`）以及 index/索引数据（看 `git show --stat d32bbb8` 是否改 `assets/char_portraits/index.json`） | 对口 AP 脚本战斗的队伍三槽识人（认不出会抛 `CombatTeamError` 停脚本战斗）；素材进 `ap/vendor/assets/char_portraits/`，同步 `ap/assets.py` 查找与 `ap/selftest.py` |
| `82f46f5` (#418)、`aa91a7c` (#432)、`67cfc7d` (#427)、`7063ef8` (#425) | 登录时确认 Intel CPU 兼容性提示、登录识别区域被左右黑边遮挡时诊断、登录识别丢弃取消/切换截图的结果、启动派发前/就绪前重检取消 | `src/patches/start_login_page_patch.py`(+110)、`src/patches/task_login_patch.py`、`src/account/login.py` 等（以 `git show --stat` 为准） | GardenPilot 的 `ap/launcher.py` 是自写启动+登录页识别（内置模板 + 点击「开始旅程」），vendor 的登录补丁也可能被 engine 任务调用；先确认哪条路径会碰到 Intel 提示，再决定是否搬 |
| `09436dc` | 扩大活动委托入口按钮 OCR 区域（日文服漏检） | `src/tasks/onetime/commission_daily_task.py`（3 行） | 中文服基本无感，低优先，可跳过 |
| `433424b`、`97a28f7` (#388) | 战斗方案优先级列表 + 方案管理界面重构 + 显示所选方案信息 | `src/gui/combat_tab.py` 等 | GardenPilot 不暴露战斗方案管理（用默认 `DefaultScheduler` + `chars` 三槽）；GUI 不搬，若 `Combat` 数据层有变化再看 |
| `2e1165a` | 取帧前自动还原最小化的本机/子会话游戏窗口 | `src/patches/window_capture_patch.py` 等 | GardenPilot 自身用 WGC/PrintWindow 抓帧，除非走 vendor 抓帧才需要，评估 |
| `739ee92` (#404) | 狩猎盛典引导、首领转场和试炼判定，优化修行选择（`chiyo_task.py`） | `src/tasks/onetime/chiyo_task.py`、`src/image/chiyo.py` 等 | 限时活动任务，GardenPilot 未接入，**不搬**（仅记录，不是周常） |

### 不适用 / 不要搬

- 超级队列与 AI Agent 抓闪：`0cbda04`、`8aaf7ca`、`a5cfca6`、`eb56a41`、`433424b` 队列部分、`src/super_queue/*`、`src/super_queue/shiny_agent/*`、`src/gui/agent_settings.py`、`src/gui/super_queue_tab.py`、`src/tasks/onetime/super_queue_task.py`、`src/tasks/queue_members.py`。
- 触发器停用：`71ef0e2`、`src/core/trigger_suspension.py`、`src/patches/trigger_suspension_patch.py`（GardenPilot `engine_config.build_engine_config()` 的 `trigger_tasks: []`，没开触发器）。
- 新任务：`98f46d6` 自动帕米邮局 `src/tasks/onetime/pami_post_task.py` + `src/image/pami_post.py`、`shiny_treasure_task.py`/`home/shiny_treasure.py`、`kibo_hut_lock_task.py`（奇波小屋）、`home_hatch_task`（已删）、孵化/孵蛋任务（`HomeIncubateTask` 只传 `孵化带特殊标志的蛋=False`，不启用）。
- 路线/巡游/巡逻：`a5cfca6`、`route/*`、`patrol/*`、`tools/*`、`web/*`。
- 生命周期/子会话/云游戏：`66e40c8` `src/core/game_lifecycle.py`(821)、`src/core/game_process.py`、`src/interaction/child_session*.py`、`src/patches/child_session_patch.py`、`95b4a50`/`b24aef9`/`c5b9edd`/`f431aa2`/`3c5f64a` 等。
- 多账号（`account/store.py`、`account_config_tab.py`、`support_multi_account` 等）、i18n、GUI（`combat_tab.py`、`home_terminal_tab.py`、`home_daily_tab.py`、`home_item_grid.py`、`workshop_*`、`patrol_tab.py`、`route_tab.py` 等）。
- 交互层 `require_input` 守卫（`game_interaction.py`/`mouse.py`/`key.py`/`framework_override_mixin.py` 的 `require_input("scroll")`、`runtime_mixin.long_press_drag`）只服务于触发器停用/新任务；除非搬需要它们的新功能，否则不必动（`framework_override_mixin.find_one` 本地补丁不受影响）。
- `config_migration.py`：只有跟随家园重构才需要；`4c53395` 资源同步工具、`a7eb61a` opencv/numpy 升级（不要动依赖）。

### 蓝色星原「周常」确认结论（留给后续）

- 上游 ok-ap 目前**没有**「危机讨伐」「往日残影」的玩法自动化。全仓库搜「往日残影」0 命中；「危机讨伐」只作为家园里左侧通知遮挡物被识别与规避（`src/image/raid_notice.py`、`home/hatch.py`、`home/incubate.py`、`home/seed_shop.py`）。`v0.11.7..origin/main` 与 `origin/dev` 都没有相关提交。
- 上游唯一「周」相关：`ClaimDailyTask`（每日收菜）会顺带领「日常/周常活跃」奖励（`active_weekly_check`/`active_weekly_claim_task`/`active_weekly_exclamation_mark`，`src/data/feature_list.py`），v0.11.7 已有，本批未改周常逻辑；家园新出售系统 `home/sales.py`/`market.py` 有每周 1000 万出售上限（经营规则）；超级队列有每周定时（未接入）。
- 所以 AP 周常页（`garden_pilot/ap/ui/weekly.py` 占位）没有上游现成实现可搬，要接需自研或等上游。

---

## 7. 本地补丁 / 冲突提醒（移植时必须保留或手工合并）

### ww（`garden_pilot/ww/engine/`）
- `src/task/BaseWWTask.py`：本地 `in_team` 适配游戏 4.0 三格全显数字（12-24 本地补丁）——合 `bdd7ca0`/`3d10d04`/`7f169dd` 对 BaseWWTask 的改动时保留。
- `src/task/DailyTask.py`：`claim_mail` 为本地旧坐标覆盖版；`ww/settings.py::prepare_configs` 往 `DailyTask.json` 写自定义键 `GardenPilot Skip Steps` 等并 `pop` 掉部分键——升级 DailyTask 后核对这些键仍被使用。
- `NightmareNestTask.py` 本地已删除（engine 注册也去掉）；上游 #1978 对该文件的改动跳过。
- `ww/bridge.py` 的日志/阶段翻译、`ww/daily_page.py` 的 farm 目标展示、`ww/garden_logic.py` 状态机如出现新日志/新配置键需同步；改 vendor 后同步 `ww/selftest.py`、根 `selftest.py`。
- 模板只复制用到的（P0 无新模板；P1 按条目复制到 `garden_pilot/ww/engine/assets/templates/`）。

### nte（`garden_pilot/nte/combat_vendor/nte_combat/`）
- 基线不齐：v1.5.12 + 12-22 部分 v1.6.3 文件；**按本地文件做 diff，不要整文件覆盖**。
- `interaction/NTEInteraction.py`：本地 `use_cursor_placement=True` 防拖拽、`allow_auto_activate` 等（`combat_runner.py` 会设置 `NTEInteraction.allow_auto_activate = False`）。
- `tasks/daily/DailyClaimTask.py` 可能已有本地重写（12-22 记录“本地重写领奖”）；合 #502 前先读本地实现。
- `combat/BaseCombatTask.py`、`char/`、`ui/` 与 GardenPilot `nte/character_center.py` 的定制相关，不搬 #506 就不要动。
- 模板统一放 `garden_pilot/nte/combat_assets/templates/`，通过 `nte/assets.py` 查找（CLAUDE.md 约束）；改完跑 `nte/selftest.py`。

### sp（`garden_pilot/sp/vendor/sp_engine/`）
本地补丁（12-27 整包同步后重新落回，上游本批改动覆盖了其中很多文件，必须逐文件合并）：
- 路径/兼容：`_paths` 补丁（`journal`/`local_profile`/`daily_resume`/`char_recog`/`battle_mode`/`vine_resume`/`weekly_review`/`gacha`/`axis`/`estate_window` 等）、`config.py`（`my_app`）、`windows.py`/`wgc_compat`、`preview.py` 无头守卫；`launcher.py` 保留 `start_game`/`launcher_path`/`install_task_entry` + 上游 `enter_game`；`child_title.TITLE_ENTRY_TASKS` 加 `WeeklyReviewTask`。
- 后台输入：`estate_live.py`（`post_click`/`post_key`/`check_foreground`/`prepare_foreground` 等）、`estate_input.py`、`estate_run.py`（`ESC_RETRIES=2`）、`pc_cycle.py`（`leave_with_retry`）。
- 咖啡/奖励：`coffee.py` 亮态阈值 190、`activity_nav`/`estate_live` manual_check、`reward_budget.py`（`AUTO_CLAIMS`/`AUTO_IDLE_MAX_CLAIMS=75`、`claim_allowed` 哨兵）、`activities.py`（`_play auto_count`）、`ActivityTask.py`、`failure.py`（自动领取完成文案 known_cause）。
- 历练：`daily_flow/modules/garden_training.py::DailyTrainingGoalAll`（本地新增文件，上游无）、`training_vision.py`（宽幅读精力）、`training_targets.py`（`_list_balance`）、`training_run.py`（`AUTO`/`_gp_auto_cost`/`run_training`/`run_rounds`/`_entry_balance`/`_entry_energy_ok`/2 秒补读/`PREVIEW_ONLY`/`TrainingPreview`）、`daily_training.py`（三种执行器处理 `TrainingPreview`）、`training_reward_vision.py`（`GLOW_BOX`/`SIDE_BOX`/右箭头）、`training_reward_search.py`（`AIM_RETRY_CAP`）。
- 战斗：`combat.py`（`_training_counter`/`training_visible(features)`/Player `training_features`/training 战后两帧提前返回/首提示立即取下一帧/`check_foreground`/`prepare_foreground`）。
- **sp_engine 跑在 GardenPilot 同进程，改完必须重启 GardenPilot 才生效。**

### ap（`garden_pilot/ap/vendor/ap_engine/`）
- `core/base_mixin/framework_override_mixin.py::find_one`：本地补丁把 `x/y/to_x/to_y/width/height` 折算成 `box_of_screen`（上游本批**没有**动 `find_one`，只加 `require_input("scroll")` 导入和调用——不需要新增函数就不要搬那两行）。
- `interaction/game_interaction.py`：本地后台点击照抄 NTEInteraction 思路（`try_activate` → 光标停靠 `_move_cursor_to` → `CLICK_SETTLE=0.035` → 补 `WM_MOUSEMOVE` → `WM_LBUTTONDOWN`/`UP` 同坐标 → `CLICK_RESTORE_DELAY=0.1` 恢复；`use_cursor_placement=True`）；`interaction/mouse.py`：`ensure_foreground` 3 秒三手段重试；本批上游给 `game_interaction.py`/`mouse.py`/`key.py` 加 `require_input` 守卫，若搬需引入 `interaction/key.py` 新函数并保留本地补丁。
- `tasks/onetime/commission_daily_task.py`：`_enter_event` 结算页「不领取奖励」体力未扣 3 秒后抛 `TimeoutError`；`_fight_commission` 捕获 `InputFocusError` 下一帧重试。
- 家园/订单：`home/orders/board.py`（`_row` 整页交完向下滚 -15、`Card.refresh_button` 坐标 `((x+96)/1920,(y-102)/1080)`、`OrderBoard.refresh_infeasible`）、`tasks/onetime/home_order_task.py`（`_process_orders` 最多 3 轮 scan→fulfil→refresh）。
- 桥接：`ap/engine_config.py`（`TASK_CLASSES`/`ONETIME_TASKS` 目前引用 `HomeOrderTask`/`SeedShopTask`/`HomeHatchTask`——上游已删除这三个文件）、`ap/runtime.py::task_configs`（写 `DailyTask`/`HomeDailyTask`/`HomeIncubateTask`/`SeedShopTask`/`CommissionDailyTask`/`ClaimDailyTask`/`HomeOrderTask` 配置块；`ClaimDailyTask` 固定 `"删除已读邮件": False`）、`ap/settings.py`、`ap/ui/home.py`、`ap/ui/daily.py`、`ap/assets.py`、`ap/launcher.py`（自写启动/登录，不走 vendor launcher）。
- 注意：`ap/runtime.py`、`ap/selftest.py`、`ap/ui/*.py` 当前工作区已有未提交修改（其他会话），编辑前先看 diff，别覆盖。

---

## 8. 验证要求

工作目录 `C:\Users\Administrator\Desktop\GardenPilot\GardenPilot`，venv 在 `..\.venv`：

```powershell
cd C:\Users\Administrator\Desktop\GardenPilot\GardenPilot
$env:QT_QPA_PLATFORM = 'offscreen'
..\.venv\Scripts\python.exe -m compileall -q garden_pilot garden_app.py run_garden.py
..\.venv\Scripts\python.exe -c "import garden_app"
..\.venv\Scripts\python.exe selftest.py            # 期望输出「离线自检通过」，退出码 0
```

- 各模块自检：`garden_pilot/ww/selftest.py`、`garden_pilot/nte/selftest.py`、`garden_pilot/sp/selftest.py`、`garden_pilot/ap/selftest.py`；SP 相关单测 `tests/test_sp_training.py`、`tests/test_sp_title_entry.py` 等（用 `..\.venv\Scripts\python.exe -m pytest ...`）。
- 有意改动 vendor 后需刷新重构基线：`..\.venv\Scripts\python.exe -m garden_pilot.selftest_refactor --update`（更新 `tests/golden/refactor_baseline.json` 中 `frozen_trees` 等摘要；只在自己改动引起的漂移上执行，别把别人未提交改动的漂移混进来——先看清 diff）。
- 不要往真实 `config/*/engine` 写测试数据；探针/自检写到临时目录或桩掉 `load/save`（参考各模块既有 selftest 写法）；`config/sp/engine/configs/*.json` 等探针残留应保持/复位为 `{}`。
- 重启要求：GardenPilot 已运行的话，SP/AP/ww 引擎同进程，改完需重启宿主进程（不要擅自杀用户进程，提示用户或按既有流程）。
- 离线自检通过不等于实机通过：本次交接所有条目均**未实机验证**；涉及游戏窗口的改动（历练、战斗、家园、登录）需要用户实机复跑确认。
- 不要提交/推送（用户自己决定）；若被要求提交，注意推送需 SDKDNS 代理 127.0.0.1:7890 + `-c http.sslBackend=openssl`，同时工作区有其他会话的改动，只 add 自己的文件。

---

## 9. 建议的提交/施工拆分

1. **ww-p0**：`5bdfab6`、`d70fd91`、`48aa20d`、`566a870`、`a14ba3e`、`7c9b640`、`bdd7ca0`、`142c366`、`3d96776`、`e922da8`、`3d10d04`、`972dc30` + 顺手 `10f05e1`、`ada0e6a` → 跑 ww 自检 + 根 selftest，查 `ww/settings.py`/`ww/bridge.py` 映射。
2. **ww-p1（可选）**：`7ec9d6b`（融合，含 2 模板）、`1774580`+`7f169dd`（目标配置体系，含 `guide_targets.py`/`boss_picker.py`/`standard_fusion.py` + 模板，评估 GUI/配置依赖后再做）。
3. **nte-p0**：`6117e0a`、`a12ffd9`、`a56b243`+`b851b1e`+`24c0e12`、`48e3f87`+`7fef0b7`+`330351f`（含 2 张模板与 `Labels.py`）→ 跑 nte 自检 + 根 selftest。
4. **nte-p1（可选）**：`de875b5`、`4371c3a`、`384431f`，其余不搬。
5. **sp-p0a（历练/战斗）**：`1769a8b`（按培养目标选副本，删本地 `garden_training.py::DailyTrainingGoalAll` 前先确认无其他引用）、`3850977`、`ba4d137`+`43c5e01`，保留本地 AUTO/后台键鼠补丁 → sp 自检 + `tests/test_sp_training.py` + 根 selftest，更新 golden 基线。
6. **sp-p0b（重连）**：`942056e`+`bba7277` 单独一批，先 `reconnect.py`/`frame_gate.py` 再逐文件，重点回归 `sp/selftest.py`、`tests/test_sp_*.py`、`selftest_flow.py`。
7. **sp-p1（按需）**：`44f5674`+`3a022dd`+`b3a540f`/`eee71b2`/`b4e5886`/`dbf9a86`/`69e1234`/旅馆四个 commit/`d28d46b`/`4d8675b`/`2605336`。
8. **ap**：先做 §6 主题二里独立的小改动（`d32bbb8` 头像素材、`06ee234` handle_confirm、登录补丁按需），家园重构单独立项评估（涉及桥接/设置/UI 重写与本地订单补丁迁移）。

---

## 10. 移植结果（2026-12-28 11:45 更新）

**已完成（P0 全部 + sp 重连）**，离线验证通过，尚未实机验证：

- **ww**：`v4.0.1..a14ba3e` 合入 `BaseWWTask`/`CultivationTask`/`DailyTask`/`AutoLoginTask`/`DomainTask`/`FarmEchoTask`/`TacetTask`/`EchoBoxMixin`（`BaseCombatTask`/`ChangeEchoTask`/`MultiAccountDailyTask` 按不适用跳过）。乐园判定 `5bdfab6` 未直接套用上游 `GardenTask.py`：本地 `GardenTask` 与宿主 `GardenRunner` 共用 `ww/garden_logic.py`，改在 `garden_logic.py` 补「已达上限/Limit Reached」、游历值标签同行校验与结算页多统计过滤，并加了 `tests/test_ww_rewards.py` 回归。本地 `read_reward_slot`、先约电台展示弹窗、`in_team` 补丁保留。
- **nte**：`6117e0a`、`a12ffd9`、`a56b243`+`b851b1e`+`24c0e12`、`48e3f87`+`7fef0b7`+`330351f` 合入；新增模板 `box_f1_activity_100_2560x1440_2157_283.png`、`box_f1_activity_claim_2560x1440_465_1056.png`，并从上游补回缺失的 `f1_activity_claimed_2560x1440_885_297.png`；`nte/assets.py` 新增 `COMBAT_ASSETS`（`combat_runner` 改用它）。
- **sp**：`1769a8b`（按培养目标选副本，`garden_training.py::DailyTrainingGoalAll` 已删除，`sp/runtime.py` 只勾培养目标时传空清单/`[]`）、`3850977`（单排双倍/小窗结算）、`ba4d137`+`43c5e01`（战斗识别/绝技图标）合入；`942056e`+`bba7277` 网络重连合入（新增 `daily_flow/reconnect.py`，52 个上游改动文件中适用的全部合入；排除 `vine_*`/`axis_play`/`AxisTask`/`gacha/importer`/`AssistTask`/`AutoEstateTask`/`StoryTask`/`child_session_runtime`/`child_title`，本批无模板变更）。§7 的本地补丁（AUTO 倍率、宽幅精力、后台键鼠、`ESC_RETRIES`、咖啡阈值、`AUTO_CLAIMS` 等）均保留；另一会话加入的旅馆入场精力检查（`hotel_reward.entry_energy` 等）已在重连后的新流程上合并并通过测试。
- **ap**：`d32bbb8`（透明头像 webp×29 + `index.json`，`char_templates.py`/`team_portraits.py`，`ap/assets.py` 校验 `index.json`）；`06ee234`（`base_game_task.py`、`base_mixin/_typing.py`、`map_mixin.py`、`claim_daily_task.py`；`ui_mixin.py` 的 `_handle_cpu_warning` 属本地 v0.11.7 之后才有的函数，不适用）。上游已删除的 24 张旧 PNG 仍留在 `ap/vendor/assets/char_portraits/`（`index.json` 不再引用，暂未清理）。
- **基线**：已运行 `python -m garden_pilot.selftest_refactor --update`（ap/vendor、nte/combat_vendor、sp/vendor、ww/engine 与删除「培养目标无回退」）。

**验证**：`compileall`、`import garden_app`、根 `selftest.py`（离线自检通过）、各模块自检、`unittest discover -s tests`（480 项 OK）全部通过。

**P1 已移植（2026-12-28 下午追加，离线验证通过）**：

- **ww**：`7ec9d6b` 手动标准融合（新 `standard_fusion.py`、`MergeEchoTask` 手动开关默认关、`Labels` 2 项、2 张模板）；`7f169dd`+`1774580`（新 `boss_picker.py`、`guide_targets.py`，`BaseWWTask._field_boss_target`/`_wait_book_destination`，`FarmEchoTask` 芬莱克拾取/直达入口/头像目标（GardenPilot 配置未写 `_weekly_portrait`/`_field_portrait`，保持原有序号流程；`post_init` 无 GUI 时静默跳过编辑器），`TacetTask._enter_guide_target`（简体中文 16:9 走 F2 名称+套装图标匹配、跳过未开放地图），`DailyTask.post_init`；37+3 张模板；`NightmareNestTask` 本地已删跳过）。`tests/test_ww_p1.py`。
- **nte**：`de875b5` 异象巡礼 `run_pilgrimage`/`_run_queue`/`_read_reward_budget`；`4371c3a` `NTEInteraction.click` 改用 `update_mouse_pos(x, y, activate=False)`（自检替身补桌面窗口句柄）；`384431f` `CombatCheck.on_target_enemy` 钩子与 `target_enemy` 动态提前结束。`tests/test_nte_p1.py`；`4770147`/`6cfab2a`（999 夜 HUD 偏移）、`2526436`（队伍预设）未搬。
- **sp**：`eee71b2` 地产待核验退回后继续（`reward_ui.NativeReader` 合并 `exit_page`）、`bea0a61`+`e8932c1`+`cd69a17`+`7d4364b` 旅馆四项（`PauseWait`、找门/靠墙视角/读不清转角重读，保留本地 `bail` 兜底与入场精力检查）、`4d8675b` 松键只发按下时的窗口、`b3a540f` 足迹礼盒待核验只读核对、`2605336` 启动失败说明、`dbf9a86` 声望底纹过滤、`b4e5886` 声望/成就旧记录归档（新增 `key_watch.py`）、`d28d46b` 骑马启动、`3a022dd` 侦探行令确认弹窗。`tests/test_sp_p1.py`。
- **ap**：`09436dc` 活动委托入口 OCR 区域放宽。

**仍未做（P1/可选）**：ww 云游戏相关不适用；nte `4770147`/`6cfab2a`（999 夜 HUD 偏移）、`2526436`（队伍自动匹配预设，改动大）、`8a07719`/`b99ebcb`（低优先）；sp `44f5674`（足迹补到 100，需新增设置/UI 且重写 `roam_topup.py`）、`69e1234`（空闲上限非 300 的余额读取，与本地 `AUTO_CLAIMS`/咖啡/历练补丁多处冲突）；ap 家园整体重构（删 `HomeOrderTask`/`SeedShopTask` 等）、登录补丁系列（`82f46f5` 等）、战斗方案优先级（`433424b`/`97a28f7`）、取帧前还原窗口（`2e1165a`）、`04b4d93` 弹窗关闭叉。

**注意**：`sp_engine`/`ww` 引擎在宿主同进程运行，实机前必须重启 GardenPilot；重启后需实机确认修炼/重连/战斗识别、乐园判定与每日赠送/月卡、异环 100 活跃度、AP 脚本战斗识人。

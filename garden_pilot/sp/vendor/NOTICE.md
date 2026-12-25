# 第三方源码说明（白银之城随附引擎）

- 本目录 `sp_engine/`、`assets/` 来自上游开源项目 ok-sp（白银之城自动化，基于 ok-script；
  GardenPilot 引擎以 v0.0.33 为底并同步了 v0.0.35、v0.0.37 的部分改动），
  许可证 GNU Affero General Public License v3.0，全文见本目录 `LICENSE`；
  其余第三方组件许可见 `licenses/`。
- 为适配 GardenPilot 内置运行时，导入语句由上游 `ok.*` / `src.*` 重命名为 `gpcore.*` / `sp_engine.*`，
  并对路径常量、窗口交互基类与配置入口做了最小修改；Windows 子会话相关模块未被启用。
- 同步范围：以 v0.0.33 为底，已同步上游 v0.0.35 的战斗、城市地产、城中漫游与历练识别改进；
  2026-12-25 进一步移植 v0.0.37 的战斗/历练识别与领奖（`fight_icon.py`/`finisher.py`/`qte.py`、
   5 张新模板、`camera_turn.py`/`estate_live.py` 分段转向、`training_reward_vision.py` 轮廓匹配、
  `training_run.py` 入口等待与精力恢复容差、`training_targets.py`/`training_catalog.py`/`training_return.py`
  识别回退、`training_nav.py`、`battle_mode.py`）、城中漫游到账确认（`roam.py`/`roam_paging.py`/
  `pc_cycle.py`/`daily.py`）、咖啡领奖缺项重读（`coffee_reward.py`），以及按培养目标选副本
  （`training_goal.py`、`estate_live.goal_scroll`、`daily_training.py`）。**未移植**上游稳定剂补充
  `energy_refill.py` 及其配置，不消耗体力药；也未移植启动器 `game_start.py` 重构与新功能模块。
  历练日常续战仍为 GardenPilot 的实时自动倍率，不采用上游的预算/预留逻辑。
- GardenPilot 在 `daily_flow/modules/training_run.py` 增加实时自动倍率（`AUTO`：每场按当前精力选
  60/30，直到不足 30），在 `daily_flow/reward_budget.py`、`modules/coffee_reward.py`、
  `daily_flow/activities.py` 增加咖啡自动领取（`AUTO`：每次消耗 20 空闲行程，直至不足 20 停止）。
- GardenPilot 将日常菜单的点击与 Esc 改为窗口消息投递（`estate_live.py` 的 `post_click`/`post_key`，
  参考异环后台点击），不再要求游戏保持前台；战斗/历练/咖啡按键等真实键鼠路径仍要求前台。
  `estate_run.py` 与 `daily_flow/modules/pc_cycle.py` 在主菜单 Esc 被忽略时补按返回。
- 上游素材、模板与数据仅用于本项目的自动化流程，未修改其内容。

# 第三方源码说明（蓝色星原内置引擎）

- `../engine/`、`../assets/` 来自上游开源项目 ok-ap（v0.11.7，蓝色星原：旅谣自动化，基于 ok-script），
  许可证 GNU Affero General Public License v3.0，全文见本目录 `LICENSE`。
- 家园每日、家园规划、耕作小屋、家园订单看板、制作与出售、种子小铺、库存识别和配方数据同步到
  ok-ap v0.12.5（31e1103）的对应模块（规划器许可见 `home-optimization/LICENSE`）。本地适配保留旧账本作为回退、
  账号隔离、操作回执核验与操作日志；GardenPilot 页面沿用上游「买种子 / 调整耕作小屋 / 家园订单 / 制作 / 出售」五个分段。
- 战斗模块（`engine/combat/`、`engine/char/` 角色循环、`engine/tasks/trigger/`、
  `engine/core/trigger_suspension.py` 等）同步到上游 main（31e1103，含 v0.12.3 与
  PR #444 默认调度器/角色行为优化）；GardenPilot 不提供游戏内自动战斗配置，
  按上游脚本自动战斗的默认参数运行。
- 为适配 GardenPilot 内置运行时，导入语句由上游 `ok.*` / `src.*` 重命名为 `gpcore.*` / `garden_pilot.ap.engine.*`，
  并对路径常量、配置入口做了最小修改；Windows 子会话相关模块以禁用桩替代。
- 上游素材、模板与数据仅用于本项目的自动化流程，未修改其内容。

- 2026-12-30，GardenPilot 将源码、识别素材、翻译与许可分别归入本游戏模块的 engine、assets、i18n 与 licenses 目录。共享运行时负责无头执行。原有版权与授权声明保留。

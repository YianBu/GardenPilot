# 第三方源码说明（蓝色星原随附引擎）

- 本目录 `ap_engine/`、`assets/` 来自上游开源项目 ok-ap（v0.11.7，蓝色星原：旅谣自动化，基于 ok-script），
  许可证 GNU Affero General Public License v3.0，全文见本目录 `LICENSE`。
- 家园规划、耕作小屋、库存识别和配方数据采用 v0.12.3（189889d）的相应模块。
  规划器的许可见 `ap_engine/home/optimization/LICENSE`。本地适配保留了原账本、
  独立订单和购买入口，增加账号隔离、单批开工与操作回执核验。
- 为适配 GardenPilot 内置运行时，导入语句由上游 `ok.*` / `src.*` 重命名为 `gpcore.*` / `ap_engine.*`，
  并对路径常量、配置入口做了最小修改；Windows 子会话相关模块以禁用桩替代。
- 上游素材、模板与数据仅用于本项目的自动化流程，未修改其内容。

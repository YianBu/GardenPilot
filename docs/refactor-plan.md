# 全面重构方案（适配层 + 引擎层）

基线与行为守卫已落地：提交 `refactor-baseline`（提交 `dbe568b`）固化了重构前的完整工作区；
`garden_pilot/selftest_refactor.py` 与 `tests/golden/refactor_baseline.json` 锁定重构前的
可观察行为（由 `selftest.py` 调用）。

## 一、范围与边界

| 层 | 内容 | 能否重构 |
| --- | --- | --- |
| 共享运行时 | `garden_pilot/runtime/gpcore`（约 6.4 万行）+ `pyappify`，五个引擎共用 | 可重构，须冻结公共 API |
| 移植引擎 | `ww/engine`、`nte/combat_vendor`、`ap/vendor`、`sp/vendor`（共约 15 万行） | 只做外围重构（补丁流水线、定制抽离），不重写内部 |
| 自研引擎 | `dna/engine`（约 5.6 千行） | 可深度重构 |
| 引擎宿主 | `runtime.py`、`engine_config.py`、`bridge.py`、`combat_runner.py`、`vendor_engine.py`、`engine_runner.py` | 可重构并统一 |
| 游戏适配层 | `modules/<game>.py`、`settings.py`、`assets.py`、`launcher.py`、`ui/`、`tasks*`、`selftest.py` | 可重构 |

**冻结目录**（`selftest_refactor.FROZEN_TREES`，内容摘要纳入基线，无意改动即报错）：
`ww/engine`、`nte/combat_vendor`、`nte/app_home`、`ap/vendor`、`sp/vendor`、`dna/engine`。
E1/E4 阶段若有意修改这些目录，必须在同一提交里用 `--update` 更新对应摘要并在提交说明里写明原因。

**明确不做**：重写四个移植引擎的内部代码（维护模型是跟随上游，改得越多同步越贵）；
不改任务 key、配置文件名/键名、计划文件格式、报告/通知文案、日志来源名；
不改看门狗/超时/轮询常量；不在共享层新增按游戏 key 的分支；不引入新依赖。

## 二、行为守卫（已完成）

- 基线提交与标签：`refactor-baseline`。
- `garden_pilot/selftest_refactor.py`：对比 `tests/golden/refactor_baseline.json`，覆盖
  1. 模块注册表查询与全部 `TaskSpec` 字段、factory 解析到的任务类；
  2. `build_plan_groups` 在代表性 key 组合下的步骤编译（固定周常判断）；
  3. 五个游戏设置默认值、含已移除键的旧配置加载与保存往返（隔离临时目录）；
  4. 引擎配置生成（AP/SP `build_engine_config`、`task_configs`/`daily_unified_config`/`coffee_config`；
     DNA `build_config`）与日志翻译函数（`vendor_engine`、`combat_runner`、`engine_runner`、`ww/bridge`）；
  5. 五个每日运行台页面的流程状态机轨迹（`set_running` / `set_status` / 日志行）；
  6. 冻结目录内容摘要与 `module_bundle_entries()` 打包清单。
- 更新基线（仅在有意的行为变更后）：`python -m garden_pilot.selftest_refactor --update`。
- 每步重构的验收门：`compileall`、offscreen `import garden_app`、`selftest.py` 全绿、
  基线 diff 为空、AGENTS.md 品牌清洗 `rg` 两条为空；涉及某游戏引擎行为时补一次完整实机日跑。

## 三、适配层工作项

| 编号 | 内容 | 要点 |
| --- | --- | --- |
| R1 | 每日运行台基类 `DailyRunPageBase`（新 `ui_run_page.py`） | 抽取五个页面的流程状态机；各游戏保留 `_enabled_tasks`/`selected_keys`/`_parse_status`/步骤详情/选项控件。迁移顺序 AP+SP → DNA → NTE → WW（WW 为行/状态双通道） |
| R2 | 启动器执行器统一 `LaunchStepExecutor` | `nte/runtime.py:NteLaunchExecutor` 与 `ap/runtime.py:ApLaunchExecutor` 合并；保留信号连接与线程回收顺序 |
| R3 | 无头引擎宿主统一 | NTE `combat_runner` 的 `_EngineSink/_HeadlessEngineSession/_tail_log/_wait_capture_ready/_task_error/simplify_engine_line` 收回 `vendor_engine`，保留 NTE 的 argv/tr/locale/窗口固定与监视/分辨率重试/预热差异；DNA、WW 只共享纯函数，不动进程/线程模型 |
| R4 | `BaseGameModule.build_task` 默认实现 | 核实五个游戏任务构造签名后删除各模块重复样板 |
| R5 | 引擎配置与运行桥同构 | AP/SP `engine_config` 路径与配置构建辅助；运行桥薄适配层统一返回 `{ok, stopped, error, info}` |
| R6 | 设置层统一 | dataclass + `load_settings/save_settings`，保持文件名、键名、默认值、旧键容忍不变 |
| R7 | 模块声明瘦身与自检收敛 | `build_page` 信号连接、`board_for_keys`、`start_hotkey`、`diagnostics` 通用部分下沉；`selftest.py` 脚手架下沉 `selftest_kit.py` |

## 四、引擎层工作项

| 编号 | 内容 | 要点 |
| --- | --- | --- |
| E0 | 逐文件与上游 tag 比对归类（一致 / 仅重命名 / 路径适配 / 兼容垫片 / 功能定制） | 产出每引擎改动清单，作为 E1/E4 输入 |
| E1 | 补丁流水线 `tools/vendor_sync.py` | vendor = 上游原样 + 脚本化重命名（`ok.*`→`gpcore.*`、`src.*`→`<game>_engine.*`）+ 显式补丁集（清单/overlay）；反向工程当前树后重建，验证与当前树逐字节一致再替换 |
| E2 | 宿主协议统一 | 与 R3 合并：覆盖进程内线程（WW）、无头 gpcore（NTE/AP/SP）、子进程文件桥（DNA）三种模型 |
| E3 | gpcore 收敛 | 扫描五个 vendor 树对 gpcore 的全部引用冻结公共 API 快照 → 删除未用子系统（GUI/更新器/子会话等）→ 内部整理；COM/截图/输入/OCR 时序敏感部分只做有实机验证的改动 |
| E4 | vendor 定制抽离 | 将本地功能定制上提为显式 hook/子类（NTE 最多：排球导航、城市快递、钓鱼清活力等；SP：历练 AUTO、咖啡自动领取；WW：旧版 `claim_mail` 等），每个功能独立提交、独立实机验收 |
| E5 | DNA 引擎深度重构 | 自研、无上游包袱；云游戏实机日常跑通验收 |
| E6 | 补齐待同步项 | NTE v1.5.12 → v1.6.3 等，走常规同步流程 |

## 五、实施顺序

0. **第 0 阶段（已完成）**：提交基线、打 tag、特征测试与基线快照。
1. E0 盘点（可与 R1 并行）。
2. R1 → R2 → R4 → R7（共享适配层，纯自有代码，风险低）。
3. R3/E2 宿主统一 → E1 补丁流水线。
4. R5/R6 配置与运行桥同构。
5. E3 gpcore 收敛（逐子系统，带实机验证）。
6. E4 定制抽离（按功能逐个）。
7. E5 DNA 引擎重构；E6 上游同步。

每个阶段单独提交；每个游戏一次迁移、独立提交；旧实现保留到该游戏验证通过后再删。

## 六、风险

1. 状态文本驱动的页面流程推进：文案同时面向用户和被解析，全部保持原样，仅移动代码。
2. NTE 无头宿主合流：调用顺序敏感（窗口固定 → 预热 → 建会话 → tr → 建任务 → prepare → start_runtime → 等抓帧）。
3. DNA 子进程模型与 Edge 生命周期、分辨率锁线程：只共享纯函数。
4. 旧配置兼容（AP/SP 已移除键的忽略逻辑）：用旧配置样本往返快照锁定。
5. gpcore 时序敏感部分（COM MTA、WGC 抓图、ONNX 推理线程）：只做有实机验证的重构。
6. 引擎行为只能实机验证：未实机验证的引擎改动不合入主线，记录中如实标注。

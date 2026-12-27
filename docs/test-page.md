# 测试页：近期问题模块的单项测试（不跑完整流程）

左侧导航「测试页」列出各游戏模块声明的单项测试（`BaseGameModule.test_specs()` 返回
`TestSpec`）。测试只运行一个模块/入口，不写周常完成标记、不写计划完成标记、不触发
托盘/Server酱通知；每次测试生成一份普通运行报告。默认开启事件短片与关键帧录制。

## 运行位置与免消耗校验

点击测试时，宿主先核对游戏设置并绑定运行位置。选择子会话后，查窗、启动、输入和采样都由绑定的运行器执行。连接失败、位置配置损坏或运行器版本不匹配时，测试停止。升级到运行器版本 3 后请重启宿主与子会话运行器。

蓝色星原委托和订单、白银之城历练和咖啡工坊都有独立预览回执。执行前核对目标实例和参数，完成后核对本次预览回执。委托要求识别单人挑战按钮，历练在入场前停止，订单只扫描，咖啡工坊允许打到结算页但领取次数必须为零。其他测试仍按各自说明执行，常规任务可能产生游戏内操作。

## 当前接入的测试项

| 游戏 | 测试项 | 资源口径 | 实际行为 | 通过标志 |
| --- | --- | --- | --- | --- |
| 蓝色星原 | 委托每日 · 入场核对 | 不消耗体力 | 启动/进入游戏并打开委托页，核对目标关卡、体力、单次消耗、最高可领倍数与单人挑战按钮后返回主界面；不调用 `run_once`，不进入战斗、不领奖 | 日志出现「停在开战前（未消耗体力）」 |
| 蓝色星原 | 一键家园订单 · 扫描核对 | 不提交订单、不耗材料 | `OrderBoard.preview()` 只读逐行扫描订单板，汇报可提交张数与按钮分布；不提交、不刷新、不安排制作、不写动作账本 | 日志出现「只读扫描，未提交、未刷新」 |
| 蓝色星原 | 每日收菜 · 单项运行 | 常规 · 不消耗体力 | 只运行每日收菜（邮件/惊喜盒子/活跃与大月卡） | 日志出现「每日收菜结束」 |
| 白银之城 | 历练 · 入场核对 | 不消耗精力 | 按所选副本导航到入场页，核对授权、入场前精力与最高已解锁难度后返回；在提交进入战斗之前由 `TrainingPreview` 停手（`receipt.entered`/`submitted` 始终为假） | 日志出现「停在入场前（未消耗精力）」 |
| 白银之城 | 咖啡工坊 · 不领奖流程 | 不消耗行程 | 领取次数固定为 0、只打一圈、不续关；走到结算页「未领取」即停 | 日志出现「到达结算页，未领取」 |
| 白银之城 | 城市地产 / 邮件 / 城中漫游·足迹 / 侦探行令 | 常规 · 不消耗体力 | 各自只跑该模块的单项流程 | 日志出现对应「结果 · …」与返回状态 |
| 异环 | 排球清活力 · 活力余额只读探测 | 不消耗活力 | 走引擎 `probe_only` 路径：打开地图读活力余额后关闭地图，不进球场、不开赛 | 日志出现「余额已核验，延后开赛」或活力读数 |

说明：蓝色星原 `委托每日`、`家园订单` 与白银之城 `历练`、`咖啡工坊` 的「不消耗」分支
只由测试页（`run_ap_task(..., test_mode=True)` / `run_sp_task(..., test_mode=True)`）开启，
日常计划与手动运行保持原行为。鸣潮与二重螺旋暂未接入单项测试（没有可复用的免消耗单项入口）。

## 事件短片与关键帧

- `garden_pilot/evidence.py` 在后台按约 4 fps、640×360 JPEG 在内存保留最近 8 秒画面。
- **测试页与常规运行（手动、计划、引擎步骤）都会挂接取证**；只在出现错误/警告（运行报告
  `add_issue`）、测试失败或用户停止时才落盘：`evidence/eNN/clip.mp4`（事件前约 8 秒 +
  事件后约 3 秒）与 `frame_before.jpg` / `frame_event.jpg` / `frame_after.jpg` 三张关键帧，
  以及 `evidence/evidence.json`。无事件时只有空的 `evidence.json`，不生成视频。
- 编码优先 Windows Media Foundation 的 H.264（`avc1`，浏览器可播放），失败时回退 `mp4v`。
  每次运行最多保存 6 个事件，同名事件 1.5 秒内合并。
- 报告页新增「事件短片与关键帧」与「阶段时间线」两节，并写出同目录的 `report.json`
  （字段见 `docs/report-format.md`）；`history.json` 增加 `report_json`、`kind`、`failure`、
  `duration_seconds`、`timeline_count` 与 `evidence` 摘要。短片随报告目录按现有 7 天策略清理。

## 逐项结果、失败分类与确定性恢复建议

- `failure_policy.classify_failure()` 把失败/停止文本归入稳定类别：
  `cancelled / uncertain / resource / config / launch / environment / network / timeout /
  recognition / code / unknown`，并给出下一步动作、是否可重试、是否需要通知人、是否适合
  交给修复 agent。
- `orchestration/executor.py` 的 `Worker` 失败时把分类写入结果行
  （`failure_class / recovery / needs_agent / retryable`），`action` 使用统一的下一步文案；
  已有的 `safe_to_continue` 判定继续决定是否继续同组独立任务。
- 蓝色星原/白银之城引擎返回的逐项结果由 `engine_step_rows()` 转换成统一的步骤行
  （`结果 · xxx` 与执行结果字典），随任务结果一并写入报告。
- 不新增对资源消耗类动作的自动重试；「待核验」只会提示先查账，不会重放。

## 离线帧回放

```powershell
.\.venv\Scripts\python.exe -m garden_pilot.replay <报告目录> [--game sp] [--ocr] [--json out.json]
.\.venv\Scripts\python.exe -m garden_pilot.replay <报告目录> --golden tests\golden\replay_xxx.json [--update-golden]
```

只读报告目录里的 `frames/` 与 `evidence/*/frame_*.jpg`，不启动游戏、不发送输入。内置
`basic` 用例输出尺寸、亮度与黑屏标记；可用 `replay.register_case()` 注册按游戏筛选的
专用识别用例；`--golden` 可把某次回放固化为基线做差异比对。

## 修复 agent 接口

见 `docs/repair-agent.md`：`python -m garden_pilot.repair_agent bundle <报告目录>` 生成
脱敏后的 `bundle.json`、`prompt.md` 与关键帧 `images/`；`run --command "codex exec -"`
把 prompt 经标准输入交给具备仓库读写能力的编码 agent，并可运行 `compileall`/`selftest` 守门。

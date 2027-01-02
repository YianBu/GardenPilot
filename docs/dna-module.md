# 二重螺旋（DNA）模块

二重螺旋通过云游戏运行，采集和按键都发生在 Playwright 接管的 Edge 窗口里。
GardenPilot 不再自己找游戏进程，任务由 garden_pilot/dna/ 下的内置引擎执行。

## 模块结构

二重螺旋板块的页面与配置表单已从 `garden_app.py` 拆到 `garden_pilot/dna/ui/`。每日运行页按方向 A「运行台」布局重做，`DnaPage` 用局部样式表把每日/周常两个分段统一成中性配色；文案、信号与保存逻辑保持不变：

| 路径 | 职责 |
| --- | --- |
| `garden_pilot/dna/ui/page.py` | `DnaPage` 两段页容器（每日任务 / 周常任务）与统一任务信号转发 |
| `garden_pilot/dna/ui/run.py` | `DnaDailyRunPage` 每日完整流程运行页（方向 A 运行台：步骤流水线、配置摘要、状态与日志、顶部操作条） |
| `garden_pilot/dna/ui/options.py` | `DnaDailyOptions` 日常目标/挂机/附加任务选项 |
| `garden_pilot/dna/ui/task_pages.py` | `DnaTaskPage`、`DnaWeeklyPage` 周常设置页 |
| `garden_pilot/dna/settings.py` | `DnaDailySettings` 持久化与任务配置（`AutoHedge`/`Auto65ArtifactTask_Fast`/`AutoMijinTask`）统一读写入口 |
| `garden_pilot/dna/tasks.py` | 任务包装；通过 `engine_runner.py` 调用内置引擎 |
| `garden_pilot/dna/engine/` | 二重螺旋云游戏引擎、任务流程与角色循环 |
| `garden_pilot/dna/runtime.py` | 无界面运行时与线程池 |

`DnaPage` 集中承载每日/周常两个分段，`garden_app.py` 只保留页面构建和任务信号接线。`DnaTaskPage` 沿用 `WeeklyTasksPage` 的共享设置行；`DnaDailyOptions` 与 `DnaWeeklyPage` 统一经 `dna/settings.py` 读写任务配置；页面截图/帧转换统一使用 `ui_common.frame_to_pixmap`。

`DnaDailyRunPage` 的步骤流水线由引擎阶段状态驱动：`engine_main.set_state(...)` 写出的 `starting / running / 每日入口 … / 每日战斗 … / 每日领奖 / 吟游诗集领奖 / 协会领奖 / 检查迷津进度` 经 `engine_runner` 的 `on_status` 进入 `set_status`，结束由 `已完成 / 运行失败 / 已停止` 收尾。步骤为 游戏启动 → 大世界 → 月卡 → 夜航手册 → 今日行程 → 吟游诗集 → 协会奖励（勾选附加任务时再加 迷津）；运行中步骤下方只显示固定简短说明（启动 / 登录与其余每日页一致，「夜航手册」空闲与进行中显示所选目标如「避险 · 3 轮」「正在刷取：避险 · 3 轮」），引擎的实时阶段文本只显示在状态行，不再写进步骤说明。「月卡」是可选步骤（小月卡弹窗）：引擎 `is_main → handle_monthly_card` 识别 `monthly_card` 点领取时写出 `check_monthly_card …, ret True`，`engine_runner.simplify_engine_line` 把它译为「发现月卡提示，点击领取」，页面据此完成该步骤并按逻辑日保存；没出现时记为无需完成（灰色短横 +「未出现月卡提示」），不占编号、不计入完成步数。「本次配置」默认折叠为摘要，点「编辑」展开 `DnaDailyOptions`。对外控件名与 `selected_keys()` 不变。

## 任务

页面沿用异环的分段结构：顶部「每日任务 / 周常任务」。每日任务放二重螺旋每日，
周常任务放二重螺旋-迷津。

| key | 名称 | 说明 |
| --- | --- | --- |
| dna_daily | 二重螺旋每日 | 启动云游戏、夜航手册 LV80、避险或扼守 3 轮、全部领取与 200 档，再从 ESC 主菜单领取吟游诗集与协会每日/每周考察和 1500 活跃礼物盒，完成后关闭云游戏。 |
| dna_mijin | 二重螺旋-迷津 | 从大世界走进迷津入口，只用止流手法战斗；默认打满 5 局后进本周行迹点全部领取。 |

两个任务都是 GardenPilot 的普通任务卡片，但模块声明了 owns_game_session：
运行队列不会查找游戏进程，而是直接拉起二重螺旋引擎。

角色循环：迷津只保留止流；每日判定模式后执行的避险/扼守统一使用测试页
「角色循环」里的黎瑟手法（起手一次终结技）。驱离逻辑保留在引擎内，但不再显示为任务卡。

计划运行或手动运行每日并勾选「完成后退出游戏」时，任务成功、报错都会关闭本次云游戏窗口。
手动停止始终保留窗口。关闭窗口不改变任务结果，未核验的迷津周常仍可补跑。

每日任务（启动页 -> 夜航手册 -> 3 轮 -> 领奖 -> 吟游诗集领奖 -> 协会领奖）的需求和实现约定见
docs/dna-daily-requirements.md。

## 引擎位置

- 任务逻辑：garden_pilot/dna/engine/，从二重螺旋源码移植并改用 gpcore 运行时。
- 模板资源：garden_pilot/dna/assets/（coco_annotations.json + images/）。
- 引擎配置：config/dna/，浏览器登录状态保存在 config/dna/home/cache/playwright。
- 引擎日志：logs/dna_engine.log 与 logs/dna_engine_error.log。
- 预览帧：logs/dna_runtime/frame_*.jpg，由父进程读回任务卡片。

## 运行方式

GardenPilot 的主进程用自己的 Python；二重螺旋引擎使用同时带 Playwright 与
windows-capture 的 Python 子进程。查找顺序：

1. 环境变量 GARDENPILOT_DNA_PYTHON；
2. 当前解释器；
3. %LOCALAPPDATA%\Programs\Python\Python313\python.exe；
4. PATH 里的 python。

每个候选解释器会先探测 playwright 与 windows-capture 两个模块：同时具备的优先；
没有时退回第一个带 playwright 的解释器（由引擎报出缺少 Windows Graphics Capture
的截图错误）。都没有时会提示安装 playwright 与 windows-capture。二重螺旋脚本
原本就跑在 Python 3.13 上，默认的第三个候选就是它。

## 云游戏

- 页面地址：https://dna.yingxiong.com/cloudgame/
- Edge 由引擎以独立进程启动（`detachable` + CDP 端口 19333），不由 Playwright 驱动托管：
  手动停止只断开 CDP 连接并结束引擎进程，云游戏窗口保留；下次运行会复用仍然开着的窗口，
  用户关掉窗口后则重新启动。
- 启动和采集时按 Edge 网页实际显示区域锁定 1600×900（`lock_viewport`），不含工具栏和边框。最小化时暂停校正。
- 关闭假 pointer lock，保留真实 pointer lock；同时关闭 navigator.keyboard.lock，
  避免 Alt+Tab / Win 被页面吞掉。
- ESC 前会先退出 pointer lock、松开修饰键；第一次没反应时点一下画面取焦点再按。
- 首次运行需要在弹出的 Edge 窗口里登录云游戏一次，之后登录状态保存在模块自己的
  browser profile 里。

## 配置

config/dna/AutoMijinTask.json 沿用原脚本的配置项（超时时间、使用角色、轮次等）；
每日战斗共用 AutoHedge.json / Auto65ArtifactTask_Fast.json，统一由
`garden_pilot/dna/settings.py` 读写，未注册的旧任务配置（如 AutoLetterOpenTask.json）
不再使用。
config/dna/ 下的 Game Hotkey Config、挂机设置、Monthly Card Config 与二重螺旋源码
版本的字段一致。

## 计划

二重螺旋模块向计划列表注册一项：「二重螺旋每日」。迷津从周一起随每日检查，确认周进度已满且领奖完成后本周跳过。该项在每日流程的
附加任务里，「二重螺旋每日」与「二重螺旋-迷津」仍可从二重螺旋页面的「每日任务 /
周常任务」分段单独运行；计划执行顺序按任务卡片排列，前一项结束并退出云游戏后再执行下一项。

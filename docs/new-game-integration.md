# GardenPilot 新游戏接入说明书

这份文档用于把一个新的游戏自动化接入 GardenPilot。目标是保持一个 GardenPilot 内置运行，
不依赖外部脚本管理器、Windows 子会话或安卓模拟器；所有游戏按主桌面串行执行。

文档里的 `<game>`、`<Game>`、`example` 都是占位符，实际接入时替换成新游戏的小写 key、
中文显示名和模块名。

## 1. 先确定接入形态

新游戏通常有两种接入方式，先明确是哪一种。

### A. 原生任务

适合任务流程可以拆成 GardenPilot 的普通任务：打开菜单、点击、OCR、等待、战斗、领奖。

- 任务继承 `garden_pilot/tasks/base.py` 的 `PilotTask`；
- 每个任务一个 `TaskSpec`，`kind="task"`；
- 界面可先用通用分段页（每日任务 / 周常任务）自动生成；
- 计划可以直接挂这些任务；
- 运行报告、通知、停止、日志会自动复用。

### B. 完整引擎

适合上游已经有一套完整的每日流程，或者战斗/导航逻辑无法拆成普通点击任务。

- 任务规格使用 `kind="engine"`；
- 游戏模块自己提供每日入口、引擎桥接和停止逻辑；
- 通用分段页不会把 engine 任务画成普通卡片，需要自定义页面或一个“运行每日”按钮；
- 仍然通过 `GameProfile`、`RunContext`、运行报告和计划系统接入。

如果只是先跑通，建议先做 A；确认流程后再把完整引擎包进 B。

## 2. 接入前需要收集的信息

把下面这些信息先整理好，能显著减少来回改代码：

- 游戏中文名、英文名、模块 key（建议小写英文，例如 `example`）；
- 游戏客户端进程名（例如 `ExampleGame.exe`）；
- 窗口标题关键词、窗口类名；
- 游戏基准分辨率，通常 `1920x1080`，是否只支持 16:9；
- 是否需要管理员权限；
- 启动器进程名、关闭顺序；
- 上游项目地址、许可证、是否有源码；
- 上游入口：Python 包、`main.py`、exe、命令行参数；
- 每日流程的具体步骤、哪些步骤互斥、哪些是固定必做；
- 每个任务需要 OCR 吗？需要前台输入吗？
- 失败/完成的判断条件；停止时是否会留下游戏或启动器进程；
- 模板、模型、图标、翻译、音频等资源大小；
- 游戏是否会在后台忽略键鼠消息；如果会，哪些步骤必须前台。

## 3. 目录和调用链

建议新增或修改这些位置：

```text
garden_pilot/
  games.py                    # GameProfile 档案，加入 GAMES
  modules/
    <game>.py                 # GameModule：任务清单、构建任务、计划模块
    registry.py               # 注册新 GameModule
  <game>/
    settings.py               # config/<game>.json 的读写与迁移
    tasks/                    # 普通任务或引擎桥接
    assets/                   # 该游戏模板/模型/图标
  tasks/
    spec.py                   # TaskSpec（一般不改）
```

运行链路大致是：

```text
GameProfile
  -> GameModule.task_specs()
  -> TaskSpec
  -> Worker / 自动计划
  -> ModuleRegistry.build_task()
  -> RunContext(capture/input/ocr/templates/log/status/frame)
  -> Task.run()
  -> RunReportRecorder + 通知 + 任务状态
```

不要在新游戏里复制截图、输入、OCR、日志、计划、报告和通知这些共享层。

## 4. 第一步：GameProfile

在 `garden_pilot/games.py` 增加一个档案，并加入 `GAMES`：

```python
EXAMPLE = GameProfile(
    key="example",
    name="示例游戏",
    subtitle="示例游戏 · 自动化助手",
    exe_names=("ExampleGame.exe",),
    title_hints=("示例游戏", "example game"),
    window_classes=("UnrealWindow",),   # Unity/其他窗口按实际类名修改
    screen=(1920, 1080),
    foreground_default=False,
    template_prefix="example_",
    signal_color="#7C3AED",            # 侧栏圆点与收获印章的信号色，可选
)

GAMES = (WW, NTE, EXAMPLE)
```

要点：

- `exe_names` 用小写；窗口查找会统一转小写比较。
- `title_hints` 放中英文标题关键词，避免只靠进程名。
- `window_classes` 不对就留空元组，靠进程名和标题也能找到。
- `screen` 是模板和截图缩放基准；非 16:9 游戏要单独确认坐标逻辑。
- `foreground_default=True` 只给“所有任务都必须前台”的游戏；默认应保持 `False`。
- `signal_color` 会进入 `ui_theme.GAME_SIGNAL`，用于侧栏圆点和每日收获印章；留空时使用主题交互色。
- 新 key 不要和现有任务 key 冲突。

## 5. 第二步：设置文件

每个游戏自己的配置建议放在 `garden_pilot/<game>/settings.py`，文件写到
`config/<game>.json`。可以参考异环的设置模式：

```python
@dataclass
class ExampleSettings:
    daily_mode: str = "normal"
    rounds: int = 1
    exit_after: bool = False
```

必须做三件事：

1. `load_settings()` 在文件缺失时用默认值并尽量创建文件；
2. `save_settings()` 使用 `json.dumps(asdict(...), ensure_ascii=False, indent=2)`；
3. 增加迁移逻辑，兼容旧字段或旧任务 key。

设置迁移要保守：只转换能确定的旧字段，不要因为字段缺失就把用户已有配置清空。

## 6. 第三步：TaskSpec 和任务类

### TaskSpec

`garden_pilot/task_spec.py` 定义（`garden_pilot/tasks/spec.py` 保留为兼容转发；游戏模块请从
`..task_spec` 导入，见下节说明）：

```python
TaskSpec(
    key="example_daily",
    name="示例每日",
    description="登录、领取、战斗与每日奖励。",
    badge="日常",
    group="每日任务",
    requires_ocr=True,
    requires_foreground=False,
    game="example",
    kind="task",
    weekly=False,       # 每周任务：成功后按逻辑周（周一重置）记录本周完成
    weekly_day=None,    # 固定执行日 0=周一 … 6=周日；None 表示本周任意一天
    factory="garden_pilot.example.tasks:ExampleDailyTask",  # 任务类，延迟导入
)
```

- `group` 必须是受控分组之一：`garden_pilot.task_spec.TASK_GROUPS`（每日任务 / 周常任务 /
  钓鱼 / 赠礼 / 其他），ModuleRegistry 会拒绝未知分组。
- `factory` 是任务清单的唯一事实来源：模块 `build_task()` 用 `self.task_class(key)` 解析它，
  不需要再维护第二份 key → 任务类映射；写成 `"包.模块:类名"` 字符串可保持延迟导入。

周常声明由 `garden_pilot/weekly.py` 统一解释：`weekly=True` 的任务成功后写入
`logs/weekly_<周一日期>_<task key>.done`（失败/停止不写，下次运行即补跑），
下周一自动进入新的一周；`weekly_day` 供每日流程按星期过滤（如排球之星只在周一随
异环每日执行）。周常任务卡片/周常列表行在当天没有运行记录时会显示「本周已完成」。

规则：

- `key` 使用 `<game>_<task>`，例如 `example_daily`，不要用 `daily` 这类通用 key。
- `game` 必须等于 `GameModule.key`，注册表会校验。
- `requires_ocr=True` 时 Worker 会初始化 OCR；任务里仍应允许 OCR 不可用时明确报错。
- `requires_foreground=True` 只给确实需要真实键鼠的任务，例如排球、钓鱼、赠礼。
- 普通任务用 `kind="task"`；完整每日引擎用 `kind="engine"`。

### 普通任务类

继承 `PilotTask`，实现 `run()`：

```python
from ..tasks.base import PilotTask


class ExampleDailyTask(PilotTask):
    key = "example_daily"
    name = "示例每日"
    group = "每日任务"
    requires_ocr = True
    requires_foreground = False

    def run(self) -> None:
        self.log_info("开始示例每日")
        while True:
            self.check_stop()
            frame = self.next_frame()  # 截图失败会抛错，交给 Worker 记录
            # 用 self.find / self.click / self.ocr / self.sleep
            if self.find("example_done", threshold=0.8):
                break
            self.sleep(0.5)
        self.log_info("示例每日完成")
```

要点：

- `self.check_stop()` 或 `self.sleep()` 会在停止时抛 `StopRequested`；不要吞掉它。
- 点击优先用 `self.click_ratio()` / `self.click()` / `self.click_box()`；不要直接操作鼠标。
- 等待优先用 `self.sleep()` / `self.wait_until()`，不要写不可中断的长 `time.sleep`。
- OCR 用 `self.ocr_region()` / `self.texts()` / `self.find_text()`。
- 失败时抛出清晰异常；Worker 会记录失败并继续队列中的下一个任务。
- 需要关闭游戏时，不要直接 `taskkill`，用模块的 `close_session()`。

### 完整引擎任务

如果 `kind="engine"`，模块需要提供每日入口。可以像异环一样在 `build_task()` 里返回一个
“桥接任务”，或者由自定义页面的按钮调用引擎桥接。

引擎桥接应该负责：

- 把 GardenPilot 的日志回调接到引擎日志；
- 把停止信号传进去；
- 设置超时和“完成/失败”判定；
- 在 finally 中关闭引擎和残留进程；
- 不把引擎的 stdout 直接写进 Qt 控件，使用回调。

## 7. 第四步：GameModule

新建 `garden_pilot/modules/<game>.py`，继承 `BaseGameModule`：

```python
from ..games import EXAMPLE
from ..task_spec import TaskSpec
from .base import BaseGameModule, RunContext


TASKS = (
    TaskSpec(
        key="example_daily",
        name="示例每日",
        description="登录、领取与每日战斗。",
        badge="日常",
        group="每日任务",
        requires_ocr=True,
        requires_foreground=False,
        game="example",
        factory="garden_pilot.example.tasks:ExampleDailyTask",
    ),
)


class ExampleModule(BaseGameModule):
    key = "example"
    profile = EXAMPLE

    def task_specs(self) -> tuple[TaskSpec, ...]:
        return TASKS

    def schedule_modules(self) -> tuple[tuple[str, str, str], ...]:
        # (task key, 显示名, 说明)
        return (("example_daily", "示例每日", "示例每日：登录、领取与战斗。"),)

    def build_task(self, key: str, ctx: RunContext):
        task_class = self.task_class(key)
        if task_class is None:
            raise KeyError(f"unknown example task: {key}")
        from ..example.settings import load_settings

        return task_class(
            ctx.capture,
            ctx.input,
            ocr=ctx.ocr,
            templates=ctx.templates,
            settings=load_settings(),
            on_log=ctx.on_log,
            on_status=ctx.on_status,
            on_frame=ctx.on_frame,
        )

    def close_session(self, on_log) -> bool:
        from ..session import close_game_session

        return close_game_session("example", on_log)
```

然后在 `garden_pilot/modules/registry.py` 注册：

```python
from .example import ExampleModule

REGISTRY = ModuleRegistry((WwModule(), NteModule(), DnaModule(), ExampleModule()))
```

`TaskSpec.game`、`GameModule.key`、`GameProfile.key` 三者必须一致。

> 导入注意：游戏模块必须从 `..task_spec` 导入 `TaskSpec`（不是 `..tasks.spec`）。
> `garden_pilot.tasks` 包初始化时会反向导入 `modules.registry`，在模块文件里导入
> `tasks.spec` 会把包初始化拉进来形成循环导入。

### 可选能力（`BaseGameModule` 默认值）

共享层（计划、报告、导航、HUD、运行器）不再判断具体游戏 key，只查询这些声明：

| 声明 | 默认 | 说明 |
| --- | --- | --- |
| `plan_lane` | `"client"` | 计划固定行：`"client"` 客户端行或 `"cloud"` 云游戏行（二重螺旋为 `"cloud"`） |
| `owns_game_session` | `False` | 模块自己管理游戏会话，运行器不找游戏窗口 |
| `daily_entry()` | `schedule_modules()` 第一项 | 每日计划模块 key；进入一次性计划和每日报告 |
| `daily_label()` | 每日入口的显示名 | 计划/通知/报告/收获印章/HUD 折叠使用的名字 |
| `daily_task_keys()` | `{daily_entry()}` | 参与每日完成报告与今日收获的 key |
| `daily_group_keys()` | 同 `daily_task_keys()` | 显示时归并到每日名下的子任务（异环每日声明 12 个） |
| `daily_expansion(key)` | `[]` | 计划编译时每日入口附带执行的子任务（异环每日读取附加任务配置） |
| `collapses_daily_labels()` | 有子任务时为 `True` | 报告/通知/HUD 是否把子任务折叠成每日名 |
| `hoists_daily_label()` | `False` | 通知/报告里每日标签是否排在最前（鸣潮/异环为 `True`） |
| `keeps_window_size` | `False` | 运行前把窗口调到档案基准尺寸并全程看守（鸣潮/异环/蓝色星原/白银之城为 `True`） |
| `launchable_without_window` | `False` | 没有窗口时允许启动器自动拉起（异环为 `True`） |
| `prepare_run(keys, auto=...)` | 无操作 | 运行前钩子；二重螺旋用它同步云游戏结束关闭开关 |
| `capture_backend_warning(backend)` | `""` | 抓图后端不是首选时的提醒日志（异环提示管理员权限） |
| `load_templates(template_root, screen)` | 加载 `assets/templates/<game>/`，缺失返回 `None` | 模板集构建；鸣潮用共享模板根目录并带中心对齐特征 |
| `settings_schema()` | `()` | 用 `SettingField(key, label, kind, default, hint, minimum, maximum, step, choices)` 声明模块设置；`GenericGamePage` 自动生成表单并读写 `config/<game>.json` |
| `load_settings() / save_settings(values)` | 读写默认 `config/<game>.json` 并做类型/范围收敛 | 需要自定义格式时可重写；`build_task()` 里 `self.load_settings()` 取配置 |
| `diagnostics()` | `[]` | 返回本模块的 `diagnostics.CheckResult` 列表，合并进运行环境自检 |
| `tray_enabled` + `start_daily(window)` | `False` / 不支持 | 托盘「运行<每日模块>」快捷入口（鸣潮、异环启用） |
| `sync_page_settings(window)` | 无操作 | 创建计划前把页面上未保存的设置写回配置文件 |
| `close_note() / close_after_run(on_log)` | `""` / 同 `close_session` | 运行成功后「完成后退出」的提示后缀（异环「和启动器」）与实际关闭实现 |
| `selftest_path` + `garden_pilot/<game>/selftest.py` 的 `run()` | `""` | 模块自带离线自检套件，`selftest.py` 通过 `REGISTRY` 依次运行 |
| `bundle_dirs()` | `()` | PyInstaller datas：`(相对 garden_pilot 的目录, 包内目标目录)`，目录不存在自动跳过 |
| `bundle_hidden_imports()` | `()` | 延迟导入 / 引擎子进程入口需要的隐式模块（二重螺旋的 `garden_pilot.dna.*`） |
| `bundle_collect_packages()` | `()` | 需要 `collect_all` 的随附包（异环声明 `nte_combat`） |
| `bundle_pathex()` | `()` | 需要加入 `sys.path` / `pathex` 的随附包源码根（异环 `nte/combat_vendor`） |
| `engine_executor(window, keys)` | `None` | 为 `kind="engine"` 的计划步骤返回执行器（见下节）；没有引擎步骤的模块不用实现 |
| `launch_executor(window, keys)` | `None` | 窗口缺失时用于自动拉起游戏的执行器（见下节）；不支持自动启动时返回 `None` |

### 引擎 / 启动器执行器（统一执行器）

单次运行、自动序列与并行轨道都通过 `garden_pilot/orchestration/steps.py` 的统一执行器运行，
不再有按游戏分支的执行路径：

- `StepExecutor`（`QObject`）：信号 `log(str)` / `status(str)` / `preview(object)` / `failed(str)` /
  `finished()` / `closed(object)`（都在 GUI 线程发射，`closed` 表示后台线程已退出）；
  属性 `task_keys`、`game_key`、`report_label`、`report_keys`、`start_status`、`launch_notices`、
  `ok`、`cancelled`、`thread`、`worker`、`stop_requested`；方法 `start()`、`stop()`、
  `shutdown(timeout_ms)`、`mark_stopping(target)`、`write_notice(message)`、`is_chatter(message)`、
  `set_ui_running(running)`、`set_status_text(text)`。
- `WorkerStepExecutor`：通用任务线程（`QThread + Worker`），所有 `kind="task"` 步骤自动使用。
- 引擎步骤：模块的 `engine_executor(window, keys)` 返回执行器，例如鸣潮的
  `WwEngineExecutor`（`garden_pilot/ww/runtime.py`）负责读取/保存每日页设置、启动引擎线程、
  写回页面日志并同步按钮状态；模块自己决定 `report_label` / `report_keys` 与 `ok`。
- 启动器前置步骤：窗口缺失时共享层调用模块的 `launch_executor(window, keys)`（异环的
  `NteLaunchExecutor` 在 `garden_pilot/nte/runtime.py`）；执行器成功后共享层自动重新进入
  任务线程步骤（`allow_launch=False`），失败或取消按统一规则记入计划结果。
- 新游戏的引擎任务只需要实现一个 `StepExecutor` 子类并从 `engine_executor()` 返回，不需要改
  `garden_app.py` 或编排控制器。

## 8. 第五步：界面

### 通用页面

新模块如果不写专属页面（`build_page()` 使用默认实现返回 `None`），GardenPilot 会用
`garden_pilot.ui_common.GenericGamePage` 按 `TaskSpec.group` 自动生成分段页面：

- 顶部按 `TaskSpec.group` 生成分段，默认打开「每日任务」，其余分组按首次出现顺序排列；
- 每个分段使用一个 `TaskBoard`，左侧任务卡片来自该分组中 `kind != "engine"` 的条目；
- 中间实时预览，右侧运行设置和开始/停止，底部运行日志；
- 没有分组信息时回退到单个任务列表。

这适合先跑通，不需要改 `garden_app.py`。

### 自定义页面

需要特殊设置或引擎按钮时，在模块里重写 `build_page(window)`，直接返回页面并接好信号，
不要再改 `garden_app.py`：

```python
def build_page(self, window):
    from ..example.ui import ExamplePage

    page = ExamplePage()
    page.run_requested.connect(window.start)
    page.stop_requested.connect(window.stop)
    page.snapshot_requested.connect(window.snapshot)
    return page
```

自定义页面至少要实现这些接口（与 `GenericGamePage` 一致）：

- `selected_keys() -> list[str]`；
- `run_requested = Signal(object)`；
- `stop_requested = Signal(object)`；
- `snapshot_requested = Signal(object)`；
- `append_log(message)`；
- `set_status(message)`；
- `show_frame(frame)`；
- `set_running(running)`；
- `refresh_task_statuses()`；
- `panels`（分段任务板列表）、`primary_board`（代表该游戏的主任务板）；
- `show_tab(index)` / `current_index()`；有多个面板时用 `current_board` 记录当前任务板。

窗口通过模块接口选择任务板和页签，需要时可重写：

- `board_for_keys(page, keys)`：按任务 keys 选任务板（异环每日 / 赠礼 / 周常分别对应不同面板）；
- `show_tab_for_board(page, board)` / `show_daily_tab(page)`：切换到对应分段；
- `start_hotkey(window, page)`：全局快捷键启动入口（鸣潮每日分段启动引擎，异环赠礼先检查档案）。

如果页面包含额外的设置控件，确保改动后调用 `save_settings()`，并在 `selected_keys()` 里返回
本次要执行的 key。一个页面可以返回多个 key，Worker 会按 `TaskSpec.game` 分组执行。

## 9. 第六步：计划

`schedule_modules()` 返回三元组：

```python
(task key, 显示名, 说明)
```

- 每个计划按启动时间每天触发，周常内容应集成到对应的每日任务里，不单独注册计划模块；
- 显示名会出现在计划卡片和通知里；
- 说明只用于计划编辑界面；
- 计划文件里保存的是 task key，改显示名不会破坏旧计划；
- 新增模块不会自动改变已有计划，用户需要自己把模块加到计划卡片。

计划执行时按卡片顺序分组；同一游戏的多个 key 会在同一个 Worker 组里按顺序执行。

## 10. 第七步：资源、模板和引擎

### 模板

模板默认放在：

```text
assets/templates/<game>/
```

`load_templates()` 会自动加载这个目录；没有目录时返回 `None`，任务应把它当作“缺少模板”并
给出明确错误。模板文件名沿用现有格式：

```text
<feature>_<image_width>x<image_height>_<x>_<y>.png
```

建议基准分辨率使用 1920x1080，模板坐标由实际截图裁剪得到；其他 16:9 分辨率由 `TemplateSet`
缩放。非 16:9 或 UI 位置不受比例控制的游戏，需要单独做坐标适配。

### 引擎

如果游戏模块自带引擎：

- 放在 `garden_pilot/<game>/`，不要和别的游戏互相 import；
- 共享截图、输入、OCR、日志、计划、报告、诊断仍使用 GardenPilot 基础模块；
- 引擎的延迟 import 放在 `build_task()` 或运行入口里，避免启动时加载模型；
- 引擎退出时关闭自己的线程、进程、音频、模型和临时文件；
- 保留上游许可证原文，不复制上游 logo/产品名到 GardenPilot 界面。

## 11. 第八步：输入、截图和前台策略

默认使用后台窗口消息：

- `GameInput(..., use_foreground=False)` 通过 `PostMessage` 发送键鼠；
- `requires_foreground=True` 的任务会单独使用前台输入；
- 用户勾选“前台点击”时，整组任务才强制前台；
- 登录、月卡弹窗、启动器、排球、钓鱼、赠礼等确实需要真实输入的步骤可以前台。

不要在每个点击前都 `SetForegroundWindow`。如果新游戏的原版引擎会自动激活窗口，给它加一个
“允许自动激活”开关，并只在确实需要前台的任务里打开。异环的 `NTEInteraction.allow_auto_activate`
就是这种做法。

如果后台消息不生效，按步骤单独回退前台，不要一开始把整个游戏设成 `foreground_default=True`。

截图使用 `create_capture(window, screen=game.screen)`；优先 WGC，失败回退 PrintWindow。
游戏以管理员权限运行时，GardenPilot 也需要管理员权限，否则截图和输入会失败。

## 12. 第九步：运行报告、通知和诊断

不需要为新游戏单独写报告或通知：

- Worker 会用 `game_keys` 创建 `RunReportRecorder`，只截图该游戏窗口；
- 任务 key 会进入运行历史，任务卡片/周常任务行会显示最近结果；
- 计划结束会合并成一条通知；
- 通知里的任务名优先使用计划模块名，其次使用 `TaskSpec.name`；
- 失败时把原因写进异常/日志，通知会自动带失败原因；
- 任务结束后需要关闭游戏/启动器时，在模块的 `close_session()` 里按精确进程名处理。

不要在任务里直接写 Server酱、桌面通知或 HTML 报告。

## 13. 第十步：打包

不需要手改 `GardenPilot.spec`：在游戏模块里声明资源即可，spec 通过
`garden_pilot/build_manifest.py` 的 `module_bundle_entries()` 汇总全部模块声明：

- `bundle_dirs()`：模板、模型、图标、翻译、音频目录 `(相对 garden_pilot 的目录, 包内目标目录)`；
- `bundle_hidden_imports()`：延迟 import 的模块（如引擎子进程入口）；
- `bundle_pathex()` / `bundle_collect_packages()`：随附独立包加入 `sys.path` / `pathex` 并 `collect_all()`；
- 大型引擎使用延迟 import；
- 不要打包上游的安装器、更新器、账号体系或遥测；
- 新模块的资源路径在源码和 PyInstaller 下都要能解析（用 `paths.py` 的 `RESOURCE_DIR`）。

打包清单只依赖模块注册表与标准库，离线自检会调用 `module_bundle_entries()` 检查目录存在；
先不要主动打包 exe，只有用户明确要求时才运行 PyInstaller。

## 14. 验收清单

至少完成这些检查：

```text
python -m compileall -q garden_pilot garden_app.py run_garden.py
QT_QPA_PLATFORM=offscreen python -c "import garden_app"
python selftest.py
```

再人工检查：

- [ ] `GameProfile` 能找到新游戏窗口；
- [ ] `TaskSpec` key 唯一、`game` 与模块一致；
- [ ] `build_task()` 能返回任务对象；
- [ ] 通用页面能出现，或自定义页面能选中/运行/停止；
- [ ] 计划里能添加新模块，旧计划文件不受影响；
- [ ] 运行报告能生成，截图只包含目标游戏窗口；
- [ ] 停止任务不会等待无关进程；
- [ ] 任务结束后游戏/启动器能按需关闭；
- [ ] 通知里的任务名不会展开内部子步骤；
- [ ] 后台输入不会无谓把游戏拉到前台；
- [ ] 打包后模板/模型/图标路径仍然有效；
- [ ] 上游许可证和品牌清洗检查通过。

如果 `selftest.py` 里已有失败，先确认失败点是否属于本次改动；不要用新游戏掩盖旧的断言失败。

## 15. 常见坑

- **key 冲突**：新任务统一使用 `<game>_<task>`，不要复用 `daily`、`garden` 等旧 key。
- **循环 import**：`TaskSpec` 定义在 `garden_pilot/task_spec.py`，游戏模块从 `..task_spec` 导入；不要从 `..tasks.spec` 导入，模块也不要在顶层 import 全局 registry。
- **设置迁移**：旧字段要兼容；新增字段用默认值，不要清空用户配置。
- **计划兼容**：计划保存的是 key；改显示名可以，改 key 要保留旧 key 别名或迁移。
- **任务失败不拖垮队列**：Worker 会捕获普通异常并继续下一个任务；不要吞掉 `StopRequested`。
- **不要等所有子进程**：只关闭/等待声明的游戏和启动器进程，输入法、浏览器、更新器不应阻塞队列。
- **后台输入失败**：先针对单个任务回退前台，不要整组强制前台。
- **截图黑屏**：检查管理员权限、窗口是否最小化、WGC/PrintWindow 回退。
- **OCR 缺失**：`requires_ocr=True` 的任务要给出明确错误，不要静默失败。
- **品牌和许可证**：新模块名、类名、配置键、日志、界面不得带上游品牌；第三方许可证原文保留。
- **打包遗漏**：新资源必须加入 spec；否则源码能跑、exe 找不到模板。

## 16. 给其他对话的接入提示词

可以直接把下面这段复制到另一个对话，再补上游戏信息：

```text
请按 GardenPilot 的新游戏接入说明书接入 <游戏名>，遵守现有模块化结构：
GameProfile -> GameModule -> TaskSpec -> Task -> RunContext -> 计划/报告/通知。

已知信息：
- 游戏名 / 模块 key：<...>
- 客户端进程名：<...>
- 窗口标题 / 窗口类名：<...>
- 基准分辨率：<...>
- 上游项目 / 许可证：<...>
- 上游入口（Python 包/exe/main.py/命令行参数）：<...>
- 每日流程：<...>
- 需要的任务：<...>
- 哪些任务需要 OCR：<...>
- 哪些任务需要前台输入：<...>
- 模板/模型/图标资源位置：<...>
- 是否需要管理员权限：<...>
- 任务结束是否关闭游戏/启动器：<...>

先完成最小闭环：
1. 在 games.py 增加 GameProfile 并加入 GAMES；
2. 新建 garden_pilot/modules/<game>.py；
3. 新建 garden_pilot/<game>/settings.py 和 tasks/；
4. 增加 TaskSpec、build_task、schedule_modules；
5. 注册到 REGISTRY；
6. 先用通用分段页（每日任务 / 周常任务）跑通一个任务；需要设置表单就声明 `settings_schema()`；
7. 在模块里声明 `selftest_path = "garden_pilot.<game>.selftest"` 并写 `selftest.py` 的 `run()`；
8. 运行 compileall、offscreen import 和离线检查。

不要改现有游戏的任务 key 和旧计划文件；不要引入子会话、模拟器或外部脚本管理器；
不要在新任务里重复实现截图、输入、OCR、日志、报告和通知。
```

## 17. 最小交付定义

一次“接入完成”至少应包含：

- 一个可用的 `GameProfile`；
- 一个注册到 `REGISTRY` 的 `GameModule`；
- 至少一个可运行的 `TaskSpec` 和对应任务/引擎；
- 一个能运行、停止、显示日志和生成报告的页面；
- 一个可加入计划的 `schedule_modules()` 条目（如果这个游戏需要计划）；
- 配置读写和旧配置迁移；
- 资源打包配置；
- 更新后的 `selftest.py` key 顺序；
- 一段真实运行验证记录。

先做到“能跑、能停、能报告、能进计划”，再考虑特殊设置和更细的任务拆分。

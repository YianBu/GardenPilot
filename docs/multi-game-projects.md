# 多游戏内置模块设计

这份文档面向 GardenPilot 从“鸣潮 / 异环专用工具”扩展到“一个程序内置多个游戏自动化”的阶段。
这里的内置指自动化代码、模板、引擎和配置都随 GardenPilot 一起发布；用户只需要运行一个 GardenPilot，
不另外安装或调用外部脚本管理器。

## 目标和边界

- 所有游戏任务都在 GardenPilot 进程内或由 GardenPilot 直接拉起的游戏进程完成。
- 主桌面串行执行：一个游戏跑完，关闭游戏和启动器，再跑下一个。
- 不实现 Windows 子会话，不实现安卓模拟器管理。
- 保留现有的计划、补跑、运行锁、运行报告、托盘、快捷键、诊断和配置备份。
- 新增游戏时，尽量只增加游戏模块和资源，不改主窗口、任务注册表和计划代码。

## 现有结构为什么不够

当前把游戏、任务和界面耦合在几个固定位置：

- `garden_pilot/games.py` 的 `GAMES` 是静态元组，只包含鸣潮和异环。
- `garden_pilot/tasks/registry.py` 的 `TASK_SPECS` 是静态元组；
  `build_task()` 用 if/else 和字典分发到内置任务类。
- `garden_app.py` 的导航、`TaskBoard` 和设置页按游戏硬编码；
  自动计划只用 `engine` 和 `worker` 两种步骤。
- 每个游戏的分辨率、输入方式、启动器、资源目录和设置文件没有统一接口。

两个游戏时可以接受；增加到四五个游戏后，每加一个游戏都要同时改注册表、构建函数、
页面、导航、计划编排、打包清单和诊断，容易漏改，也不方便把某个游戏的引擎替换成新版本。

## 从参考实现保留哪些思路

参考的通用脚本管理器采用清单和适配器；GardenPilot 不需要它的外部项目安装、更新和子会话，
但下面这些设计仍然适用：

1. **元数据和执行分离。** 游戏名称、进程名、窗口、资源、任务列表、设置项写在模块里，
   运行器只认模块接口。
2. **游戏和任务分层。** 游戏档案回答“窗口在哪、怎么截图输入”；任务回答“这一步做什么”。
   一个游戏可以有每日、周常、钓鱼、活动等多个任务。
3. **结束条件明确。** 引擎自己返回、任务跑完、游戏退出、用户停止，要有统一的结果和原因，
   不能靠固定等待时间猜。
4. **只等待目标进程。** 关闭游戏和启动器时按声明的进程名精确匹配，不等待输入法、浏览器、
   更新器等无关子进程；停止任务时结束整棵目标进程树。
5. **运行目标独立于游戏。** 当前只支持主桌面，但接口上不要把主桌面写死；以后要加别的目标时，
   不需要重写任务。
6. **无人值守能力共用。** 运行期间阻止睡眠、计划前唤醒、失败通知、运行报告，这些应该由
   GardenPilot 统一提供，而不是每个游戏各做一套。

## 推荐结构

当前实现已将鸣潮引擎整理到 `garden_pilot/ww/engine`，并保留 `garden_pilot/daily_bridge.py` 兼容入口；共享 `gpcore` / `pyappify` 位于 `garden_pilot/runtime`。新的游戏模块继续按 `garden_pilot/<game>/` 隔离。

```
garden_pilot/
  modules/
    __init__.py
    base.py          # GameModule、RunContext、TaskSpec 接口
    registry.py      # 模块注册、任务索引、兼容旧 key
    ww.py            # 鸣潮模块元数据与任务规格（对应 garden_pilot/ww/）
    nte.py           # 包装现有 nte 任务和设置
    new_game.py      # 以后新增的游戏模块
  ww/                # 鸣潮页面、设置、运行控制、桥接与 engine/
  runtime/           # 共享 gpcore / pyappify 引擎运行时
  nte/               # 现有异环任务、设置和战斗资源
  new_game/          # 以后新增游戏的引擎、模板和资源
  games.py           # GameProfile 档案和窗口查找
  tasks/registry.py  # 保留兼容入口，内部改为查模块注册表
```

新增游戏时，主要增加 `garden_pilot/new_game/` 和 `garden_pilot/modules/new_game.py`，
再在打包配置里收集该模块的资源。`garden_app.py` 的导航和 `TaskBoard` 改成从模块生成。

### 1. `GameProfile`

`garden_pilot/games.py` 继续负责“怎么找到并操作一个游戏”，补齐多游戏需要的信息：

- `key`、显示名、副标题；
- 进程名、窗口标题提示、窗口类名；
- 基准分辨率、默认输入方式、截图后端偏好；
- 是否需要管理员；
- 启动器进程名、关闭顺序；
- 常见安装目录或启动器路径解析器；
- 模块自己的图标和资源目录。

`GameProfile` 只回答“这是什么游戏、窗口在哪、怎么截图和输入”，不回答“用哪个任务跑”。

### 2. `GameModule`

新增 `garden_pilot/modules/base.py`，定义每个游戏模块需要提供的能力：

```python
class GameModule(Protocol):
    key: str
    profile: GameProfile

    def task_specs(self) -> tuple[TaskSpec, ...]: ...
    def schedule_modules(self) -> tuple[tuple[str, str, str], ...]: ...
    def build_task(self, key: str, ctx: RunContext): ...
    def build_page(self, window): ...
    def load_settings(self) -> dict: ...
    def save_settings(self, values: dict) -> None: ...
    def diagnostics(self) -> list[CheckResult]: ...
    def close_session(self, on_log) -> bool: ...
```

其中 `build_page()` 可以返回完整自定义页面，也可以返回 `None`，由 GardenPilot 使用通用页面。
鸣潮和异环先保留现有页面，只是通过模块暴露；新游戏先用通用页面，等有特殊配置再定制。

`RunContext` 统一携带：

```python
@dataclass
class RunContext:
    game: GameProfile
    capture: WindowCapture
    input: GameInput
    ocr: TextRecognizer | None
    templates: TemplateSet | None
    on_log: Callable[[str], None]
    on_status: Callable[[str], None]
    on_frame: Callable[[np.ndarray], None]
    stop_check: Callable[[], bool]
```

这样任务实现不需要关心窗口查找、截图后端、OCR 初始化和日志转发。

### 3. `TaskSpec` 和任务注册表

`TaskSpec` 增加来源和顺序字段，key 使用“游戏前缀_任务”避免冲突：

```python
@dataclass(frozen=True)
class TaskSpec:
    key: str
    name: str
    description: str
    badge: str
    game: str
    kind: str = "task"       # engine | task
    group: str = "每日任务"
    requires_ocr: bool = True
    requires_foreground: bool = False
    order: int = 100
```

- `kind="engine"` 表示“完整每日流程”，由模块的引擎桥接执行；
- `kind="task"` 表示单个 `PilotTask`；
- `TaskRegistry` 在启动时收集所有模块的 `task_specs()`，生成统一索引；
- `tasks/registry.py` 的 `TASK_SPECS`、`get_spec()`、`build_task()` 保留为兼容入口，
  内部改为查注册表，避免一次性改遍 `garden_app.py`。

旧 key 必须保留别名：

- 鸣潮每日用 `ww_daily`，异环每日用 `nte_daily`。旧快捷方式中的 `daily` 与 `nte_routine` 仍可用。
- 新的 key 统一写成 `<game>_<task>`，计划文件不需要迁移。

### 4. 运行器

现有 `Worker` 已经做了“找窗口、建截图、建输入、逐个任务运行”的工作，可以把这段抽成
模块无关的运行器：

```python
def run_game_tasks(module, keys, ctx, on_finished):
    for key in keys:
        spec = registry.get(key)
        if spec.kind == "engine":
            module.run_engine(key, ctx)
        else:
            module.build_task(key, ctx).run()
```

运行器负责：

- 按 `group_by_game()` 分组，保持计划里的顺序；
- 进入一个游戏前检查窗口；游戏未启动时，由模块决定是否拉起游戏或启动器；
- 创建截图和输入对象，失败时给出明确日志；
- 传递停止信号；
- 任务结束后按配置关闭游戏和启动器；
- 把结果交给 `RunReportRecorder`，只截目标游戏窗口。

鸣潮每日和异环每日的登录、启动器处理留在各自模块里，不塞进通用运行器。

### 5. 页面和导航

`GardenWindow` 的导航改为从模块生成：

- 模块提供 `nav_label` 和 `build_page()`；
- 模块返回 `None` 时，使用通用 `GamePage`；
- 通用 `GamePage` = 现有 `TaskBoard` + 可选的设置区；
- `TaskBoard` 不再从全局 `TASK_SPECS` 过滤，而是接收模块传入的 specs；
- 页面标题、副标题、空状态文案由模块提供。

游戏数量少时可以直接放在左侧导航；超过五六个后，再加一个「游戏库」首页，
用卡片进入各游戏页面。第一版不必提前做游戏库。

> 2026-12-22 更新：已有五个游戏，已实现「游戏库」页（`garden_pilot/ui_library.py`）。
> 左侧导航固定为 计划任务 / 游戏库 / 运行报告 / 日志 / 设置；各游戏页从游戏库卡片进入，
> 侧栏高亮游戏库，页头带「← 游戏库」返回按钮；`_show_nav()` 仍接受游戏名以便自动流程切页。

### 6. 设置和资源

- 每个游戏使用 `config/<game>.json`，模块负责默认值、字段校验和旧版本迁移；
- 模板、模型、图标、截图基准放在 `garden_pilot/<game>/assets/`；
- 模块提供 `asset_dirs()`，打包时统一收集；
- 模块之间不要互相 import 引擎内部类；共享代码只放 `capture`、`input`、`ocr`、`reports`、
  `scheduler`、`paths` 这些基础模块；
- 模块的 `build_task()` 内部延迟 import 大型引擎，避免启动时加载所有模型。

### 7. 引擎边界和许可证

不同游戏的战斗逻辑差异很大，允许每个模块带自己的引擎，但边界要清楚：

- 共享运行时只有一份：截图、输入、OCR、日志、计划、报告、诊断；
- 每个游戏引擎只操作自己的游戏窗口和资源；
- 引擎目录、第三方许可证和版本号记录在模块元数据里；
- 从上游移植的代码继续遵守现有的品牌清洗规则，模块名、类名、配置键、日志前缀不使用上游品牌；
- `assets/THIRD_PARTY_LICENSE.txt` 保留原版权声明，新增引擎按同样方式补充许可证；
- 如果某个游戏只是现有每日引擎的一套新配置，优先扩展 `garden_pilot/ww/` 的桥接配置，不要复制第二份运行时。

## 计划、队列和完成标记

现有 `plans.py` 不需要改数据结构，`task_keys` 继续存任务 key。需要补的是：

- 计划步骤按 `TaskSpec.game` 分组，外部模块任务自然参与；
- 每个游戏模块可以声明“每日任务完成后是否关闭游戏和启动器”；
- 计划完成标记继续按计划 ID 或 key 写入 `logs/plan_*.done`；
- 运行锁继续用现有的 `AutoRunLock`，确保两个计划不会同时操作游戏；
- 队列运行中允许用户取消尚未执行的任务；已经开始的模块不强杀，等它返回或用户点停止；
- 计划失败时不写完成标记，保留补跑机会。

## 通知

通知是跨游戏共用的能力，放在 `garden_pilot/notifications.py`，不放进游戏模块。

### 建议优先支持的渠道

| 类型 | 渠道 | 说明 |
| --- | --- | --- |
| 本地 | Windows 托盘 / Toast | 已有托盘通知，保留；可加声音提示 |
| 国内推送 | Server酱 | 配置最简单，适合个人微信 |
| 国内推送 | PushPlus | 微信推送，支持群组和主题 |
| 国内推送 | WxPusher | 微信推送，适合多设备 |
| 国内推送 | PushDeer | 自建或官方服务 |
| 国内推送 | Qmsg酱 | QQ 推送，适合 QQ 用户 |
| 企业协作 | 企业微信机器人 | Webhook，适合群通知 |
| 企业协作 | 钉钉机器人 | Webhook，支持加签 |
| 企业协作 | 飞书机器人 | Webhook，支持签名校验 |
| iOS | Bark | 简单、稳定，适合 iPhone |
| 国际 | Telegram Bot | 需要网络条件；支持发送文档 |
| 国际 | Discord Webhook | 支持附件，适合发送 HTML 报告 |
| 国际 | Slack Webhook | 团队频道通知 |
| 自托管 | ntfy | 手机和桌面都能收，支持自建 |
| 自托管 | Gotify | 自建推送服务 |
| 邮件 | SMTP | QQ、163、Outlook、Gmail 等；适合附报告 |
| 通用 | 自定义 Webhook | JSON POST，覆盖 Home Assistant、IFTTT、Zapier、自建服务 |
| 可选 | 短信 | Twilio、阿里云短信等，按条计费，不建议默认做 |

本轮只实现 **Server酱**；现有托盘通知保留，其他渠道暂不排期。
通知配置和发送逻辑放在 `garden_pilot/notifications.py`，以后要加渠道再加适配器。

### 通知设计

- 配置文件：`config/notifications.json`；
- 公共开关：启用通知、仅在失败/有问题时通知、是否包含运行报告；
- 每个渠道独立启用、独立测试按钮；
- 发送在后台线程，设置超时和有限重试，不能阻塞队列；
- 日志里只显示渠道名和结果，不打印 token、webhook 密钥、SMTP 密码；
- 通知内容：游戏/任务名、结果、耗时、问题数、失败原因、报告路径；
- 邮件和 Discord 可以附带 HTML 报告；其他渠道发送摘要和报告文件名；
- 如果用户配置了多个渠道，一个失败不影响其他渠道，最后汇总失败渠道。

## 计划唤醒和保持唤醒

- 队列运行期间用 `SetThreadExecutionState(ES_CONTINUOUS | ES_SYSTEM_REQUIRED)` 阻止系统睡眠，
  队列结束或用户停止时恢复；
- 内部计划要求 GardenPilot 一直在运行；电脑睡眠时不会触发。已实现隐藏的「计划唤醒」
  Windows 任务：只以 `--background` 拉起后台 GardenPilot，不携带任务列表，由内部计划
  判断是否到点；旧的按任务列表启动的 Windows 触发器在唤醒任务创建成功后停用；
- 不要把计划本体搬回 Windows 任务计划程序，否则会重新出现两套调度；
- 不恢复“全部任务完成后关机”；睡眠/休眠可以作为独立的用户选项，后续再评估。

## 打包和启动速度

- PyInstaller 继续使用 one-dir；模块资源通过 `asset_dirs()` 收集；
- 导航和模块元数据在启动时加载，任务类和引擎在进入页面或运行时延迟 import；
- 大模型、模板和战斗资源不要在主窗口初始化时全部加载；
- 新增模块后更新 `GardenPilot.spec` 的 datas/binaries；
- 启动页可以先显示项目列表，再异步加载各游戏状态。

## 推荐里程碑

### 里程碑 1：抽出模块层，行为不变

- [x] 新增 `garden_pilot/modules/base.py`、`registry.py`；
- [x] 用模块包装鸣潮 `ww/` 与兼容桥接；
- [x] 用 `nte.py` 包装现有 NTE 任务和设置；
- [x] `TASK_SPECS`、`get_spec()`、`build_task()` 改为兼容入口；
- [x] `TaskBoard` 改为接收模块 specs；
- [x] 把 `garden_app.py` 里 `_nav_index()`、`_current_board()`、`_last_game_page` 等按 0/1/2 索引判断的代码
      改成按 game key 查找页面和面板；
- [ ] `boards`、`nte_panels` 等按游戏维护的容器合并成按模块 key 索引的字典；NTE 仍保留自定义面板列表；
- [x] 现有任务 key、计划文件、运行报告保持不变。

验收：现有鸣潮、异环任务 key 和计划顺序不变；旧 `schedule_plans.json` 不需要迁移。
任务注册表、计划逻辑和模块导入检查已通过；`selftest.py` 当前的失败仍在既有 NTE 登录点击断言，
与模块层改动无关。

### 里程碑 2：接入第三个游戏

- [ ] 新增 `garden_pilot/<game>/` 和 `modules/<game>.py`；
- [x] 通用 `GamePage` 自动出现在导航；
- [ ] 设置、资源、截图、输入、诊断走统一接口；
- [ ] 计划里可以添加该游戏的每日/周常任务。

验收：新增一个游戏只改模块、资源和打包清单；主窗口和计划代码不需要为新游戏加分支。

### 里程碑 3：生命周期和诊断

- [ ] 每游戏设置迁移、资源检查、窗口/管理员/模型诊断；
- [ ] 游戏启动器和关闭顺序由模块声明；
- [ ] 版本号、更新说明和第三方许可证显示；
- [ ] 日志导出包含各游戏报告。

### 里程碑 4：无人值守

- [ ] 运行期间阻止睡眠；
- [ ] 计划前唤醒；
- [x] Server酱通知、仅失败通知、测试按钮；
- [ ] 非阻塞的安装/更新提示（如果以后需要）。

## 不建议现在做的部分

- Windows 子会话：用户明确不需要。
- 安卓模拟器：用户明确不需要；以后要接安卓游戏再单独设计。
- 外部脚本项目安装器和更新器：不符合“一个 GardenPilot 直接跑”的目标。
- 子会话代理、RDP 凭据、模拟器 ADB：先不做。
- 全部任务完成后关机：保持现有约定，不恢复。

## 结论

多游戏内置的关键是“模块化”，不是“项目化”。先把现有鸣潮和异环包装成两个 `GameModule`，
让任务注册表、页面、设置、关闭逻辑都从模块获取；第三个游戏就可以按同一接口接入。
这样仍然是一个 GardenPilot，用户不需要管理外部脚本，也不会因为新增游戏而改乱主窗口和计划代码。

## 新增一个游戏的最短路径

1. 在 `garden_pilot/games.py` 增加 `GameProfile`，填进程名、窗口标题、窗口类名和分辨率。
2. 新建 `garden_pilot/<game>/`，放该游戏的设置、任务、模板和引擎。
3. 新建 `garden_pilot/modules/<game>.py`，提供 `task_specs()`、`schedule_modules()`、
   `build_task()` 和 `close_session()`。
4. 在 `garden_pilot/modules/registry.py` 的 `REGISTRY` 里登记新模块。
5. 如果页面需要专属设置表单，在游戏模块里重写 `build_page(window)` 返回自定义页面；否则 `GenericGamePage` 通用分段页（每日任务 / 周常任务）会自动出现，不需要改 `garden_app.py`。
6. 在 `GardenPilot.spec` 收集新模块的模板、模型和图标，并运行离线自检。

接入时优先复用 `garden_pilot/capture.py`、`input.py`、`ocr.py`、`run_reports.py` 和
`tasks/base.py`，不要在游戏模块里重复实现截图、输入、日志和报告。

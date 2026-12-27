# Windows 子会话

GardenPilot 的「子会话」把游戏自动化（鸣潮、异环、蓝色星原、白银之城与二重螺旋云游戏）放进当前用户的 **Windows 子会话**（嵌套的本地回环 RDP 会话）里运行。游戏、游戏官方启动器、截图、点击与引擎都在子会话内完成，Windows 主桌面的鼠标和键盘不会被自动化占用；GardenPilot 主界面、计划、日志、报告和通知仍留在主桌面。做法参考同类脚本管理器的子会话实现。

二重螺旋是 Playwright 接管的浏览器云游戏：启用子会话后，它的引擎辅助 Python 进程与云游戏 Edge（含 CDP 输入、窗口截图）都在子会话内启动和运行，云游戏窗口不会出现在主桌面；不启用时保持原来的主桌面云游戏方式。

## 使用

1. 以管理员身份启动 GardenPilot（`GardenPilot.bat` / `run_source.bat`），打开 **设置 → 子会话**。
2. 如果「Windows 支持」显示未启用，点「启用 Windows 子会话」（需要管理员，可能需重启电脑）。
   本机已经启用了 Windows 子会话时不需要这一步。
3. 在「游戏库」页每张游戏卡片右下角的「运行位置」下拉框里选择「主桌面」或「子会话」（选项按该游戏是否支持子会话提供；选择立即保存，同一游戏的本次运行保持原位置，默认全部为主桌面）。设置页「子会话」分段只放全局项：启用 Windows 子会话、连接/预览、登录密码、`elevate` 与 `close_on_exit` 选项。
4. 之后从游戏页、计划任务、托盘或快捷键启动这些游戏的任务时，GardenPilot 会自动：
   - 检查/启用 Windows 子会话；
   - 通过内嵌的本地回环 RDP 控件（`ConnectToChildSession`）登录子会话（1920×1080）；
   - 通过会话令牌 / 一次性 SYSTEM 计划任务 / UAC 助手把子会话运行器启动进子会话；
   - 把启动器、任务队列（Worker）或鸣潮每日引擎交给运行器在子会话内执行，宿主机转发日志、状态、停止与结果，报告与计划衔接与桌面运行一致；
   - 运行成功后按「完成后退出游戏」关闭子会话里的游戏。切换游戏前确认上一款已退出，退出 GardenPilot 时按设置注销子会话。
   - 子会话运行器断开或关闭请求失败时，主桌面上的游戏和启动器会保留。切换游戏时，若未确认上一款退出，计划会在 3 秒后重试。首次请求发出满 2 分钟后不再发起新的关闭请求。已发出的请求仍等待结果，若最终无法确认退出，计划记为失败并停止后续任务。
5. 需要看子会话画面或手动登录时：
   - 运行期间用鼠标移到屏幕右上角的**悬浮窗**：子会话任务运行时卡片底部有「子会话监控」开关，打开即独立显示 **GardenPilot · 子会话监控** 窗口（实时 RDP 画面），关闭只是隐藏窗口，任务继续运行；右侧同时显示「子会话 #N · 运行中 / 已连接」。
   - 或者点 **设置 → 子会话 → 连接子会话并打开画面**（空闲时也可用）。预览窗口默认 **只读**（不把主桌面的鼠标键盘传进子会话）；需要操作时取消勾选「只读预览」。关闭预览窗口只是隐藏画面，子会话继续运行。
   - 主窗口页头在检测到子会话时显示「子会话运行中」（连接中显示「正在连接子会话…」），否则显示「未检测到子会话」；页头标签是状态提示，不代替悬浮窗开关。
6. Windows 自动登录子会话失败时（例如微软账户使用 PIN 登录），在「子会话登录密码」里填写该账户的 Windows 密码（不是 PIN）并保存。密码只保存在当前 Windows 用户的凭据管理器（Generic 凭据 `GardenPilot/child-session/localhost`），写入失败时退回 DPAPI 加密文件 `config/child_session_cred.dat`；日志不会输出密码。

## 配置

`config/child_session.json`：

```json
{
  "games": {"wuthering": false, "nte": false, "ap": false, "sp": false},
  "elevate": true,
  "view_only": true,
  "close_on_exit": true,
  "close_apps": ["QQ.exe", "QQMusic.exe", "WeChat.exe", "Weixin.exe", "OneDrive.exe", "Discord.exe", "Telegram.exe"]
}
```

- `elevate`：以管理员身份运行子会话运行器（游戏以管理员运行时必须开启，否则输入会被 UIPI 拦截）。
- `view_only`：预览默认只读。也可以在预览窗口底栏切换，切换会写回该配置。
- `close_on_exit`：退出 GardenPilot 时注销子会话并关闭其中的游戏。
- 计划卡片的「完成后注销子会话」：计划跑完后关闭并注销子会话（其中的游戏随之关闭），GardenPilot 继续在托盘运行。它与「完成后自动退出」、`close_on_exit` 相互独立；手动停止、超时或仍有排队计划时不注销，排队计划全部完成后才注销。
- `close_apps`：子会话登录后前 3 分钟内只在子会话里关闭这些启动项，避免重复拉起整套开机启动软件（主桌面不受影响）。

## 结构与流程

- `garden_pilot/child_session/manager.py`：宿主机管理器（连接子会话、启动运行器、派发步骤、预览、退出清理）。
- `garden_pilot/child_session/rdp.py` / `view.py`：ATL `AtlAxWin` + comtypes 托管 `MsRdpClient9NotSafeForScripting`，设置 `ConnectToChildSession = True`；独立监控窗口 `ChildSessionPreview`（标题「GardenPilot · 子会话监控」，显示/隐藏时发 `visibility_changed`）。
- `garden_pilot/child_session/win_api.py`：WTS 子会话 API（启用/查询/判断是否在子会话/注销）、回环 RDP 证书预信任、登录用户名推断。
- `garden_pilot/child_session/launcher.py`：用 `CreateProcessAsUserW`（令牌）或一次性 SYSTEM 计划任务 / UAC 助手把运行器启动进子会话。
- `garden_pilot/child_session/runner.py`：在子会话内运行的服务器（命名管道 `\\.\pipe\GardenPilot-child-runner-<项目哈希>` 为主通道，同时保留随机端口的本地回环 TCP 兼容旧客户端；令牌与端口、管道名写在 `cache/child_session/runner.json`）。启动后用 `hello + ping` 自检两条通道并写日志 `self-check pipe=ok tcp=ok`。运行器版本 3 支持单项测试 `run_test`，宿主与运行器需同步重启。运行报告的 `run_location` 保存双方版本、构建标识和会话身份。执行 `run_worker`（复用 `orchestration.executor.Worker`，运行前调用模块 `prepare_run`；二重螺旋会在这里启动引擎辅助进程与 Playwright Edge）、`run_engine`（`ww.bridge.run_engine`）、`launch`（各游戏官方启动逻辑）与 `close_session`，并转发 `log/status/failed/finished` 事件；登录后清理子会话里的配置启动项并关闭 SystemApps 权限错误弹框。
- `garden_pilot/child_session/client.py` / `protocol.py`：宿主机与运行器的 JSON 行协议与客户端。**命名管道是主通道**：它走内核对象命名空间，跨会话、跨完整性级别可达，不经过 TCP/IP 栈。实机测得在 Windows 11 子会话里，从主桌面连子会话里的 `127.0.0.1` 监听端口会一直停在 `SYN_SENT`（本机装有 WFP 过滤驱动，疑似过滤了跨会话回环），而子会话内自连正常；命名管道不受影响，仍走 TCP 回环的环境自动兼容。管道用重叠 I/O（`_winapi`），读写互不阻塞，读线程不设空闲超时（超时只作用于握手与请求应答）。管道连不上时才退回本地回环 TCP。管道 DACL 只允许当前用户、SYSTEM 与 Administrators。
- 关闭范围内的进程按 Windows 会话过滤（`session.py` 的 `_in_own_session`、`nte/launcher.py` 的 `_named_processes`）：子会话运行器里执行「完成后退出游戏 / 关闭会话」只结束子会话里的游戏与启动器，不会误关主桌面上用户自己开着的同款游戏。
- `garden_pilot/child_session/executors.py`：`ChildPilotWorker`（替代本地 `Worker`）、`ChildLaunchExecutor`（替代本地启动器执行器）。
- 启动时由 `GardenWindow._pin_location()` 读取位置。启动器、Worker、引擎、报告和关闭步骤共用 `RunLocation`。首次连接绑定 Windows 会话号和运行器进程号。已存在的配置损坏、会话变化或无法确认原进程时，停止派发。首次使用且没有配置文件时默认在主桌面执行。
- 所有游戏共用一个串行计划。关闭上一款后才启动下一款。独立的「完成后注销子会话」选项仍由计划管理。
- 串行计划和仅用于兼容测试的旧并行路径共用 [GameReleaseWait](../garden_pilot/orchestration/state.py) 判定退出、重试和超时。每次关闭只接受一次结果，旧请求的回调不会解除新请求的等待状态。边界用例见[会话关闭测试](../tests/test_session_close.py)。
- 设置面板：`ui_settings/child_session_panel.py`（设置页「子会话」分段，只含全局选项/密码/预览；逐游戏运行位置在游戏库卡片右下角的下拉框：`ui_library.py` 的 `GameLibraryCard.session_combo` / `session_mode_changed` 与 `GameLibraryPage.session_mode_changed`，选项为「主桌面 / 子会话」，是否提供「子会话」由模块 `supports_child_session` 决定，由 `garden_app.py:_on_library_session_mode_changed` 写入配置）。

## 命令与停止

宿主与运行器需要使用同一版本。升级后请在任务空闲时重启旧宿主和运行器。每条长命令都有独立的 `job_id`，停止请求和回传事件只作用于对应任务。等待就绪锁和命令锁各限 90 秒，命令确认限 20 秒。启动器执行上限 10 分钟，关闭命令 30 秒，普通任务及引擎步骤 6 小时。计划自己的超时限制仍可提前停止整份计划。

排队期间取消不会启动游戏。已发出的命令收到停止请求后最多再等 10 秒。如断线或超时导致无法确认结束，后续命令须先确认运行器空闲。若当前游戏未确认退出，计划不会启动下一款游戏。

### 停止归属和结束确认

运行器每次只接收一个长命令。停止命令必须来自发起该任务的连接，并带有相同的任务编号。缺号、迟到和其他连接的请求均被拒绝。重复停止只触发一次清理。其他连接也不能在任务运行中退出运行器。发起连接意外断开时，运行器请求停止，直到任务返回才释放位置。

管理器整批取消时，同时作废此前进入准备或排队的请求。后续重新连接不会恢复这批请求。取消发生在等待命令确认期间时，宿主向原任务发送停止请求，并保留未确认状态。执行过程中已确认的停止或超时不会被晚到的成功结果覆盖。

如果设置页或监控窗口显示“上一步结束待确认”，计划会跳过自动注销。收到有效的空闲探测应答，或在下一次命令派发前确认运行器空闲后，才能继续使用这个位置。手动注销和退出应用沿用原设置。

### 离线并发验证

在项目根目录执行 `python -m tools.child_session_probe` 查看单轮明细，执行 `python -m tools.child_session_probe --rounds 20` 查看多轮中位数、P95 和最大值。测试只使用进程内的模拟任务和成对的本地套接字，不启动实际运行器服务、连接游戏或发送键鼠输入。

- 串行对照共用一个客户端和一个运行器。另有[协议测试](../tests/test_p4_child_session.py)验证第二条连接无法抢占正在执行的运行器。
- 双端点实验在同一进程构造两个独立的模拟运行器，共享一把模拟前台输入锁。每个模拟任务先等待 40 毫秒，再独占输入 20 毫秒。系统调度可能拉长等待。分别取消两边时，另一边必须能完成，日志、状态、任务和结果的归属必须一致。
- `total_ms` 从宿主提交首项到收到两项结果，排除连接握手。`overlap_ms` 为两项模拟工作区间的交集，含同步等待。`focus_overlap_ms` 为模拟前台输入区间交集。`max_focus_wait_ms` 取该轮两项等待前台锁的较大值。任一次结果归属或独立取消不符合预期时，工具以错误退出。

实验无法判断真实窗口是否抢焦点，也不验证两个完整引擎可以共用桌面。正式计划保持单队列，二重螺旋仍在最后，白银之城跨会话启动仍先确认主桌面指定启动器退出。

### 白银之城启动器交接

白银之城官方启动器可能复用主桌面实例。在子会话已就绪、启动命令已取得执行权后，宿主会直接结束主桌面的白银之城启动器及其同名监控组件，再复查进程是否已退出。通用的 `Launcher.exe` 必须同时匹配白银之城安装路径标识。此步骤不会关闭主桌面游戏客户端或其他会话的进程。取消、权限不足或退出未确认时不发送启动命令。

运行中可以切换侧边栏页面。悬浮窗显示当前游戏和它的执行步骤，其他游戏和排队计划仍可在计划页查看。切换游戏时先显示正在退出的游戏，确认关闭后再切换。

## 限制

- 需要 Windows 10/11 专业版或更高版本，并启用 Windows 子会话；首次启用需要管理员权限。
- 子会话里是最多 1920×1080 的独立桌面，游戏保持窗口化/无边框，与桌面运行时一样按 1920×1080 内容区适配。
- 子会话的报告只使用运行器回传的 JPEG 画面。普通任务最多每两秒回传一次预览，任务没有近期预览时尝试复用其截图会话采集结束帧。独立每日引擎每三秒在子会话采样一次。子会话报告不启用宿主机本地录像或补截图。未收到画面时在 `report.json` 的 `run_location.missing_frames` 中说明。游戏页的手动截图按钮跳过子会话，请在悬浮窗打开预览。
- 主桌面的快捷键（F9/F10）仍可停止子会话里的任务；运行器在宿主机断开时会停止当前步骤。
- 子会话里运行的仍是 GardenPilot/引擎原有逻辑，游戏内的登录弹窗、更新确认等需要在子会话画面内手动处理一次。

# Windows 子会话

GardenPilot 的「子会话」把游戏自动化（鸣潮、异环、蓝色星原、白银之城与二重螺旋云游戏）放进当前用户的 **Windows 子会话**（嵌套的本地回环 RDP 会话）里运行。游戏、游戏官方启动器、截图、点击与引擎都在子会话内完成，Windows 主桌面的鼠标和键盘不会被自动化占用；GardenPilot 主界面、计划、日志、报告和通知仍留在主桌面。做法参考同类脚本管理器的子会话实现。

二重螺旋是 Playwright 接管的浏览器云游戏：启用子会话后，它的引擎辅助 Python 进程与云游戏 Edge（含 CDP 输入、窗口截图）都在子会话内启动和运行，云游戏窗口不会出现在主桌面；不启用时保持原来的主桌面云游戏方式。

## 使用

1. 以管理员身份启动 GardenPilot（`GardenPilot.bat` / `run_source.bat`），打开 **设置 → 子会话**。
2. 如果「Windows 支持」显示未启用，点「启用 Windows 子会话」（需要管理员，可能需重启电脑）。
   本机已经启用了 Windows 子会话时不需要这一步。
3. 在「游戏库」页每张游戏卡片右下角的「运行位置」下拉框里选择「主桌面」或「子会话」（选项按该游戏是否支持子会话提供；选择立即生效并写入配置，默认全部为主桌面）。设置页「子会话」分段只放全局项：启用 Windows 子会话、连接/预览、登录密码、`elevate` 与 `close_on_exit` 选项。
4. 之后从游戏页、计划任务、托盘或快捷键启动这些游戏的任务时，GardenPilot 会自动：
   - 检查/启用 Windows 子会话；
   - 通过内嵌的本地回环 RDP 控件（`ConnectToChildSession`）登录子会话（1920×1080）；
   - 通过会话令牌 / 一次性 SYSTEM 计划任务 / UAC 助手把子会话运行器启动进子会话；
   - 把启动器、任务队列（Worker）或鸣潮每日引擎交给运行器在子会话内执行，宿主机转发日志、状态、停止与结果，报告与计划衔接与桌面运行一致；
   - 运行成功后按「完成后退出游戏」关闭子会话里的游戏。切换游戏前确认上一款已退出，退出 GardenPilot 时按设置注销子会话。
   - 子会话运行器断开或关闭请求失败时，主桌面上的游戏和启动器会保留。计划切换游戏时每 3 秒重试，等待满 2 分钟后仍无法确认退出就将该行记为失败，停止该行后续任务。另一行可继续执行。
5. 需要看子会话画面或手动登录时，点 **连接子会话并打开画面**。预览窗口默认 **只读**（不把主桌面的鼠标键盘传进子会话）；需要操作时取消勾选「只读预览」。关闭预览窗口只是隐藏画面，子会话继续运行。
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
- `close_apps`：子会话登录后前 3 分钟内只在子会话里关闭这些启动项，避免重复拉起整套开机启动软件（主桌面不受影响）。

## 结构与流程

- `garden_pilot/child_session/manager.py`：宿主机管理器（连接子会话、启动运行器、派发步骤、预览、退出清理）。
- `garden_pilot/child_session/rdp.py` / `view.py`：ATL `AtlAxWin` + comtypes 托管 `MsRdpClient9NotSafeForScripting`，设置 `ConnectToChildSession = True`；预览窗口 `ChildSessionPreview`。
- `garden_pilot/child_session/win_api.py`：WTS 子会话 API（启用/查询/判断是否在子会话/注销）、回环 RDP 证书预信任、登录用户名推断。
- `garden_pilot/child_session/launcher.py`：用 `CreateProcessAsUserW`（令牌）或一次性 SYSTEM 计划任务 / UAC 助手把运行器启动进子会话。
- `garden_pilot/child_session/runner.py`：在子会话内运行的服务器（命名管道 `\\.\pipe\GardenPilot-child-runner-<项目哈希>` 为主通道，同时保留随机端口的本地回环 TCP 兼容旧客户端；令牌与端口、管道名写在 `cache/child_session/runner.json`）。启动后用 `hello + ping` 自检两条通道并写日志 `self-check pipe=ok tcp=ok`。执行 `run_worker`（复用 `orchestration.executor.Worker`，运行前调用模块 `prepare_run`；二重螺旋会在这里启动引擎辅助进程与 Playwright Edge）、`run_engine`（`ww.bridge.run_engine`）、`launch`（各游戏官方启动逻辑）与 `close_session`，并转发 `log/status/failed/finished` 事件；登录后清理子会话里的配置启动项并关闭 SystemApps 权限错误弹框。
- `garden_pilot/child_session/client.py` / `protocol.py`：宿主机与运行器的 JSON 行协议与客户端。**命名管道是主通道**：它走内核对象命名空间，跨会话、跨完整性级别可达，不经过 TCP/IP 栈。实机测得在 Windows 11 子会话里，从主桌面连子会话里的 `127.0.0.1` 监听端口会一直停在 `SYN_SENT`（本机装有 WFP 过滤驱动，疑似过滤了跨会话回环），而子会话内自连正常；命名管道不受影响，仍走 TCP 回环的环境自动兼容。管道用重叠 I/O（`_winapi`），读写互不阻塞，读线程不设空闲超时（超时只作用于握手与请求应答）。管道连不上时才退回本地回环 TCP。管道 DACL 只允许当前用户、SYSTEM 与 Administrators。
- 关闭范围内的进程按 Windows 会话过滤（`session.py` 的 `_in_own_session`、`nte/launcher.py` 的 `_named_processes`）：子会话运行器里执行「完成后退出游戏 / 关闭会话」只结束子会话里的游戏与启动器，不会误关主桌面上用户自己开着的同款游戏。
- `garden_pilot/child_session/executors.py`：`ChildPilotWorker`（替代本地 `Worker`）、`ChildLaunchExecutor`（替代本地启动器执行器）。
- 接入点：`orchestration/steps.py` 的 `WorkerStepExecutor` 按 `child_session.enabled_for_keys()` 选择代理；`garden_app.py` 的 `start()` / `_start_launch_step()` / `_hotkey_start_board()`；`orchestration/lanes.py` 的客户端轨启动与窗口检查；`ww/runtime.py` 的 `WwEngineWorker`；`session.close_game_session()`、`nte.launcher.close_nte_session()` 与 `dna.DnaModule.close_after_run()` 的关闭路由。二重螺旋的云游戏引擎由运行器里的 `Worker` 启动（辅助进程与 Edge 自动落在子会话），因此不需要单独的子会话启动器步骤。
- 设置面板：`ui_settings/child_session_panel.py`（设置页「子会话」分段，只含全局选项/密码/预览；逐游戏运行位置在游戏库卡片右下角的下拉框：`ui_library.py` 的 `GameLibraryCard.session_combo` / `session_mode_changed` 与 `GameLibraryPage.session_mode_changed`，选项为「主桌面 / 子会话」，是否提供「子会话」由模块 `supports_child_session` 决定，由 `garden_app.py:_on_library_session_mode_changed` 写入配置）。

## 限制

- 需要 Windows 10/11 专业版或更高版本，并启用 Windows 子会话；首次启用需要管理员权限。
- 子会话里是最多 1920×1080 的独立桌面，游戏保持窗口化/无边框，与桌面运行时一样按 1920×1080 内容区适配。
- 子会话模式下宿主机截图（游戏页预览帧、截图按钮、角色中心/赠礼预览、测试页）仍读取主桌面窗口，子会话里的游戏窗口不会出现在主桌面；日志、状态、派发与结果正常。
- 主桌面的快捷键（F9/F10）仍可停止子会话里的任务；运行器在宿主机断开时会停止当前步骤。
- 子会话里运行的仍是 GardenPilot/引擎原有逻辑，游戏内的登录弹窗、更新确认等需要在子会话画面内手动处理一次。

# GardenPilot 通知方案

## 结论

`OCNFarmer` 里的通知方案可以走通，但它走的是 **Server酱3**，不是企业微信。
它的做法是：用户在插件里填入 Server酱的 API URL，插件用表单 POST 发送 `title` 和 `desp`，
并在问题、寻宝完成、塔到达、天气等事件触发。这个模式适合作为 GardenPilot 的其中一种渠道，
但不应该把 GardenPilot 的通知层写成只支持 Server酱。

本轮只实现 Server酱3，其他渠道暂不排期。代码仍然把“消息内容”和“发送渠道”分开，
以后要加 Bark、邮件或 Webhook 时不需要改运行队列和报告代码。

## OCNFarmer 的实现

从插件配置和程序集里可以看到这些字段：

- `ServerChanEnabled`：是否启用；
- `ServerChanApiUrl`：Server酱3 的完整 API URL；
- `ServerChanBypassProxy`：发送时是否绕过系统代理；
- `NotifyProblem`、`NotifyTreasureComplete`、`NotifyTowerArrival`、`NotifyTowerWeather`：按事件通知；
- `ServerChanExpanded`：设置区是否展开。

界面文案里明确写了“在此处填写 Server酱 SendKey 页面获取到的 API URL”，
并提供了“显示/隐藏 API URL”“发送通知测试”和 Server酱3 文档链接。

发送实现上：

- 用 `HttpClient` 异步 POST；
- 请求体是 `FormUrlEncodedContent`，字段为 `title` 和 `desp`；
- 根据 `IsSuccessStatusCode` 和状态码写日志；
- 发送任务进入队列，避免阻塞游戏线程；
- 可以选择绕过系统代理，适合 Windows 上代理软件干扰推送的情况；
- 有测试按钮，测试消息直接走同一条发送路径。

这套实现的价值不在“Server酱”本身，而在于它把配置、测试、异步发送、失败日志和代理绕过分开了。
GardenPilot 可以沿用这些设计，把“发送到哪个渠道”换成适配器。

## 渠道对比

| 渠道 | 手机看到消息的位置 | 配置难度 | 适合场景 | 备注 |
| --- | --- | --- | --- | --- |
| Server酱3 | 微信服务号 | 低 | 个人、国内网络 | OCNFarmer 已验证；免费额度有限 |
| 企业微信群机器人 | 企业微信 App | 低 | 个人或团队群 | 需要群；约 20 条/分钟限制 |
| Bark | iPhone 通知中心 | 低 | iOS 用户 | 需要 Bark App 和密钥 |
| SMTP 邮件 | 邮箱 App | 中 | 需要报告附件、长期留存 | QQ/163 需要授权码 |
| ntfy | ntfy App / 网页 | 低 | 自建、跨平台 | 公共服务器或自建 |
| Telegram Bot | Telegram | 中 | 能稳定访问 Telegram | 国内网络可能需要代理 |
| 自定义 Webhook | 由接收端决定 | 中 | Home Assistant、n8n、自建服务 | 最灵活，能覆盖很多渠道 |
| PushPlus / WxPusher | 微信 | 低 | 国内个人推送 | 需要注册和 token |
| Discord / Slack | 对应 App | 低 | 团队或海外 | Webhook 简单，国内访问看网络 |

如果你只是想在手机上看 GardenPilot 的结果，Server酱3 是最省事的一条路：

- 想在 **微信** 里看：Server酱3；
- 想在 **企业微信** 里看：企业微信群机器人；
- 想不依赖第三方账号：Bark 或自建 ntfy；
- 想要报告附件：SMTP 邮件。

以上企业微信、Bark、邮件、ntfy 仅作为以后可选的资料，本轮不实现。

## 推荐架构

新增 `garden_pilot/notifications.py`，分成四层：

```python
@dataclass
class RunSummary:
    title: str
    outcome: str          # success / failed / stopped
    started_at: str
    duration_seconds: int
    tasks: list[str]
    issues: int
    failed_task: str
    error: str
    report_path: str

class NotificationChannel(Protocol):
    def send(self, summary: RunSummary) -> ChannelResult: ...
    def test(self) -> ChannelResult: ...
```

渠道实现：

- 本轮只有 `ServerChanChannel`：表单 POST `title`、`desp` 到配置的 API URL；
- 企业微信、Webhook、Bark、SMTP、ntfy 等接口先不实现，保留为以后扩展方向。

发送层：

- 一个后台守护线程，队列运行结束后异步发送；
- 超时和失败只影响本次通知，不阻塞队列；
- 日志只记录渠道名、状态码和错误摘要，不记录 API URL、token、密码；
- 支持“每个计划发送一条汇总”而不是每个任务发一条，避免触发频率限制；
- 支持“仅失败/有问题时通知”和“总是通知”；
- 设置页有“发送测试消息”按钮。

通知里的“任务”按计划模块显示：异环每日会显示为“异环每日”，
内部的一咖舍、羁遇赠礼、每日领取等子任务不会逐个列出，避免消息被内部步骤撑长。
失败时单独给出“游戏 + 失败流程”，例如“异环 · 异象界域（异环每日）”，
这样一眼能看出是哪款游戏的哪个流程没有完成。

## 配置格式

当前实现保存到 `config/notifications.json`，字段是扁平的：

```json
{
  "enabled": false,
  "api_url": "https://<uid>.push.ft07.com/send/<sendkey>.send",
  "bypass_proxy": true,
  "notify_on": "auto",
  "timeout_seconds": 10
}
```

`notify_on` 取值：`always`、`failure`、`auto`。
`auto` 只通知计划任务，不通知手动运行，适合不想被手动测试打扰的场景。

## 消息格式

### Server酱3

通知只保留两部分：**各游戏完成情况** 与 **出错位置**，不再列出开始时间、用时与逐条问题流水。
完整细节在运行报告的 `report.html` / `report.json` 里。

成功：

```text
title=GardenPilot 运行完成：每日计划
desp=**各游戏完成情况**
- 鸣潮：已完成
- 异环：已完成
```

失败时标题带出错位置，`desp` 追加「出错位置」（优先列到失败子步骤，例如「白银之城每日 · 历练」；
没有子步骤时列出失败任务或问题摘要，最多 6 条）：

```text
title=GardenPilot 运行失败：异环每日
desp=**各游戏完成情况**
- 二重螺旋：已完成
- 异环：异环每日 失败

**出错位置**
- 异环每日：运通全城未完成
```

游戏完成情况按每日模块名给出：全部正常为「已完成」，有未完成项时写成
「<名称> 失败 / 待核验 / 已停止 / 未启动」，同游戏部分完成时加「部分完成 · 」前缀。
成功但存在问题（警告等）时标题显示「（N 个问题）」，正文仍需给出问题摘要。
每日任务成功结束后仍会在本机生成按游戏汇总的完成报告，其中包含每个游戏最后领取完成后的截图；
通知只发送上述精简摘要，不附带本机报告路径。

### 企业微信群机器人（本轮不实现）

```json
{
  "msgtype": "markdown",
  "markdown": {
    "content": "## GardenPilot 运行完成\n> 状态：<font color=\"info\">成功</font>\n> 用时：12 分 30 秒\n> 任务：鸣潮每日 → 异环每日\n> 问题：0"
  }
}
```

企业微信 Markdown 支持有限，颜色用 `info`、`comment`、`warning` 即可；
内容控制在几 KB 以内，详细内容放在报告里。

### 自定义 Webhook（本轮不实现）

默认发送 JSON：

```json
{
  "title": "GardenPilot 运行完成：鸣潮每日",
  "outcome": "success",
  "duration_seconds": 750,
  "tasks": ["鸣潮每日", "异环每日"],
  "issues": 0,
  "failed_task": "",
  "error": "",
  "report_path": "logs/reports/..."
}
```

如果接收端是 ntfy、Gotify、Discord、Slack，可以各写一个小适配器，
或者用自定义模板把 JSON 映射成对应格式。

## 发送策略

- 一个计划跑完发一条汇总，不要每个任务发一条；
- 手动运行默认不发，或者只在设置里勾选后发；
- 计划失败必须发，成功可选；
- 包含失败任务、失败流程和错误摘要；报告路径保留在本机运行报告和日志里；
- 同一渠道短时间内重复失败时，记录一次错误并暂停一段时间，避免刷屏；
- Server酱免费额度有限，建议一天 1 到 2 条汇总；
- 企业微信群机器人约 20 条/分钟，正常使用不会触发，但不要按任务逐条发；
- 邮件和 Discord 可以附带 HTML 运行报告，其他渠道发摘要。

Server酱消息在微信的服务号/服务通知里。消息收到但没有横幅提示时，先检查
微信「服务通知」、Server酱服务号免打扰和手机专注模式，不要先怀疑发送代码。

## 安全

- API URL、Webhook key、SMTP 密码都只保存在本地 `config/notifications.json`；
- UI 默认隐藏完整 URL，提供“显示/隐藏”；
- 日志和异常信息里脱敏，不打印完整 URL 和 token；
- 新版配置备份只导出通知偏好。恢复时保留本机 API URL，没有地址时自动关闭推送。旧版备份可能包含通知密钥，请勿公开分享。
- 不要把 `config/notifications.json` 提交到公开仓库；
- 如果系统代理导致发送失败，提供“绕过系统代理”选项，Python `requests` 可用 `Session.trust_env = False`。

## 落地顺序

### 第一步：通知核心 + Server酱

- [x] 运行摘要字段（任务、结果、耗时、问题、失败流程；报告路径仅留在本机报告）；
- [x] `ServerChanSettings` 和 `send_serverchan`，支持 API URL、绕过代理、测试消息；
- [x] 计划结束调用通知，自动计划合并成一条汇总；
- [x] 设置页增加“Server酱通知”分组、保存按钮和测试按钮。

已用模拟请求验证表单字段和响应解析；真实 API URL 需要填入设置页后点“发送测试”确认。

### 暂不排期

企业微信、自定义 Webhook、Bark、SMTP 邮件、ntfy 等渠道本轮不实现。
如果以后需要，按同样的 `NotificationChannel` 接口增加即可。

## 结论

OCNFarmer 的方案证明“配置 URL + 表单 POST + 测试按钮 + 异步发送”这条链路是可行的。
GardenPilot 本轮只实现 Server酱，并把发送逻辑独立到 `garden_pilot/notifications.py`；
以后要加其他渠道，再加适配器即可，不需要改队列和报告代码。

## Windows 系统通知的身份与图标

桌面程序通过 `QSystemTrayIcon.showMessage` 弹 Windows 通知，各引擎通过 `gpcore` 的
`WindowsSystemNotifier` 弹通知。不设置 AppUserModelID 时，`pythonw.exe` 会被 Windows 归到
自动生成的 `NotifyIconGeneratedAumid_*`（显示名 "Python"）条目下，Shell 会把当时的托盘图标
缓存成 `%TEMP%` 里的 PNG；之后即使替换 `assets/icon.png` / `icon.ico`，通知栏里仍显示旧图标。

因此：

- `garden_app.py` 启动时（创建 `QApplication` 之前）调用
  `SetCurrentProcessExplicitAppUserModelID("GardenPilot.GardenPilot")`，并把
  `HKCU\Software\Classes\AppUserModelId\GardenPilot.GardenPilot` 的 `DisplayName` 写成
  `GardenPilot`、`IconUri` 指向当前 `assets/icon.ico`；
- 引擎侧 `WindowsSystemNotifier` 启动时也把同样的 `DisplayName` / `IconUri` 写入对应
  AppUserModelId，`IconUri` 优先用 `gui_icon` 同目录下的 `.ico`，否则用原图。
- 图标文件更新后重新启动 GardenPilot 即可生效；通知中心里此前已经留下的旧通知不会追溯更新。

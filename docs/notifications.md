# GardenPilot 通知方案

## 结论

`OCNFarmer` 里的通知方案可以走通，但它走的是 **Server酱3**，不是企业微信。
它的做法是：用户在插件里填入 Server酱的 API URL，插件用表单 POST 发送 `title` 和 `desp`，
并在问题、寻宝完成、塔到达、天气等事件触发。这个模式适合作为 GardenPilot 的其中一种渠道，
但不应该把 GardenPilot 的通知层写成只支持 Server酱。

当前实现按 **Server酱 Max** 官方文档接入（<https://doc.max.ft07.com/api/send.md>）：
Server酱³ 已公告 2027 年 Q1 停运并迁移到 Server酱 Max，Max 专注 App 推送。
除了 `title` / `desp`，还发送 `short`（通知栏预览摘要，不点进 App 就能看到结果）
和 `tags`（App 内按标签分组）；`desp` 的 Markdown 只在 App 详情页显示。
旧的 Server酱³（`*.push.ft07.com`）与 Server酱 Turbo（`sctapi.ftqq.com`）仍兼容。
其他渠道暂不排期，代码仍把“消息内容”和“发送渠道”分开，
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
| Server酱 Max | SCMax App 通知栏与消息列表 | 低 | 个人、国内网络 | 官方推荐；免费版可用，单 Key 防火墙 1000 次/24h、账号 50 条/分钟；通知栏直接显示 `short` 摘要 |
| Server酱³ | Server酱³ App（2027 年 Q1 停运） | 低 | 老用户 | 已公告停运，可迁移到 Server酱 Max；原有 Key 和推送地址可继续使用 |
| Server酱 Turbo | 微信服务号等服务通知 | 低 | 个人、国内网络 | 微信里只显示标题，正文要点进网页；免费额度有限，SendKey 与 Server酱 Max / Server酱³ 不通用 |
| 企业微信群机器人 | 企业微信 App | 低 | 个人或团队群 | 需要群；约 20 条/分钟限制 |
| Bark | iPhone 通知中心 | 低 | iOS 用户 | 需要 Bark App 和密钥 |
| SMTP 邮件 | 邮箱 App | 中 | 需要报告附件、长期留存 | QQ/163 需要授权码 |
| ntfy | ntfy App / 网页 | 低 | 自建、跨平台 | 公共服务器或自建 |
| Telegram Bot | Telegram | 中 | 能稳定访问 Telegram | 国内网络可能需要代理 |
| 自定义 Webhook | 由接收端决定 | 中 | Home Assistant、n8n、自建服务 | 最灵活，能覆盖很多渠道 |
| PushPlus / WxPusher | 微信 | 低 | 国内个人推送 | 需要注册和 token |
| Discord / Slack | 对应 App | 低 | 团队或海外 | Webhook 简单，国内访问看网络 |

如果你只是想在手机上看 GardenPilot 的结果，Server酱 Max App 推送是最省事的一条路：

- 想在 **SCMax App** 通知栏直接看到结果摘要：注册登录 <https://max.ft07.com>，安装 SCMax App，在「Key 管理」复制 `scx-` 开头的 SendKey 填进设置；
- 旧 **Server酱³** 用户：按 <https://max.ft07.com/mo3> 迁移（原有推送地址与 SendKey 无需修改）；
- 想在 **微信** 等服务通知里看：Server酱 Turbo（`sctapi.ftqq.com`），与 Server酱 Max / Server酱³ 的账号和 SendKey 不通用；
- 想在 **企业微信** 里看：企业微信群机器人；
- 想不依赖第三方账号：Bark 或自建 ntfy；
- 想要报告附件：SMTP 邮件。

以上企业微信、Bark、邮件、ntfy 仅作为以后可选的资料，暂不实现。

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

- 本轮只有 Server酱 渠道：向 Server酱 Max `/v1/send` 或旧版兼容地址 JSON POST `title`、`desp`、`short`、`tags`；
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
  "api_url": "scx-<uid>-<24位字符>",
  "bypass_proxy": true,
  "notify_on": "auto",
  "timeout_seconds": 10
}
```

`api_url` 字段沿用旧名，但推荐直接填 Server酱 Max 的 SendKey（`scx-<uid>-<24位字符>`，区分大小写）。
保存时原样保留，发送时从 `scx-<uid>-…` 提取 `<uid>`，自动请求
`https://<uid>.max.ft07.com/v1/send`（`Authorization: Bearer <SendKey>`）。

也兼容三种旧值：

- `sctp…` 开头的 Server酱³ SendKey：转成 `https://<uid>.push.ft07.com/send/<sendkey>.send`；
- `SCT…` 开头的 Server酱 Turbo SendKey：转成 `https://sctapi.ftqq.com/<sendkey>.send`；
- 完整的旧版 API URL（如 `https://<uid>.push.ft07.com/send/<sendkey>.send`）：按兼容接口发送。

Server酱 Max、Server酱³、Server酱 Turbo 的账号和 SendKey 不通用（SC3 迁移到 Max 后旧 Key 可继续用）。
只填 `https://<uid>.max.ft07.com` 域名无法发送（Max 还需要 SendKey 鉴权），设置页会提示改填 SendKey。

`notify_on` 取值：`always`、`failure`、`auto`。
`auto` 只通知计划任务，不通知手动运行，适合不想被手动测试打扰的场景。

## API 请求（Server酱 Max）

按官方文档 <https://doc.max.ft07.com/api/send.md>，向专属域名发送 JSON：

```http
POST https://<uid>.max.ft07.com/v1/send
Authorization: Bearer scx-<uid>-<24位字符>
Content-Type: application/json;charset=utf-8
```

| 参数 | 说明 |
| --- | --- |
| `title` | 推送标题（必填，超 100 字截断） |
| `desp` | Markdown 正文，在 App 详情页显示（最大 32 KB） |
| `short` | 通知栏预览摘要，纯文本（超 200 字截断），不点进 App 就能看到完成情况和出错位置 |
| `tags` | 固定 `["GardenPilot"]`，用于 App 内按标签筛选 |

成功返回 HTTP 200 与 `{"pushid","message_id"}`；错误返回 HTTP 400/401/403/429 及
`code` / `message`，429 带 `Retry-After`（账号限流 50 条/分钟，防火墙单 Key 1000 次/24h）。
失败信息只把 `message` / `code` 显示到界面和日志，不输出完整 SendKey 或 Authorization 头。

旧版 Server酱³ / Turbo 兼容地址继续发送 JSON（不含 `max` 专属鉴权）：
`title` / `desp` / `short`，Server酱³ 额外带 `tags: "GardenPilot"`；
响应按 `{code, message, data?}` 解析，`code` 为 `0` 表示成功。

## 消息格式

### Server酱 Max / Server酱³

通知只保留两部分：**各游戏完成情况** 与 **出错位置**，不再列出开始时间、用时与逐条问题流水。
完整细节在运行报告的 `report.html` / `report.json` 里。
`short` 用同样的内容生成纯文本：首行是各游戏完成情况（用「；」分隔），
有出错位置或退出未确认时逐行追加，长度上限 200 字。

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

对应的 `short`（通知卡片直接显示）：

```text
二重螺旋：已完成；异环：异环每日 失败
异环每日：运通全城未完成
```

全部成功时 `short` 就是一行，例如 `鸣潮：已完成；异环：已完成`。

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
- Server酱 Max 免费版可用：单 Key 防火墙 1000 次/24h、账号 50 条/分钟，正常一天 1～2 条汇总远低于上限；
  Server酱 Turbo 免费额度有限；建议一天 1 到 2 条汇总；
- 企业微信群机器人约 20 条/分钟，正常使用不会触发，但不要按任务逐条发；
- 邮件和 Discord 可以附带 HTML 运行报告，其他渠道发摘要。

Server酱 Max 消息由 App 通过厂商系统通道推送（iOS APNs、小米、华为、荣耀、OPPO、vivo 等），
通知栏预览就是 `short`，不点进去也能看到完成情况和出错位置；完整 Markdown 在 App 消息详情里。
收不到或没有横幅时，先看 App「我的 › 本机诊断」，再检查通知权限、后台/省电设置和系统专注模式，
不要先怀疑发送代码。

Server酱 Turbo 才是微信服务号通道，通知栏只显示标题，正文要点进网页；
消息收到但没有横幅提示时，先检查微信「服务通知」、Server酱服务号免打扰和手机专注模式。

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
- [x] `ServerChanSettings` 和 `send_serverchan`，支持 SendKey / API URL、绕过代理、测试消息；
- [x] 按 Server酱 Max 官方 API 接入 `POST https://<uid>.max.ft07.com/v1/send`（Bearer 鉴权、JSON），
      补 `short` 通知栏摘要和 `tags`；兼容 Server酱³（`sctp…`）与 Turbo（`SCT…`）SendKey；
- [x] 计划结束调用通知，自动计划合并成一条汇总；
- [x] 设置页增加“Server酱 Max 通知”分组、保存按钮和测试按钮。

已用模拟请求验证请求字段和响应解析；真实 SendKey 需要填入设置页后点“发送测试”确认。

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

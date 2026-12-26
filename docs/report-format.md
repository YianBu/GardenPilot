# 运行报告格式（report.json / history.json）

每次运行（手动、计划、测试页）都会在报告目录写出三份机器可读产物，供 GPT / 修复 agent /
离线回放对接：

- `logs/reports/<report_id>-<label>/report.json`：完整结构化报告（schema 2）。
- `logs/reports/history.json`：`{"reports": [...]}` 摘要索引（每次运行追加一条）。
- `logs/reports/<...>/evidence/evidence.json`：事件短片索引（有取证事件时存在）。

## report.json

| 字段 | 说明 |
| --- | --- |
| `schema` | 固定 `2` |
| `id` | 报告 ID（与目录前缀、history `id` 一致） |
| `kind` | `run`（常规运行）或 `test`（测试页单项测试） |
| `label` | 运行名称，如「06:00 计划」「测试：历练 · 入场核对」 |
| `outcome` / `outcome_label` | `success` / `failed` / `stopped`；标签可能是「部分完成」 |
| `error` | 顶层失败原因（字符串，可为空） |
| `cleanup_error` | 游戏退出未确认时的警告，独立于任务结果，旧版可缺省 |
| `run_location` | 记录执行位置、子会话进程标识和缺帧说明，旧版可缺省 |
| `started_at` / `ended_at` / `duration_seconds` | 开始、结束、总用时 |
| `task_keys` / `game_keys` | 参与的任务与游戏 key |
| `failure` | 首选失败项的结论：`category`（失败分类）、`recovery`/`next_step`（下一步建议）、`needs_agent`、`retryable`、`source`、`message`；无失败时为 `null` |
| `results` | 逐项结果行（见下表） |
| `issues` | 运行中捕获的问题：`{at, kind, message}` |
| `timeline` | 按相对秒数排序的时间线：任务起止、阶段状态、问题、逐项结果、子步骤、取证事件 |
| `evidence.index` / `evidence.events` | 取证索引路径与事件列表（每个事件含 `clip`、三帧 `frames`、`offset_seconds`、`context`） |
| `artifacts` | 报告目录内相对路径：`report_html`、`report_json`、`run_log`、`frames`、`final_frame` |
| `metrics` | `frames`、`issues`、`log_lines`、`evidence_events`、`clips`、`result_rows`、`step_rows` |
| `log_tail` | 日志末尾（最多 120 行） |

### results 行

| 字段 | 说明 |
| --- | --- |
| `key` / `game` / `name` | 任务 key、游戏 key、显示名（引擎子步骤 key 形如 `sp_daily:step:0`） |
| `outcome` | `success` / `already` / `empty` / `failed` / `uncertain` / `blocked` / `stopped` / `unstarted` |
| `evidence` / `error` | 完成依据或错误信息 |
| `safe` | 失败后是否已确认安全返回（`true`/`false`/`null`） |
| `action` | 给用户/agent 的下一步文案 |
| `failure_class` / `recovery` / `needs_agent` / `retryable` | 失败分类、恢复建议、是否适合交给修复 agent、是否可重试 |
| `steps` | 引擎返回的子步骤结果（同结构，`key` 带 `:step:`） |
| `seconds` | 该任务/测试从开始到结束的秒数 |
| `period` / `started_at` / `attempts` | 逻辑日或周标识、开始时间、尝试次数 |

### timeline 条目

```json
{"offset_seconds": 12.34, "at": "06:00:12", "kind": "task_start|task_end|stage|issue|result|step|evidence",
 "text": "...", "name": "...", "key": "...", "outcome": "...", "level": "...", "clip": "..."}
```

- `task_start` / `task_end`：Worker 日志中的「开始任务：/任务结束：」与测试日志；
- `stage`：Worker/测试状态信号（连续重复合并）；
- `issue`：错误/警告/卡住等（`level` 为问题类型）；
- `result` / `step`：逐项结果与引擎子步骤（来自 `results`，带 `outcome`）；
- `evidence`：取证事件（带 `clip` 与 `offset_seconds`）。

## 事件取证（常规运行与测试页相同）

常规运行与测试页都会挂接 `EvidenceRecorder`：后台约 4 fps、640×360 在内存保留最近 8 秒画面，
只在出现错误、警告、待核验、失败或用户停止时落盘 `evidence/eNN/clip.mp4`（事件前 8 秒 +
之后 3 秒）与 `frame_before.jpg` / `frame_event.jpg` / `frame_after.jpg`。无事件时只写空
`evidence.json`，不产生视频文件。报告页内嵌短片与三帧对比。

## history.json 新增字段

每条记录保留原有字段，并新增：

- `report_json`：`report.json` 的绝对路径；
- `kind`：`run` / `test`；
- `duration_seconds`、`timeline_count`；
- `failure`：与 `report.json` 的 `failure` 相同（无则为 `null`）；
- `task_results` 行带上述 `failure_class` / `recovery` / `steps` / `seconds` 等字段；
- `evidence`：事件摘要列表（`id` / `kind` / `message` / `at` / `clip` / `frames`）。

## 与修复 agent / 离线回放的对接

```powershell
# 证据包（优先读取 report.json，兼容旧报告）
.\.venv\Scripts\python.exe -m garden_pilot.repair_agent bundle <报告目录>
# 离线回放（只读 frames/ 与 evidence/）
.\.venv\Scripts\python.exe -m garden_pilot.replay <报告目录> --game sp
```

修复 agent 的证据包包含 `failure`、逐项结果、阶段时间线节选、问题/取证事件、关键帧图片与
日志末尾（已脱敏），见 `docs/repair-agent.md`。

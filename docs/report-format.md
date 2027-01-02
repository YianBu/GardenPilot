# 运行报告格式（report.json / history.json）

新报告及索引行使用 `task_key_schema: 2` 标识任务键。较早的报告在读取时转换，其中 `daily` 对应 `ww_daily`，`nte_routine` 对应 `nte_daily`，旧的 `nte_daily` 对应 `nte_claim_daily`。

手动运行、计划与测试页的报告目录包含以下机器可读文件，供离线诊断和回放使用。

- `logs/reports/<report_id>-<label>/report.json`：完整结构化报告（schema 2）。
- `logs/reports/history.json`：`{"reports": [...]}` 摘要索引（每次运行追加一条）。
- `logs/reports/<...>/evidence/evidence.json`：事件短片索引（有取证事件时存在）。
- `logs/reports/<...>/timings.json` 保存已测得的阶段耗时，旧版可缺省。

## timings.json

使用单调时钟记录经过时间。同一步骤内的重复阶段会累加，未发生的阶段省略。该文件独立写入，保存失败不改变任务结果，主报告仍使用 schema 2。

```json
{"schema": 1, "phases_ms": {"resource_wait": 1250, "execution": 6523.4, "report_write": 37}}
```

| 阶段 | 计时范围 |
| --- | --- |
| `resource_wait` | 首步等待计划队列或运行锁，以及后续步骤等待上一执行器释放、重试和调度间隔 |
| `launch` | 独立启动器执行到退出交接，含该启动器内的跨会话预处理 |
| `execution` | 启动任务或引擎执行器至收到首次有效结果，包含执行器内部启动、通信和清理 |
| `close` | 单独发起的上款游戏释放或本步结束后退出确认，含退出前取证 |
| `report_write` | 写入报告并更新历史索引，不含取证停止、耗时文件自身写入和过期清理 |

`python -m garden_pilot.run_timing [报告根目录]` 读取每个子目录的主报告和阶段文件。分组键为 `kind`、有序 `task_keys`、`run_location.desktop`、`outcome`、`run_location.host_build` 和执行步骤列表。步骤列表按回执中的顺序汇总，排除此前完成、延后和未启动的项。各阶段独立统计有效样本数、中位数和最近秩 P95（升序第 ⌈0.95 × 样本数⌉ 项）。缺失或无效值不计入样本。旧报告、尚未写完的文件和没有生成报告的取消操作不会产生零耗时样本。

上述阶段覆盖的时间区间与主报告的起止时间不同，不能将各项相加替代 `duration_seconds`。对比两批结果时，应另行确认机器、任务设置、游戏版本与网络条件相同。

### 任务内阶段与历史记录

分析工具也会读取 `results[].seconds` 和子步骤，阶段名称为 `task:<任务键>`。旧报告只要有完整的分组字段和任务秒数，即使没有 `timings.json` 也能统计。任务内阶段保存在 `results[].timings`，每条记录含 `phase` 和毫秒数 `ms`。同一任务多次战斗、扣费核验或返回会分别计入样本。样本数可以多于运行次数。

结束画面的来源和采样时刻同时写入 `artifacts` 和历史索引。字段 `final_source` 取 `capture`、`child_preview`、`preview` 或 `saved_frame`，`final_at` 是实际采样时间，`final_fresh` 只表示结束时重新采集。旧帧、来源不明或另选的备用图均显示为“最后可用画面”。判断领取结果请看任务回执。

`check_history(details=True)` 会列出无法重建索引的目录及原因。默认只读，界面修复只补全有完整文件的记录。

如果索引内容损坏，追加报告或手动修复时会先在同目录保存原件 `history-damaged-*.bak`，再从完整报告重建索引。文件暂时无法读取时，程序暂停更新和清理。恢复访问后，可在运行报告页选择「检查并补全报告索引」找回这段时间的记录。

多项失败时，摘要优先显示待核验的操作，包括子步骤。其余错误仍按执行顺序保存在报告中。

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
| `run_location` | 记录执行位置、子会话进程标识、缺帧说明及双方版本和构建标识（`host_version`、`runner_version`、`host_build`、`runner_build`），旧版可缺省 |
| `started_at` / `ended_at` / `duration_seconds` | 派发或报告开始时间、结束时间、总用时。启动失败也包含派发后的等待 |
| `launch_started_at` / `execution_started_at` | 首次启动、执行的本地时间，未进入该阶段时为 null |
| `launch_seconds` / `execution_seconds` | 启动器和执行器的累计秒数，未进入时为 0。引擎内部启动游戏的时间计入执行阶段 |
| `task_keys` / `game_keys` | 参与的任务与游戏 key |
| `failure` | 首选失败项的结论：`category`（失败分类）、`recovery`/`next_step`（下一步建议）、`needs_agent`、`retryable`、`source`、`message`；无失败时为 `null` |
| `results` | 逐项结果行（见下表） |
| `issues` | 运行中捕获的问题：`{at, kind, message}` |
| `timeline` | 按相对秒数排序的时间线：任务起止、阶段状态、问题、逐项结果、子步骤、取证事件 |
| `evidence.index` / `evidence.events` | 取证索引路径与事件列表（每个事件含 `clip`、三帧 `frames`、`offset_seconds`、`context`） |
| `artifacts` | 报告目录内相对路径：`report_html`、`report_json`、`run_log`、`frames`、`final_frame` |
| `metrics` | `preview_frames_received`（报告收到的预览帧）、`frames`（保存的时间线帧）、`issues`、`log_lines`、`evidence_events`、`clips`、`result_rows`、`step_rows` |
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
| `period` / `started_at` / `attempts` | 开始时的逻辑日或周标识、开始时间、尝试次数 |
| `finished_at` | 逐项回执生成时间。每日进度优先按该时间归属，旧数据回退到开始时间。周常仍按开始时间归属 |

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

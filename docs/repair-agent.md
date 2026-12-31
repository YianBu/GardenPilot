# 修复 agent 接口（证据包 → 外部编码 agent → 自检）

主流程仍由 GardenPilot 执行；失败后的「运行后修复」交给具备仓库读写与终端能力的编码
agent（Codex / Claude Code / 自建 agent 均可）。本工具只负责整理证据包与守门，不提交、
不推送、不改用户配置。

## 用法

```powershell
# 1) 只生成证据包（不调用外部模型）
.\.venv\Scripts\python.exe -m garden_pilot.repair_agent bundle <报告目录或报告ID>

# 2) 生成证据包，并把 prompt.md 经标准输入交给外部 agent 命令
.\.venv\Scripts\python.exe -m garden_pilot.repair_agent run <报告目录> --command "codex exec -" --selftest
```

证据包默认写到 `<报告目录>/repair_bundle/`：

- `bundle.json`：报告摘要、逐项结果（含 `failure_class / recovery / needs_agent`）、问题、
  阶段时间线节选（`timeline`）、指标、事件短片与关键帧清单、日志末尾（已脱敏）。
  优先读取报告目录的 `report.json`（schema 2，见 `docs/report-format.md`），旧报告回退到
  `history.json` 记录。
- `prompt.md`：给修复 agent 的任务说明与约束（含分类结论、下一步建议与阶段时间线节选）。
- `images/`：最多复制 6 张关键帧（优先事件三帧，其次时间线截图）。

## 脱敏

证据包和只读 MCP 共用文本脱敏规则，覆盖 Server酱 Max、SC3 和 Turbo 密钥、常见令牌、网址、
邮箱及 9～12 位连续数字。证据包会检查嵌套步骤、建议和任务名，只读取本次报告目录中
`run.log` 末尾 256 KiB 内的完整行。截图不会自动打码，分享前请检查画面和本机路径。

## 约束与人工审核

- 分类为 `code` / `recognition` / `unknown` 时才建议交给 agent（`needs_agent`）。
- `resource`（体力/精力/行程/活力不足）、`config`、`environment`、`launch`、`network`、
  `timeout` 属于环境或配置问题，不需要改代码，按 `next_step` 处理即可。
- `uncertain`（待核验）先查账，不交给 agent 也不重放。
- 涉及资源消耗流程的改动必须在人工审核后再合入；`run` 之后默认运行
  `python -m compileall -q garden_pilot garden_app.py`，加 `--selftest` 再跑完整 `selftest.py`。

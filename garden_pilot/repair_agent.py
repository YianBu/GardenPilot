"""修复 agent 接口：把失败报告整理成可交给外部编码 agent 的证据包。

流程（人工审核在环）::

    python -m garden_pilot.repair_agent bundle <报告目录> [--out DIR]
    python -m garden_pilot.repair_agent run <报告目录> --command "codex exec -" [--selftest]

``bundle`` 只读报告目录与历史记录，生成 ``bundle.json``、``prompt.md``、``images/``；
不会修改工程文件。``run`` 先打包，再把 ``prompt.md`` 从标准输入交给用户提供的命令
（通常是一个具备仓库读写与终端能力的编码 agent），随后可运行 ``compileall``/自检。
涉及资源消耗流程的改动必须在人工审核后再合入，本工具不提交、不推送、不改配置。
"""

from __future__ import annotations

import argparse
import json
import re
import shutil
import subprocess
import sys
from datetime import datetime
from pathlib import Path

from .failure_policy import classify_failure

GARDEN_DIR = Path(__file__).resolve().parents[1]
REPORT_ROOT = GARDEN_DIR / "logs" / "reports"

_MASK_PATTERNS = (
    re.compile(r"SCT[A-Za-z0-9]{8,}"),
    re.compile(r"sk-[A-Za-z0-9_\-]{12,}"),
    re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}"),
    re.compile(r"(?<!\d)\d{9,12}(?!\d)"),
)


def redact(text: str) -> str:
    """把密钥、邮箱、长数字（账号/UID 类）替换为占位符，再交给外部模型。"""
    value = str(text or "")
    for pattern in _MASK_PATTERNS:
        value = pattern.sub("[已脱敏]", value)
    return value


def _resolve_report(report: str | Path) -> Path:
    path = Path(report)
    if path.is_dir():
        return path.resolve()
    candidate = REPORT_ROOT / str(report)
    if candidate.is_dir():
        return candidate.resolve()
    matches = sorted(REPORT_ROOT.glob(f"*{report}*")) if report else []
    dirs = [item for item in matches if item.is_dir()]
    if len(dirs) == 1:
        return dirs[0].resolve()
    raise FileNotFoundError(f"找不到报告目录：{report}")


def _same_path(left, right: Path) -> bool:
    try:
        if Path(left).resolve() == Path(right).resolve():
            return True
    except OSError:
        pass
    try:
        return str(left).replace("\\", "/").lower() == str(right).replace("\\", "/").lower()
    except Exception:  # noqa: BLE001
        return False


def _history_entry(report_dir: Path) -> dict:
    history_path = REPORT_ROOT / "history.json"
    if not history_path.is_file():
        return {}
    try:
        data = json.loads(history_path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    entries = data.get("reports") if isinstance(data, dict) else data
    for entry in entries if isinstance(entries, list) else []:
        raw = str(entry.get("report_path") or "")
        if not raw:
            continue
        path = Path(raw)
        if _same_path(path, report_dir) or _same_path(path.parent, report_dir):
            return entry
    return {}


def _read_evidence(report_dir: Path) -> dict:
    path = report_dir / "evidence" / "evidence.json"
    if not path.is_file():
        return {}
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def _read_report_json(report_dir: Path) -> dict:
    """读取新报告目录里的 report.json（没有时返回空字典，兼容旧报告）。"""
    path = report_dir / "report.json"
    if not path.is_file():
        return {}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def _log_tail(path: Path, limit: int = 160) -> list[str]:
    if not path.is_file():
        return []
    try:
        lines = path.read_text(encoding="utf-8", errors="replace").splitlines()
    except OSError:
        return []
    return [redact(line) for line in lines[-limit:]]


def collect_bundle(
    report: str | Path,
    *,
    out: str | Path | None = None,
    max_images: int = 6,
    max_log_lines: int = 160,
) -> Path:
    report_dir = _resolve_report(report)
    target = Path(out).resolve() if out else report_dir / "repair_bundle"
    target.mkdir(parents=True, exist_ok=True)
    images_dir = target / "images"
    images_dir.mkdir(parents=True, exist_ok=True)

    entry = _history_entry(report_dir)
    report_doc = _read_report_json(report_dir)
    evidence = _read_evidence(report_dir)
    results = list(
        (report_doc.get("results") if report_doc else None)
        or entry.get("task_results")
        or []
    )
    issues = list(
        (report_doc.get("issues") if report_doc else None) or entry.get("issues") or []
    )
    error = str(
        (report_doc.get("error") if report_doc else "") or entry.get("error") or ""
    )
    outcome = str(
        (report_doc.get("outcome") if report_doc else "") or entry.get("outcome") or ""
    )
    label = str(
        (report_doc.get("label") if report_doc else "") or entry.get("label") or report_dir.name
    )

    # 分类：优先用 report.json 里已经算好的结论，其次结果行的失败分类，最后按文本现场分类。
    failure = None
    doc_failure = report_doc.get("failure") if report_doc else None
    if isinstance(doc_failure, dict) and doc_failure.get("category"):
        failure = {
            "category": doc_failure.get("category"),
            "recovery": doc_failure.get("next_step") or doc_failure.get("recovery") or "",
            "needs_agent": bool(doc_failure.get("needs_agent")),
            "retryable": doc_failure.get("retryable"),
            "source": doc_failure.get("source", ""),
        }
    for row in results if failure is None else []:
        if row.get("outcome") in ("failed", "uncertain", "blocked", "unstarted"):
            if row.get("failure_class"):
                failure = {
                    "category": row.get("failure_class"),
                    "recovery": row.get("recovery", ""),
                    "needs_agent": bool(row.get("needs_agent")),
                    "retryable": row.get("retryable"),
                    "source": row.get("name", ""),
                }
                break
            decision = classify_failure(
                str(row.get("error") or row.get("evidence") or ""),
                safe=row.get("safe"),
                task_key=str(row.get("key") or ""),
                outcome=str(row.get("outcome") or "failed"),
            )
            failure = {**decision.as_dict(), "source": row.get("name", "")}
            break
    if failure is None:
        decision = classify_failure(
            error or (issues[-1]["message"] if issues else ""),
            outcome=outcome or "failed",
        )
        failure = {**decision.as_dict(), "source": "报告"}

    frames: list[str] = []
    clips: list[str] = []
    copied: list[str] = []
    candidates: list[tuple[Path, str]] = []
    for event in evidence.get("events") or []:
        for role in ("before", "event", "after"):
            rel = str((event.get("frames") or {}).get(role) or "")
            if rel:
                candidates.append((report_dir / "evidence" / rel, f"{event.get('id', 'e')}_{role}.jpg"))
        if event.get("clip"):
            clips.append(f"evidence/{event['clip']}")
    frames_dir = report_dir / "frames"
    if frames_dir.is_dir():
        for path in sorted(frames_dir.iterdir()):
            if path.is_file() and path.suffix.lower() in (".jpg", ".jpeg", ".png"):
                candidates.append((path, path.name))
    for index, (source, name) in enumerate(candidates):
        rel = str(source.relative_to(report_dir)).replace("\\", "/")
        if rel not in frames:
            frames.append(rel)
        if index < max_images and source.is_file():
            destination = images_dir / name
            try:
                shutil.copyfile(source, destination)
                copied.append(f"images/{name}")
            except OSError:
                pass

    bundle = {
        "schema": 1,
        "generated_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "report_dir": str(report_dir),
        "report_json": str(report_dir / "report.json")
        if (report_dir / "report.json").is_file()
        else "",
        "kind": str((report_doc or {}).get("kind") or entry.get("kind") or "run"),
        "label": label,
        "outcome": outcome,
        "error": redact(error),
        "failure": failure,
        "metrics": dict((report_doc or {}).get("metrics") or {}),
        "timeline": [
            {
                "offset_seconds": item.get("offset_seconds", 0),
                "kind": item.get("kind", ""),
                "name": item.get("name", ""),
                "outcome": item.get("outcome", ""),
                "text": redact(item.get("text", "")),
            }
            for item in ((report_doc or {}).get("timeline") or [])[-80:]
            if isinstance(item, dict)
        ],
        "results": [
            {
                "key": row.get("key", ""),
                "name": row.get("name", ""),
                "outcome": row.get("outcome", ""),
                "evidence": redact(row.get("evidence", "")),
                "safe": row.get("safe"),
                "action": row.get("action", ""),
                "failure_class": row.get("failure_class", ""),
                "recovery": row.get("recovery", ""),
                "needs_agent": row.get("needs_agent", False),
                "steps": row.get("steps", []),
            }
            for row in results
        ],
        "issues": [
            {"at": item.get("at", ""), "kind": item.get("kind", ""), "message": redact(item.get("message", ""))}
            for item in issues
        ],
        "evidence_events": [
            {
                "id": event.get("id", ""),
                "kind": event.get("kind", ""),
                "message": redact(event.get("message", "")),
                "at": event.get("at", ""),
                "clip": f"evidence/{event['clip']}" if event.get("clip") else "",
                "frames": {
                    role: f"evidence/{rel}" for role, rel in (event.get("frames") or {}).items()
                },
            }
            for event in evidence.get("events") or []
        ],
        "frames": frames,
        "clips": clips,
        "images": copied,
        "log_tail": _log_tail(Path(str(entry.get("log_path") or report_dir / "run.log")), max_log_lines),
    }
    (target / "bundle.json").write_text(
        json.dumps(bundle, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    (target / "prompt.md").write_text(build_prompt(bundle, target), encoding="utf-8")
    return target


def build_prompt(bundle: dict, bundle_dir: Path) -> str:
    failure = bundle.get("failure") or {}
    lines = [
        "# GardenPilot 失败修复任务",
        "",
        "你是 GardenPilot 项目的修复 agent。下面是最近一次运行/测试失败的证据包。",
        "请先阅读仓库根目录的 CLAUDE.md、AGENTS.md 及相关 docs，再按证据定位问题。",
        "",
        "## 约束",
        "- 只修改与本次失败相关的代码/模板/配置映射；不要改动 NTE 素材树、上游兼容区规则与品牌清洗约束。",
        "- 不要为了绕过测试而放宽识别阈值或删除断言；不要自动重放任何会消耗体力/精力/行程/活力或提交订单的动作。",
        "- 修改完成后运行 `python -m compileall -q garden_pilot garden_app.py` 与 `python selftest.py`（以及相关 tests/），并说明结果。",
        "- 不要提交、推送或修改用户配置；只给出改动摘要、涉及文件和仍需实机验证的步骤。",
        "",
        "## 失败摘要",
        f"- 报告：{bundle.get('label')}（{bundle.get('outcome') or '未知结果'}）",
        f"- 错误：{bundle.get('error') or '（无）'}",
        f"- 分类：{failure.get('category') or '未知'} · {failure.get('label') or ''}",
        f"- 建议下一步：{failure.get('next_step') or failure.get('recovery') or '（无）'}",
        "",
        "## 逐项结果",
    ]
    for row in bundle.get("results") or []:
        lines.append(
            f"- [{row.get('outcome')}] {row.get('name')}：{row.get('evidence')}"
            + (f"（下一步：{row.get('action')}）" if row.get("action") else "")
        )
    if not bundle.get("results"):
        lines.append("- （无逐项结果）")
    lines += ["", "## 问题与事件"]
    for item in bundle.get("issues") or []:
        lines.append(f"- {item.get('at')} [{item.get('kind')}] {item.get('message')}")
    for event in bundle.get("evidence_events") or []:
        lines.append(
            f"- 事件 {event.get('id')} [{event.get('kind')}] {event.get('at')}：{event.get('message')}"
            + (f" · 短片 {event.get('clip')}" if event.get("clip") else "")
        )
    if not bundle.get("issues") and not bundle.get("evidence_events"):
        lines.append("- （无）")
    timeline = bundle.get("timeline") or []
    if timeline:
        lines += ["", "## 阶段时间线（节选）"]
        for item in timeline[-30:]:
            offset = max(0, int(float(item.get("offset_seconds") or 0)))
            clock = f"{offset // 60:02d}:{offset % 60:02d}"
            detail = " ".join(
                part
                for part in (
                    str(item.get("kind") or ""),
                    str(item.get("name") or ""),
                    str(item.get("outcome") or ""),
                    str(item.get("text") or ""),
                )
                if part
            )
            lines.append(f"- +{clock} {detail[:220]}")
    lines += ["", "## 证据文件"]
    lines.append(f"- 证据包目录：{bundle_dir}")
    if bundle.get("images"):
        lines.append("- 关键帧图片：" + "、".join(bundle["images"]))
    if bundle.get("clips"):
        lines.append("- 事件短片（如需逐帧查看可离线抽帧）：" + "、".join(bundle["clips"]))
    if bundle.get("log_tail"):
        lines += ["", "## 日志末尾", "```", *bundle["log_tail"][-120:], "```"]
    return "\n".join(lines) + "\n"


def run_agent_command(command: str, prompt: str, *, cwd: str | Path = GARDEN_DIR, timeout: float = 3600.0) -> dict:
    """把 prompt 从标准输入交给外部命令（例如 ``codex exec -``），返回截断后的输出。"""
    completed = subprocess.run(
        command,
        input=prompt,
        text=True,
        encoding="utf-8",
        errors="replace",
        cwd=str(cwd),
        shell=True,
        capture_output=True,
        timeout=timeout,
    )
    return {
        "command": command,
        "returncode": int(completed.returncode),
        "stdout_tail": (completed.stdout or "")[-4000:],
        "stderr_tail": (completed.stderr or "")[-2000:],
    }


def verify_workspace(repo: str | Path = GARDEN_DIR, *, selftest: bool = False, timeout: float = 1800.0) -> dict:
    """修复后的离线守门：compileall 必然运行，selftest 按需运行。"""
    root = Path(repo)
    steps: list[dict] = []
    commands = [
        ("compileall", [sys.executable, "-m", "compileall", "-q", "garden_pilot", "garden_app.py"])
    ]
    if selftest:
        commands.append(("selftest", [sys.executable, "selftest.py"]))
    for name, argv in commands:
        try:
            completed = subprocess.run(
                argv, cwd=str(root), capture_output=True, text=True, encoding="utf-8",
                errors="replace", timeout=timeout,
            )
            steps.append(
                {
                    "name": name,
                    "returncode": int(completed.returncode),
                    "tail": ((completed.stdout or "") + (completed.stderr or ""))[-1500:],
                }
            )
        except Exception as exc:  # noqa: BLE001 - reported to the caller
            steps.append({"name": name, "returncode": -1, "tail": str(exc)})
    return {"ok": all(step["returncode"] == 0 for step in steps), "steps": steps}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="GardenPilot 修复 agent 证据包与调用入口")
    parser.add_argument("action", choices=("bundle", "run"), nargs="?", default="bundle")
    parser.add_argument("report", help="报告目录或报告 ID")
    parser.add_argument("--out", default="", help="证据包输出目录（默认 <报告>/repair_bundle）")
    parser.add_argument("--command", default="", help="run 时把 prompt 经标准输入交给该命令")
    parser.add_argument("--selftest", action="store_true", help="run 后执行完整 selftest.py")
    args = parser.parse_args(argv)
    bundle_dir = collect_bundle(args.report, out=args.out or None)
    print(f"证据包已生成：{bundle_dir}")
    if args.action == "bundle":
        return 0
    if not args.command:
        print("未提供 --command，仅生成证据包。", file=sys.stderr)
        return 2
    prompt = (bundle_dir / "prompt.md").read_text(encoding="utf-8")
    outcome = run_agent_command(args.command, prompt)
    print(f"修复命令退出码：{outcome['returncode']}")
    if outcome["stdout_tail"]:
        print(outcome["stdout_tail"])
    if outcome["stderr_tail"]:
        print(outcome["stderr_tail"], file=sys.stderr)
    verify = verify_workspace(selftest=args.selftest)
    for step in verify["steps"]:
        print(f"{step['name']}：{'通过' if step['returncode'] == 0 else '失败'}")
        if step["returncode"] != 0 and step["tail"]:
            print(step["tail"])
    return 0 if outcome["returncode"] == 0 and verify["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())

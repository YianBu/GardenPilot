"""运行编排 · 运行汇总与失败原因提取（纯函数）。"""

from __future__ import annotations

from datetime import datetime

from ..games import get_game
from ..results import UNRESOLVED, resolve_completion
from ..tasks import get_spec, notification_task_label, schedule_plan_name


def notification_failure_flow(error: str, fallback: str = "") -> str:
    """Extract the failed flow from a worker error message."""
    text = str(error or "").strip()
    if not text:
        return fallback
    for marker in ("失败：", "未完成："):
        if marker in text:
            text = text.rsplit(marker, 1)[1]
            break
    for separator in ("，", "；", "。", "\n"):
        text = text.split(separator, 1)[0]
    for suffix in ("任务未完成", "未完成", "运行超时", "失败"):
        if text.endswith(suffix):
            text = text[: -len(suffix)]
            break
    text = text.strip()
    if not text or "引擎返回" in text:
        return fallback
    return text


def notification_failure_flows(error: str, fallback: str = "") -> str:
    """Extract all failed flows from one or more ``；``-joined messages."""
    flows: list[str] = []
    for part in str(error or "").replace(";", "；").split("；"):
        flow = notification_failure_flow(part, "")
        if flow and flow not in flows:
            flows.append(flow)
    return "、".join(flows) or fallback


def task_result_entry(item: dict) -> dict | None:
    """Per-plan-step result used by notification task lines."""
    tasks = item.get("tasks")
    name = ""
    if isinstance(tasks, (list, tuple)):
        name = "、".join(str(part) for part in tasks if part)
    elif tasks:
        name = str(tasks)
    if not name.strip():
        name = str(item.get("module") or item.get("label") or "").strip()
    name = name.strip()
    if not name:
        return None
    return {
        "name": name,
        "outcome": str(item.get("outcome") or "").strip(),
        "flow": str(item.get("flow") or "").strip(),
        "error": str(item.get("error") or "").strip(),
    }


def task_result_rows(items):
    rows = []
    for item in items:
        if item.get("task_results"):
            rows.extend(item["task_results"])
        elif (entry := task_result_entry(item)) is not None:
            rows.append(entry)
    return rows


def resolve_run_outcome(outcome: str | None, summaries: list[dict], failed: bool) -> str:
    if outcome == "stopped":
        return outcome
    if failed or outcome == "failed":
        return "failed"
    states = [
        resolve_completion(item.get("outcome", "success"), item.get("task_results")).outcome
        for item in summaries
    ]
    if "failed" in states:
        return "failed"
    if "stopped" in states:
        return "stopped"
    return "success"


def latest_summary_path(summaries: list[dict], key: str) -> str:
    return next(
        (
            str(item.get(key) or "")
            for item in reversed(summaries)
            if item.get(key)
        ),
        "",
    )


def summary_failures(summaries: list[dict]) -> list[dict]:
    failures: list[dict] = []
    for item in summaries:
        if item.get("outcome") != "failed":
            continue
        module_label = str(item.get("module") or "").strip()
        failures.append(
            {
                "game": str(item.get("game") or "").strip(),
                "module": module_label,
                "flow": str(item.get("flow") or "").strip() or module_label,
                "error": str(item.get("error") or "").strip(),
            }
        )
    return failures


def build_run_summary(
    *,
    label: str,
    outcome: str,
    summaries: list[dict],
    tasks: list[str],
    started_at: str,
    seconds: int,
    errors: list[str],
    failures: list[dict],
    task_results: list[dict] | None = None,
    issue_items: list[dict] | None = None,
) -> dict:
    return {
        "label": label,
        "outcome": outcome,
        "issues": sum(int(item.get("issues") or 0) for item in summaries),
        "cleanup_errors": [item["cleanup_error"] for item in summaries if item.get("cleanup_error")],
        "seconds": seconds,
        "tasks": tasks,
        "task_results": list(task_results or []),
        "started_at": started_at,
        "error": "；".join(errors),
        "failures": failures,
        "issue_items": list(issue_items or []),
        "report_path": latest_summary_path(summaries, "report_path"),
        "daily_report_path": latest_summary_path(summaries, "daily_report_path"),
    }


def recorder_summary(recorder, outcome: str, error: str = "") -> dict:
    """Build the per-run summary for one finished RunReportRecorder."""
    try:
        issue_items = list(recorder.issues_snapshot())
    except Exception:
        issue_items = []
    rows = list(getattr(recorder, "results", ()))
    final = resolve_completion(outcome, rows, error=error)
    outcome, error = final.outcome, final.error
    cleanup_error = getattr(recorder, "cleanup_error", "")
    summary = {
        "cleanup_error": cleanup_error,
        "cleanup_errors": [cleanup_error] if cleanup_error else [],
        "label": recorder.label,
        "outcome": outcome,
        "issues": recorder.issue_count,
        "issue_items": issue_items,
        "frames": recorder.frame_count,
        "seconds": recorder.duration_seconds,
        "started_at": recorder.started.strftime("%Y-%m-%d %H:%M:%S"),
        "tasks": [notification_task_label(recorder.task_keys) or recorder.label],
        "error": str(error or ""),
        "report_path": "",
    }
    game_names: list[str] = []
    for game_key in recorder.game_keys:
        try:
            game_name = get_game(str(game_key)).name
        except Exception:
            continue
        if game_name and game_name not in game_names:
            game_names.append(game_name)
    module_label = notification_task_label(recorder.task_keys) or recorder.label
    summary["game"] = "、".join(game_names)
    summary["module"] = module_label
    if outcome == "failed":
        summary["flow"] = notification_failure_flows(summary["error"], module_label)
    if rows:
        failed_steps = [str(row.get("name") or row.get("key") or "任务") for row in rows if row.get("outcome") in UNRESOLVED]
        if failed_steps:
            summary["flow"] = "、".join(failed_steps)
        summary["task_results"] = rows
        return summary
    summary["task_results"] = [
        {
            "name": module_label,
            "outcome": outcome,
            "flow": str(summary.get("flow") or ""),
            "error": str(summary.get("error") or "").strip(),
        }
    ]
    return summary


def aggregate_auto_summary(
    *,
    summaries: list[dict],
    auto_keys: list[str],
    background_plan_name: str = "",
    auto_error: str = "",
    auto_run_failed: bool = False,
    active_auto_label: str = "",
    started_at: str = "",
    outcome: str | None = None,
) -> dict:
    """Merge per-step summaries of a single-lane auto plan sequence."""
    items = []
    for summary in summaries:
        final = resolve_completion(summary.get("outcome", "success"), summary.get("task_results"))
        items.append(dict(summary, outcome=final.outcome, error=summary.get("error") or final.error))
    label = background_plan_name or schedule_plan_name(auto_keys) or "计划任务"
    final_outcome = resolve_run_outcome(outcome, items, auto_run_failed)
    tasks: list[str] = []
    for item in items:
        for task in item.get("tasks") or []:
            if task and task not in tasks:
                tasks.append(str(task))
    compact = notification_task_label(auto_keys)
    if compact:
        tasks = [compact]
    if not tasks:
        tasks = [label]
    errors: list[str] = [auto_error] if auto_error else []
    for item in items:
        error = str(item.get("error") or "").strip()
        if error and error not in errors:
            errors.append(error)
    failures = summary_failures(items)
    if not failures and auto_error:
        failures.append(
            {
                "game": "",
                "module": label,
                "flow": label,
                "error": str(auto_error).strip(),
            }
        )
    task_results = task_result_rows(items)
    issue_items = [
        issue
        for item in items
        for issue in (item.get("issue_items") or [])
        if isinstance(issue, dict)
    ]
    if not task_results:
        task_results.append(
            {
                "name": label,
                "outcome": final_outcome,
                "flow": "",
                "error": str(auto_error).strip(),
            }
        )
    elif final_outcome == "failed" and not any(
        row["outcome"] in UNRESOLVED for row in task_results
    ):
        task_results.append(
            {
                "name": active_auto_label or label,
                "outcome": "failed",
                "flow": label,
                "error": str(auto_error).strip(),
            }
        )
    return build_run_summary(
        label=label,
        outcome=final_outcome,
        summaries=items,
        tasks=tasks,
        started_at=started_at,
        seconds=sum(int(item.get("seconds") or 0) for item in items),
        errors=errors,
        failures=failures,
        task_results=task_results,
        issue_items=issue_items,
    )


def aggregate_parallel_summary(run, outcome: str | None = None) -> dict:
    """Merge per-lane summaries of one parallel (cloud + client) plan run."""
    summaries: list[dict] = []
    for lane in run.lanes.values():
        summaries.extend(lane.summaries)
    resolved = resolve_run_outcome(
        outcome, summaries, any(lane.failed for lane in run.lanes.values())
    )
    lane_parts: list[str] = []
    for lane in run.lanes.values():
        lane_label = schedule_plan_name(lane.task_keys) or lane.label
        lane_parts.append(f"{lane.label}：{lane_label}")
    errors: list[str] = []
    for summary in summaries:
        error_text = str(summary.get("error") or "").strip()
        if error_text and error_text not in errors:
            errors.append(error_text)
    for lane in run.lanes.values():
        error_text = str(lane.error or "").strip()
        if error_text and error_text not in errors:
            errors.append(error_text)
    failures = summary_failures(summaries)
    failed_games = {item.get("game") for item in failures}
    for lane in run.lanes.values():
        if not lane.failed or not lane.error:
            continue
        game_name = ""
        try:
            game_name = get_game(get_spec(lane.task_keys[0]).game).name
        except Exception:
            pass
        if game_name and game_name in failed_games:
            continue
        failures.append(
            {
                "game": game_name,
                "module": lane.label,
                "flow": lane.label,
                "error": str(lane.error),
            }
        )
        failed_games.add(game_name)
    label = run.plan_name or schedule_plan_name(run.auto_keys) or "计划任务"
    task_results: list[dict] = []
    for lane in run.lanes.values():
        lane_entries = task_result_rows(lane.summaries)
        if lane.failed and not any(
            row["outcome"] in UNRESOLVED for row in lane_entries
        ):
            lane_entries.append(
                {
                    "name": schedule_plan_name(lane.task_keys) or lane.label,
                    "outcome": "failed",
                    "flow": lane.label,
                    "error": str(lane.error or "").strip(),
                }
            )
        task_results.extend(lane_entries)
    if not task_results:
        task_results.append(
            {
                "name": label,
                "outcome": resolved,
                "flow": "",
                "error": "",
            }
        )
    issue_items = [
        issue
        for summary in summaries
        for issue in (summary.get("issue_items") or [])
        if isinstance(issue, dict)
    ]
    return build_run_summary(
        label=label,
        outcome=resolved,
        summaries=summaries,
        tasks=["；".join(lane_parts)],
        started_at=run.started_at,
        seconds=max(0, int((datetime.now() - run.started_dt).total_seconds())),
        errors=errors,
        failures=failures,
        task_results=task_results,
        issue_items=issue_items,
    )

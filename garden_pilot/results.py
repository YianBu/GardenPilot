"""逐项执行结果。引擎、云端状态与运行报告使用同一份可序列化记录。"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime

from .weekly import logical_date, mark_weekly_done, week_key, weekly_weekday

LABELS = {
    "success": "已完成", "already": "此前已完成", "empty": "无可做",
    "failed": "失败", "uncertain": "待核验", "blocked": "受阻",
    "stopped": "已停止", "deferred": "已延后", "unstarted": "未启动",
}
UNRESOLVED = {"failed", "uncertain", "blocked", "unstarted"}


@dataclass(frozen=True)
class Completion:
    outcome: str
    error: str = ""


def resolve_completion(outcome, rows=(), *, required=(), failures=(), error=""):
    """传输完成不等于业务成功。只有执行器知道实际派发的必做键。"""
    rows = list(rows or ())
    if outcome == "stopped":
        return Completion("stopped", str(error or ""))
    problems = [str(item) for item in failures or () if item]
    if error:
        problems[:0] = str(error).split("；")
    seen = set()
    stopped = False
    for row in rows:
        if not isinstance(row, dict):
            problems.append("任务结果格式无效")
            continue
        key = row.get("key")
        if key:
            seen.add(str(key))
        state = row.get("outcome")
        if state == "stopped":
            stopped = True
        elif state not in ("success", "already", "empty"):
            name = row.get("name") or key or "任务"
            detail = row.get("error") or row.get("evidence") or LABELS.get(state, "结果未知")
            problems.append(f"{name}：{detail}")
        steps = [s for s in row.get("steps") or () if isinstance(s, dict) and "outcome" in s]
        if steps:
            nested = resolve_completion("success", steps)
            if nested.outcome == "failed":
                problems.append(nested.error)
            elif nested.outcome == "stopped":
                stopped = True
    if stopped and not problems and outcome != "failed":
        return Completion("stopped")
    missing = [str(key) for key in required if key not in seen]
    if missing:
        problems.append("缺少必做任务结果：" + "、".join(missing))
    if problems or outcome not in ("success", "already", "empty"):
        return Completion("failed", "；".join(dict.fromkeys(problems)))
    return Completion("success")


def result(key, name, outcome, evidence="", *, game="", started=None, safe=None,
           attempts=1, action="", weekly=False, steps=None, failure_class="",
           recovery="", needs_agent=False, retryable=None, seconds=None):
    when = started or datetime.now()
    return {
        "key": key, "game": game, "name": name, "outcome": outcome,
        "period": week_key(when) if weekly else logical_date(when).isoformat(),
        "started_at": when.isoformat(timespec="seconds"), "attempts": attempts,
        "finished_at": datetime.now().isoformat(timespec="seconds"),
        "evidence": str(evidence), "safe": safe, "action": action,
        "error": str(evidence) if outcome in UNRESOLVED else "",
        # 逐项结果（可选）、失败分类与恢复建议：报告、通知与修复证据包共用。
        "steps": list(steps or ()),
        "failure_class": str(failure_class or ""),
        "recovery": str(recovery or ""),
        "needs_agent": bool(needs_agent),
        "retryable": retryable,
        # 本次任务/测试从开始到结束的秒数（可选）。
        "seconds": int(seconds) if seconds is not None else None,
    }


def task_result(key, outcome, evidence="", **kwargs):
    from .tasks import get_spec

    spec = get_spec(key)
    return result(key, spec.name, outcome, evidence, game=spec.game,
                  weekly=spec.weekly, **kwargs)


def confirm_weekly(row):
    """只接受本步骤的确认信号。跨刷新完成仍写入动作开始时所属周。"""
    key = row["key"]
    if (row["outcome"] in ("success", "already") and row["evidence"]
            and weekly_weekday(key) is not None):
        when = datetime.fromisoformat(row["started_at"])
        if mark_weekly_done(key, when, evidence=row["evidence"]) is None:
            raise RuntimeError(f"{row['name']}完成记录写入失败，请复核进度")

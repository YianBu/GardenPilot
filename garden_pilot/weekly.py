"""周常按本地周一 05:00 换周。仅声明开始日的项目随每日补跑。"""

from __future__ import annotations

from datetime import date, datetime, timedelta
from pathlib import Path

from .paths import LOG_DIR

WEEKDAY_LABELS = ("周一", "周二", "周三", "周四", "周五", "周六", "周日")
WEEKLY_MARKER_PREFIX = "weekly_"
WEEKLY_KEEP_WEEKS = 3


def _spec(task_key: str):
    try:
        from .modules import REGISTRY

        return REGISTRY.get_spec(str(task_key or ""))
    except Exception:
        return None


def is_weekly_task(task_key: str) -> bool:
    spec = _spec(task_key)
    return bool(spec is not None and getattr(spec, "weekly", False))


def weekly_weekday(task_key: str) -> int | None:
    """周常任务固定执行日（0=周一 … 6=周日）；非周常或任意一天返回 None。"""
    spec = _spec(task_key)
    if spec is None or not getattr(spec, "weekly", False):
        return None
    day = getattr(spec, "weekly_day", None)
    if day is None:
        return None
    try:
        day = int(day)
    except (TypeError, ValueError):
        return None
    return day if 0 <= day <= 6 else None


def runs_on_weekday(task_key: str, weekday: int | None = None) -> bool:
    """任务在指定星期几是否安排执行：非周常或未限定星期一律 True。"""
    day = weekly_weekday(task_key)
    if day is None:
        return True
    if weekday is None:
        weekday = logical_date().weekday()
    return int(weekday) == day


def weekly_due(task_key: str, moment: datetime | None = None) -> bool:
    """指定日为首个执行日。未指定日期的独立任务不自动派发。"""
    now = moment or datetime.now()
    first = weekly_weekday(task_key)
    if first is None or logical_date(now).weekday() < first:
        return False
    return not weekly_done(task_key, now)


def due_weekly_tasks(task_keys, moment: datetime | None = None) -> list[str]:
    """从一组任务 key 中筛出今天该做且本周未完成的周常任务。"""
    return [
        str(key)
        for key in (task_keys or [])
        if weekly_due(str(key), moment)
    ]


def logical_date(moment: datetime | None = None) -> date:
    return ((moment or datetime.now()) - timedelta(hours=5)).date()


def week_start(moment: datetime | None = None) -> date:
    day = logical_date(moment)
    return day - timedelta(days=day.weekday())


def week_key(moment: datetime | None = None) -> str:
    return week_start(moment).isoformat()


def _key_token(task_key: str) -> str:
    token = str(task_key or "")
    token = "".join(ch if ch.isalnum() or ch in "_-" else "_" for ch in token)
    return token[:100]


def marker_path(task_key: str, moment: datetime | None = None) -> Path:
    return Path(LOG_DIR) / (
        f"{WEEKLY_MARKER_PREFIX}{week_key(moment)}_{_key_token(task_key)}.done"
    )


def weekly_done(task_key: str, moment: datetime | None = None) -> bool:
    try:
        # 旧版标记仅代表整组退出成功，缺少单项证据，重新核验一次。
        return bool(weekly_done_at(task_key, moment))
    except Exception:
        return False


def weekly_done_at(task_key: str, moment: datetime | None = None) -> str:
    """返回本周完成标记里记录的时间文本；没有标记时返回空字符串。"""
    try:
        path = marker_path(task_key, moment)
        if not path.is_file():
            return ""
        stamp, sep, evidence = path.read_text(encoding="utf-8").partition("\n")
        return stamp.strip() if sep and evidence.strip() else ""
    except Exception:
        return ""


def mark_weekly_done(task_key: str, moment: datetime | None = None, *, evidence: str = "已完成") -> Path | None:
    """写入本周完成标记；非周常任务不写并返回 None。"""
    if not is_weekly_task(task_key):
        return None
    try:
        path = marker_path(task_key, moment)
        path.parent.mkdir(parents=True, exist_ok=True)
        stamp = (moment or datetime.now()).strftime("%Y-%m-%d %H:%M:%S")
        from uuid import uuid4

        temp = path.with_suffix(f".{uuid4().hex}.tmp")
        temp.write_text(f"{stamp}\n{evidence}", encoding="utf-8")
        temp.replace(path)
        return path
    except Exception:
        return None


def clear_weekly_done(task_key: str, moment: datetime | None = None) -> None:
    try:
        marker_path(task_key, moment).unlink(missing_ok=True)
    except OSError:
        pass


def weekly_status(task_keys, moment: datetime | None = None) -> dict[str, bool]:
    """``{task key: 本周是否已完成}``，只包含周常任务。"""
    result: dict[str, bool] = {}
    for key in task_keys or []:
        if is_weekly_task(str(key)):
            result[str(key)] = weekly_done(str(key), moment)
    return result


def mark_finished(task_keys, outcome: str, moment: datetime | None = None) -> list[str]:
    """运行结束写周常标记：只有成功的周常任务记为本周已完成（失败可补跑）。"""
    if str(outcome or "") != "success":
        return []
    marked: list[str] = []
    for key in task_keys or []:
        if mark_weekly_done(str(key), moment) is not None:
            marked.append(str(key))
    return marked


def prune_weekly_markers(
    moment: datetime | None = None, keep_weeks: int = WEEKLY_KEEP_WEEKS
) -> int:
    """删除超过 keep_weeks 周的旧周常标记文件，返回删除数量。"""
    try:
        cutoff = week_start(moment) - timedelta(weeks=max(1, int(keep_weeks)))
    except Exception:
        return 0
    removed = 0
    try:
        candidates = list(Path(LOG_DIR).glob(f"{WEEKLY_MARKER_PREFIX}*.done"))
    except OSError:
        return 0
    for path in candidates:
        name = path.name[len(WEEKLY_MARKER_PREFIX) :]
        stamp = name.split("_", 1)[0]
        try:
            marker_day = date.fromisoformat(stamp)
        except ValueError:
            continue
        if marker_day < cutoff:
            try:
                path.unlink()
                removed += 1
            except OSError:
                pass
    return removed

"""希尔伯特旅馆周状态：功绩进度、达标日与重案回顾日（供每日主任务替代判断）。

状态文件：``LOG_DIR/weekly_hotel_<周一日期>.json``

.. code-block:: json

    {
      "week": "2026-12-28",
      "progress": 2700,
      "reached_on": "2026-12-30",
      "review_day": "2026-12-31",
      "updated_at": "2026-12-30 12:34:56",
      "source": "hotel"
    }

- 周一 05:00 换周（``weekly.week_start``），每周独立一个文件；
- ``progress``：旅馆大厅/每周报酬页 OCR 核验到的功绩进度（0~3000）；
- ``reached_on``：仅当核验到进度 ≥3000 **且**领完每周报酬时写入，之后不再改动；
- ``review_day``：``reached_on`` 的次日（配置了重案回顾且达标日不是周日时才设），当天不打旅馆。
"""

from __future__ import annotations

import json
import re
from datetime import date, datetime, timedelta
from pathlib import Path
from uuid import uuid4

from .. import weekly as _weekly
from ..paths import LOG_DIR

HOTEL_MODES: tuple[str, ...] = ("off", "weekly", "daily")
HOTEL_MODE_LABELS: dict[str, str] = {"off": "关闭", "weekly": "周常", "daily": "周常+日常"}
WEEKLY_MAX_PROGRESS = 3000
# 与引擎 hotel_free.WEEKLY_DONE_STATES 一致：本次领到 / 页面核实已领完 / 大厅无异领红点。
WEEKLY_DONE_STATES: tuple[str, ...] = ("已领取", "已核验领完", "无红点")
STATE_SOURCE = "hotel"


def normalize_mode(value: object) -> str:
    text = str(value or "").strip().lower()
    return text if text in HOTEL_MODES else "off"


_PROGRESS_TEXT = re.compile(r"(\d{1,4})\s*/\s*(\d{2,4})")


def parse_progress_text(value: object) -> int | None:
    """把引擎信息栏里的「2700/3000」解析为整数进度；缺失或格式不符返回 None。"""
    if isinstance(value, bool) or value is None:
        return None
    if isinstance(value, (int, float)):
        number = int(value)
        return number if 0 <= number <= WEEKLY_MAX_PROGRESS else None
    match = _PROGRESS_TEXT.search(str(value))
    if not match:
        return None
    current, total = int(match[1]), int(match[2])
    if total != WEEKLY_MAX_PROGRESS:
        return None
    return current if 0 <= current <= WEEKLY_MAX_PROGRESS else None


def _week_start(moment: datetime | None = None) -> date:
    day = _weekly.logical_date(moment)
    return day - timedelta(days=day.weekday())


def state_path(moment: datetime | None = None) -> Path:
    return Path(LOG_DIR) / f"weekly_hotel_{_week_start(moment).isoformat()}.json"


def _clean_date(value: object) -> str | None:
    text = str(value or "").strip()
    if not text:
        return None
    try:
        return date.fromisoformat(text).isoformat()
    except ValueError:
        return None


def _clean_progress(value: object) -> int | None:
    if isinstance(value, bool) or value is None:
        return None
    try:
        number = int(value)
    except (TypeError, ValueError):
        return None
    return max(0, min(WEEKLY_MAX_PROGRESS, number))


def default_state(moment: datetime | None = None) -> dict:
    return {
        "week": _week_start(moment).isoformat(),
        "progress": None,
        "reached_on": None,
        "review_day": None,
        "updated_at": "",
        "source": STATE_SOURCE,
    }


def load_hotel_week_state(moment: datetime | None = None) -> dict:
    """读取本周旅馆状态；文件缺失或损坏时返回空状态（未达标）。"""
    state = default_state(moment)
    try:
        raw = json.loads(state_path(moment).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return state
    if not isinstance(raw, dict):
        return state
    if str(raw.get("week") or state["week"]) != state["week"]:
        return state
    state.update(
        progress=_clean_progress(raw.get("progress")),
        reached_on=_clean_date(raw.get("reached_on")),
        review_day=_clean_date(raw.get("review_day")),
        updated_at=str(raw.get("updated_at") or ""),
        source=str(raw.get("source") or STATE_SOURCE),
    )
    return state


def save_hotel_week_state(state: dict, moment: datetime | None = None) -> Path | None:
    target = state_path(moment)
    try:
        target.parent.mkdir(parents=True, exist_ok=True)
        temp = target.with_suffix(f".{uuid4().hex}.tmp")
        temp.write_text(
            json.dumps(state, ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8",
        )
        temp.replace(target)
        return target
    except OSError:
        return None


def review_day_for(day: date, settings) -> date | None:
    """达标后的重案回顾日：次日安排重案回顾、不打旅馆。

    只在配置了重案回顾（勾了重案回顾或勾了培养目标）且达标日不是周日时设立；
    周日达标时次日已是新的一周（重案回顾同步刷新），直接不设。"""
    if settings is None:
        return None
    from .settings import weekly_review_configured

    if not weekly_review_configured(settings):
        return None
    if day.weekday() == 6:
        return None
    return day + timedelta(days=1)


def record_result(
    *,
    progress: int | None,
    weekly_status: str,
    settings,
    moment: datetime | None = None,
) -> bool:
    """记录一次旅馆运行核验到的功绩进度与每周报酬状态；本次新达标（写入 reached_on）返回 True。"""
    state = load_hotel_week_state(moment)
    changed = False
    if progress is not None:
        value = max(0, min(WEEKLY_MAX_PROGRESS, int(progress)))
        if state["progress"] is None or value > state["progress"]:
            state["progress"] = value
            changed = True
    weekly = str(weekly_status or "").strip()
    newly_reached = False
    if not state["reached_on"] and weekly in WEEKLY_DONE_STATES:
        current = state["progress"]
        if current is not None and current >= WEEKLY_MAX_PROGRESS:
            reached = _weekly.logical_date(moment)
            review = review_day_for(reached, settings)
            state["reached_on"] = reached.isoformat()
            state["review_day"] = review.isoformat() if review else None
            newly_reached = True
            changed = True
    if changed:
        state["updated_at"] = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        state["source"] = STATE_SOURCE
        save_hotel_week_state(state, moment)
    return newly_reached


def hotel_review_day(settings, moment: datetime | None = None) -> str | None:
    """今天的重案回顾日（达标次日，且本周重案回顾尚未完成）时返回日期文本，否则 None。"""
    state = load_hotel_week_state(moment)
    reached_on = state.get("reached_on")
    if not reached_on:
        return None
    if normalize_mode(getattr(settings, "hotel_mode", "off")) != "daily":
        return None
    from .settings import weekly_review_configured

    if not weekly_review_configured(settings):
        return None
    today = _weekly.logical_date(moment).isoformat()
    if today > reached_on and not _weekly.weekly_done("sp_weekly_review", moment):
        return today
    return None


def hotel_takes_over(settings, moment: datetime | None = None) -> bool:
    """今日每日主任务由旅馆接管（替代重案回顾与历练）吗？

    - off：不接管；
    - weekly：接管至达标当天结束，次日刷新后恢复正常每日；
    - daily：本周尚未达标前接管；达标后每天继续接管，但重案回顾日（达标次日，
      搭配了重案回顾且本周重案回顾未完成时）不接管，让当天去跑重案回顾。
    """
    mode = normalize_mode(getattr(settings, "hotel_mode", "off"))
    if mode not in ("weekly", "daily"):
        return False
    state = load_hotel_week_state(moment)
    if not state.get("reached_on"):
        return True
    if mode == "weekly":
        # 达标日的普通历练由旅馆任务内部补跑。保留原步骤，重开页面时仍能匹配今日回执。
        return state["reached_on"] == _weekly.logical_date(moment).isoformat()
    return hotel_review_day(settings, moment) is None

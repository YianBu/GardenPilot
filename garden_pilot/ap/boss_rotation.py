"""蓝色星原（AP）· 首领挑战轮换进度。

记录每天按顺序打过的首领关卡，以及下一次要从哪个首领开始：
每打完一场，起点推进到顺序里的下一个首领；进度跨天保留，
第二天从上次结束的下一个首领接着打。文件保存在
``config/ap_boss_rotation.json``。
"""

from __future__ import annotations

import os
import threading
from datetime import datetime
from pathlib import Path

from ..paths import CONFIG_DIR
from ..settings_io import SettingsError, atomic_json, read_object

# 测试可把 STORE_PATH 指到临时文件；None 时按环境变量 / config 目录解析。
STORE_PATH: Path | None = None
ENV_OVERRIDE = "GARDENPILOT_AP_BOSS_ROTATION_FILE"
# 只保留最近这些天的记录，避免文件无限增长。
MAX_HISTORY_DAYS = 14

_LOCK = threading.RLock()


def store_path() -> Path:
    if STORE_PATH is not None:
        return Path(STORE_PATH)
    override = os.environ.get(ENV_OVERRIDE, "").strip()
    if override:
        return Path(override)
    return CONFIG_DIR / "ap_boss_rotation.json"


def _day(now: datetime | None = None) -> str:
    try:
        from ..daily_progress import logical_day

        return logical_day(now=now)
    except Exception:
        return (now or datetime.now()).date().isoformat()


def _clean_days(value: object) -> dict[str, list[str]]:
    if not isinstance(value, dict):
        return {}
    days: dict[str, list[str]] = {}
    for day, stages in value.items():
        if not isinstance(day, str) or not day or not isinstance(stages, list):
            continue
        names = [stage for stage in stages if isinstance(stage, str) and stage]
        if names:
            days[day] = names
    return days


def load_state(path: Path | None = None) -> dict:
    """读取轮换进度；文件缺失或损坏时返回空状态。"""
    target = Path(path) if path else store_path()
    try:
        raw = read_object(target)
    except (SettingsError, OSError):
        raw = None
    if not isinstance(raw, dict):
        return {"next": "", "day": "", "days": {}}
    return {
        "next": raw.get("next") if isinstance(raw.get("next"), str) else "",
        "day": raw.get("day") if isinstance(raw.get("day"), str) else "",
        "days": _clean_days(raw.get("days")),
    }


def resolve_start(order, state: dict | None = None) -> str:
    """下一次从哪个首领开始：沿用记录的下一关，不在顺序里时从第一个开始。"""
    stages = [str(stage) for stage in order]
    if not stages:
        return ""
    data = state if isinstance(state, dict) else load_state()
    saved = data.get("next")
    return saved if saved in stages else stages[0]


def today_fought(order, state: dict | None = None, *, now: datetime | None = None) -> list[str]:
    """今天已经打过的首领（按先后顺序，只保留仍在当前顺序里的）。"""
    stages = [str(stage) for stage in order]
    data = state if isinstance(state, dict) else load_state()
    days = data.get("days") if isinstance(data, dict) else None
    fought = days.get(_day(now), []) if isinstance(days, dict) else []
    return [stage for stage in fought if stage in stages]


def record_clear(order, stage: str, *, path: Path | None = None, now: datetime | None = None) -> dict:
    """记录完成一场首领挑战，并把下一次起点推进到顺序里的下一个首领。"""
    stages = [str(stage_name) for stage_name in order]
    stage = str(stage)
    if stage not in stages:
        raise ValueError(f"首领关卡不在当前顺序中：{stage}")
    target = Path(path) if path else store_path()
    moment = now or datetime.now()
    day = _day(moment)
    next_stage = stages[(stages.index(stage) + 1) % len(stages)]
    with _LOCK:
        state = load_state(target)
        days = dict(state["days"])
        days[day] = [*days.get(day, []), stage]
        if len(days) > MAX_HISTORY_DAYS:
            days = {key: days[key] for key in sorted(days)[-MAX_HISTORY_DAYS:]}
        state = {"next": next_stage, "day": day, "days": days}
        atomic_json(target, state, indent=2)
        return state

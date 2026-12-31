"""每日执行流程的完成进度：按逻辑日保留，到下一次刷新时间点自动失效。

每个游戏各自记录今天已完成的步骤 key，文件保存在 ``config/daily_progress.json``。
「今天」与计划标记、每日报告使用同一个刷新口径（设置里的 ``daily_reset_hour``，
默认 05:00）：刷新时间点一到，前一天保存的步骤不再生效。
"""

from __future__ import annotations

import os
import threading
from datetime import datetime, timedelta
from pathlib import Path

from .paths import CONFIG_DIR
from .settings_io import atomic_json, read_object, SettingsError

# 测试可把 STORE_PATH 指到临时文件；None 时按环境变量 / config 目录解析。
STORE_PATH: Path | None = None
ENV_OVERRIDE = "GARDENPILOT_DAILY_PROGRESS_FILE"

_LOCK = threading.RLock()
_pending: dict[Path, dict] = {}


def reset_hour() -> int:
    """每日刷新时间（小时），读取失败时回退到 5 点。"""
    try:
        from .app_settings import load_settings

        return max(0, min(23, int(load_settings().daily_reset_hour)))
    except Exception:
        return 5


def logical_day(reset_hour_value: int | None = None, now: datetime | None = None) -> str:
    """返回时刻所属的逻辑日；刷新时间点之前仍算前一天。"""
    hour = reset_hour() if reset_hour_value is None else int(reset_hour_value)
    hour = max(0, min(23, hour))
    moment = now or datetime.now()
    if moment.hour < hour:
        moment -= timedelta(days=1)
    return moment.date().isoformat()


def store_path() -> Path:
    if STORE_PATH is not None:
        return Path(STORE_PATH)
    override = os.environ.get(ENV_OVERRIDE, "").strip()
    if override:
        return Path(override)
    return CONFIG_DIR / "daily_progress.json"


def _load() -> dict:
    path = store_path()
    if path in _pending:
        data = _pending[path]
        try:
            _save(data)
        except OSError:
            pass
        return data
    try:
        return read_object(path) or {}
    except SettingsError as exc:
        raise OSError(str(exc)) from exc


def _save(data: dict) -> None:
    path = store_path()
    try:
        atomic_json(path, data)
    except OSError:
        _pending[path] = data
        raise
    _pending.pop(path, None)


def batch_time():
    return reset_hour(), datetime.now()


def result_stamp(row, *, hour, now):
    """按核验时刻归属，旧回执使用开始时间。过期或无效的回执不能改写今天。"""
    stamp = row.get("finished_at") or row.get("started_at")
    try:
        when = datetime.fromisoformat(stamp) if stamp else now
    except (TypeError, ValueError):
        return None
    return when.strftime("%H:%M") if logical_day(hour, when) == logical_day(hour, now) else None


def apply_changes(game_key, changes, *, hour, now):
    """同批回执用同一刷新点，只读写一次进度文件。None 表示撤销。"""
    if not game_key or not changes:
        return
    day = logical_day(hour, now)
    with _LOCK:
        data = _load()
        old = _steps_for_day(data, game_key, day)
        steps = dict(old)
        for key, stamp in changes.items():
            if stamp is None:
                steps.pop(key, None)
            else:
                steps.setdefault(key, stamp)
        if old != steps:
            data[game_key] = {"day": day, "steps": steps}
            _save(data)


# 旧版任务 key 并入新任务后，读取当天进度时沿用原来的完成记录。
_LEGACY_STEP_ALIASES: dict[str, dict[str, str]] = {
    "ap": {"ap_home_order": "ap_home_production"},
}


def _steps_for_day(data: dict, game_key: str, day: str) -> dict[str, str]:
    entry = data.get(game_key)
    if not isinstance(entry, dict) or entry.get("day") != day:
        return {}
    steps = entry.get("steps")
    if not isinstance(steps, dict):
        return {}
    result = {
        str(key): str(value)
        for key, value in steps.items()
        if key and isinstance(value, str) and value
    }
    for old_key, new_key in _LEGACY_STEP_ALIASES.get(game_key, {}).items():
        if old_key in result:
            result.setdefault(new_key, result.pop(old_key))
    return result


def done_steps(
    game_key: str,
    *,
    reset_hour_value: int | None = None,
    now: datetime | None = None,
) -> dict[str, str]:
    """返回该游戏今天已完成的步骤（step key → 完成时刻 HH:MM）。"""
    if not game_key:
        return {}
    day = logical_day(reset_hour_value, now)
    with _LOCK:
        return _steps_for_day(_load(), str(game_key), day)


def mark_done(
    game_key: str,
    keys,
    *,
    reset_hour_value: int | None = None,
    now: datetime | None = None,
) -> dict[str, str]:
    """把步骤记为今天已完成，返回更新后今天的完成集合。"""
    if not game_key:
        return {}
    wanted = [str(key) for key in (keys or ()) if key]
    if not wanted:
        return done_steps(game_key, reset_hour_value=reset_hour_value, now=now)
    moment = now or datetime.now()
    day = logical_day(reset_hour_value, moment)
    stamp = moment.strftime("%H:%M")
    game_key = str(game_key)
    with _LOCK:
        data = _load()
        steps = dict(_steps_for_day(data, game_key, day))
        changed = False
        for key in wanted:
            if key not in steps:
                steps[key] = stamp
                changed = True
        entry = data.get(game_key)
        stale = not isinstance(entry, dict) or entry.get("day") != day
        if changed or stale:
            data[game_key] = {"day": day, "steps": steps}
            _save(data)
        return dict(steps)


def unmark_done(
    game_key: str,
    keys,
    *,
    reset_hour_value: int | None = None,
    now: datetime | None = None,
) -> dict[str, str]:
    """撤销步骤的今日完成标记（例如本次运行结果为失败/待核验）。"""
    if not game_key:
        return {}
    unwanted = {str(key) for key in (keys or ()) if key}
    if not unwanted:
        return done_steps(game_key, reset_hour_value=reset_hour_value, now=now)
    day = logical_day(reset_hour_value, now)
    game_key = str(game_key)
    with _LOCK:
        data = _load()
        steps = dict(_steps_for_day(data, game_key, day))
        removed = [key for key in unwanted if key in steps]
        if removed:
            for key in removed:
                del steps[key]
            data[game_key] = {"day": day, "steps": steps}
            _save(data)
        return steps


def clear(game_key: str | None = None) -> None:
    """清空全部进度，或只清空一个游戏的进度。"""
    with _LOCK:
        if game_key is None:
            path = store_path()
            _pending.pop(path, None)
            try:
                path.unlink()
            except OSError:
                pass
            return
        data = _load()
        if str(game_key) in data:
            data.pop(str(game_key), None)
            _save(data)

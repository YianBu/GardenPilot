"""异环（NTE）· 清活力待办。等待期间不持有客户端或运行锁。"""

from __future__ import annotations

import json
import logging
import threading
from datetime import date, datetime, time, timedelta
from uuid import uuid4

from .. import weekly

KEY = "nte_volleyball_energy"
DELAYS = (15, 30, 60)
_LOCK = threading.RLock()


def _cap_path(now):
    return weekly.LOG_DIR / f"nte_delivery_cap_{weekly.week_key(now)}.json"


def cap_day(now=None):
    now = now or datetime.now()
    try:
        record = json.loads(_cap_path(now).read_text(encoding="utf-8"))
        day = date.fromisoformat(record["day"])
        if weekly.week_start(now) <= day <= weekly.logical_date(now):
            return day
    except (OSError, ValueError, KeyError, TypeError):
        pass
    return None


def note_cap(now=None):
    """首次读到提示就记录，后续派单或当天重跑不能把日期向后推。"""
    now = now or datetime.now()
    with _LOCK:
        if day := cap_day(now):
            return day
        day = weekly.logical_date(now)
        path = _cap_path(now)
        path.parent.mkdir(parents=True, exist_ok=True)
        temp = path.with_suffix(f".{uuid4().hex}.tmp")
        temp.write_text(json.dumps({"day": day.isoformat()}), encoding="utf-8")
        temp.replace(path)
        return day


def delivery_due(now=None):
    now = now or datetime.now()
    day = cap_day(now)
    return day is None or day == weekly.logical_date(now)


def in_refresh_guard(now=None):
    now = now or datetime.now()
    return now.weekday() == 0 and time(4, 45) <= now.time() < time(5)


def can_start(week, now=None, *, scheduled=True):
    now = now or datetime.now()
    if week != weekly.week_key(now):
        return False
    if scheduled and (delivery_due(now) or weekly.weekly_done(KEY, now)):
        return False
    return not in_refresh_guard(now)


def _path():
    return weekly.LOG_DIR / "nte_energy_pending.json"


def _read():
    try:
        data = json.loads(_path().read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except (ValueError, OSError):
        return {}


def cancel():
    with _LOCK:
        _path().unlink(missing_ok=True)


def defer(week, *, balance=None, reason="", immediate=False, now=None, progress=False):
    """同周只保留一条。实测余额减少后从第一档重新计时。"""
    now = now or datetime.now()
    if not can_start(week, now) or weekly.weekly_done(KEY, now):
        return None
    with _LOCK:
        old = _read()
        if old.get("week") != week:
            old = {}
        last = old.get("balance")
        if type(balance) is int and type(last) is int and balance < last:
            progress = True
        attempts = old.get("attempts")
        if progress or type(attempts) is not int or attempts < 0:
            attempts = 0
        delay = 0 if immediate else DELAYS[min(attempts, len(DELAYS) - 1)]
        due = now + timedelta(minutes=delay)
        data = dict(week=week, due=due.isoformat(), attempts=attempts + int(not immediate),
                    balance=balance if balance is not None else last, reason=reason)
        path = _path()
        path.parent.mkdir(parents=True, exist_ok=True)
        temp = path.with_suffix(f".{uuid4().hex}.tmp")
        temp.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
        temp.replace(path)
        return due


def ready(now=None):
    from .settings import load_settings

    now = now or datetime.now()
    with _LOCK:
        data = _read()
        if not data:
            return False
        if data.get("week") != weekly.week_key(now):
            logging.getLogger(__name__).info(
                "异环清活力已换周，旧待办作废。最后确认余额 %s", data.get("balance")
            )
            cancel()
            return False
        if delivery_due(now) or weekly.weekly_done(KEY, now) or KEY not in load_settings().extra_tasks:
            cancel()
            return False
        try:
            return can_start(data["week"], now) and now >= datetime.fromisoformat(data["due"])
        except (KeyError, ValueError, TypeError):
            return False

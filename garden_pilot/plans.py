"""Local one-stop plans with an execution time and optional Windows trigger."""

from __future__ import annotations

import json
import time
import uuid
from dataclasses import asdict, dataclass, field
from datetime import datetime, timedelta
from .modules.registry import REGISTRY
from .paths import CONFIG_DIR
from .settings_io import atomic_json
from .tasks.registry import get_spec, group_task_keys, schedule_plan_name


PLANS_PATH = CONFIG_DIR / "schedule_plans.json"


def task_lane(task_key: str) -> str:
    """Return the fixed plan row for one task key (``client`` / ``cloud``)."""
    try:
        game = get_spec(str(task_key or "")).game
    except KeyError:
        game = ""
    return REGISTRY.plan_lane(game) if game else "client"


def split_plan_lanes(task_keys) -> tuple[list[str], list[str]]:
    """Split plan cards into the cloud-game lane and the client lane.

    The relative order inside each lane is preserved.  Unknown keys stay on
    the client lane so a stale plan never silently loses cards.
    """
    cloud: list[str] = []
    client: list[str] = []
    for key in group_task_keys(task_keys):
        if task_lane(key) == "cloud":
            cloud.append(key)
        else:
            client.append(key)
    return group_task_keys(cloud), group_task_keys(client)


def runs_last(task_key: str) -> bool:
    try:
        return REGISTRY.get(get_spec(task_key).game).schedule_last
    except KeyError:
        return False


def normalize_plan_keys(task_keys) -> list[str]:
    """Stable ordering keeps game groups intact and pinned groups at the end."""
    return sorted(group_task_keys(task_keys), key=runs_last)


def _parse_time(text: str) -> tuple[int, int]:
    parts = str(text or "").strip().split(":")
    if len(parts) != 2 or len(parts[0]) not in (1, 2) or len(parts[1]) != 2:
        raise ValueError("时间格式应为 HH:MM。")
    if not parts[0].isdigit() or not parts[1].isdigit():
        raise ValueError("时间格式应为 HH:MM。")
    hour, minute = int(parts[0]), int(parts[1])
    if not (0 <= hour < 24 and 0 <= minute < 60):
        raise ValueError("时间超出有效范围。")
    return hour, minute


def _validate_row(raw, *, daily, require_id=True):
    if not isinstance(raw, dict):
        raise ValueError("计划应为对象")
    if require_id or "id" in raw:
        identity = raw.get("id")
        if not isinstance(identity, str) or not identity.strip() or identity != identity.strip():
            raise ValueError("计划 ID 缺失或无效")
    for key in ("enabled", "exit_after", "logoff_child_session", "wait_previous", "windows_trigger"):
        if type(raw.get(key, False)) is not bool:
            raise ValueError(f"{key} 应为布尔值")
    hours = raw.get("timeout_hours", 0)
    if type(hours) is not int or not 0 <= hours <= 24:
        raise ValueError("超时应为 0 至 24 的整数")
    if daily:
        for key in ("task_keys", "disabled_task_keys"):
            keys = raw.get(key, [] if key == "disabled_task_keys" else None)
            if not isinstance(keys, list) or any(
                not isinstance(k, str) or not k.strip() or k != k.strip() for k in keys
            ):
                raise ValueError(f"{key} 应为任务键列表")
    else:
        day = raw.get("date_text")
        if not isinstance(day, str) or datetime.strptime(day, "%Y-%m-%d").date().isoformat() != day:
            raise ValueError("日期格式应为 YYYY-MM-DD。")


@dataclass
class Plan:
    id: str
    name: str
    time_text: str
    task_keys: list[str] = field(default_factory=list)
    disabled_task_keys: list[str] = field(default_factory=list)
    enabled: bool = True
    timeout_hours: int = 0
    exit_after: bool = False
    logoff_child_session: bool = False
    wait_previous: bool = False
    windows_trigger: bool = False
    windows_time: str = ""
    windows_task_name: str = ""
    created_at: str = ""
    updated_at: str = ""

    def __post_init__(self) -> None:
        self.task_keys = normalize_plan_keys(self.task_keys)

    @property
    def sequence_text(self) -> str:
        return schedule_plan_name(self.task_keys) or "未识别"

    @property
    def active_task_keys(self) -> list[str]:
        disabled = set(self.disabled_task_keys or [])
        return normalize_plan_keys(
            [key for key in self.task_keys if key not in disabled]
        )

    @property
    def client_task_keys(self) -> list[str]:
        _cloud, client = split_plan_lanes(self.task_keys)
        return client

    @property
    def cloud_task_keys(self) -> list[str]:
        cloud, _client = split_plan_lanes(self.task_keys)
        return cloud

    def scheduled_today(self, moment: datetime) -> datetime | None:
        try:
            hour, minute = _parse_time(self.time_text)
        except ValueError:
            return None
        return moment.replace(hour=hour, minute=minute, second=0, microsecond=0)

    def next_run(
        self, now: datetime | None = None, time_text: str | None = None
    ) -> datetime | None:
        now = now or datetime.now()
        source_time = time_text or self.time_text
        try:
            hour, minute = _parse_time(source_time)
        except ValueError:
            return None
        for offset in range(0, 2):
            day = now + timedelta(days=offset)
            candidate = day.replace(hour=hour, minute=minute, second=0, microsecond=0)
            if candidate > now:
                return candidate
        return None

    def next_run_text(
        self, now: datetime | None = None, time_text: str | None = None
    ) -> str:
        value = self.next_run(now, time_text)
        return value.strftime("%m-%d %H:%M") if value else "—"

    def due(self, now: datetime, catch_up_minutes: int) -> bool:
        if not self.enabled:
            return False
        scheduled = self.scheduled_today(now)
        if scheduled is None or now < scheduled:
            return False
        return (now - scheduled).total_seconds() <= max(1, int(catch_up_minutes)) * 60

    def to_dict(self) -> dict:
        return asdict(self)

    @classmethod
    def from_dict(cls, raw: dict) -> "Plan":
        _validate_row(raw, daily=True, require_id=False)
        keys = group_task_keys(
            [str(key) for key in raw.get("task_keys", []) if key]
        )
        disabled = [
            str(key) for key in raw.get("disabled_task_keys", []) if key
        ]
        plan = cls(
            id=str(raw.get("id") or ""),
            name=str(raw.get("name") or "").strip(),
            time_text=str(raw.get("time_text") or "").strip(),
            task_keys=keys,
            disabled_task_keys=[key for key in disabled if key in keys],
            enabled=bool(raw.get("enabled", True)),
            timeout_hours=max(0, int(raw.get("timeout_hours", 0) or 0)),
            exit_after=bool(raw.get("exit_after", False)),
            logoff_child_session=bool(raw.get("logoff_child_session", False)),
            wait_previous=bool(raw.get("wait_previous", False)),
            windows_trigger=bool(raw.get("windows_trigger", False)),
            windows_time=str(raw.get("windows_time") or "").strip(),
            windows_task_name=str(raw.get("windows_task_name") or "").strip(),
            created_at=str(raw.get("created_at") or ""),
            updated_at=str(raw.get("updated_at") or ""),
        )
        if not plan.id:
            plan.id = new_plan_id()
        if not plan.name:
            plan.name = plan.sequence_text
        _parse_time(plan.time_text)
        return plan


def new_plan_id() -> str:
    return time.strftime("%Y%m%d%H%M%S") + "-" + uuid.uuid4().hex[:6]


def parse_rows(raw, key, *, strict=True):
    version = raw.get("version", 1) if isinstance(raw, dict) else 1
    if type(version) is not int or version != 1:
        raise ValueError("不支持的计划版本")
    items = raw.get(key) if isinstance(raw, dict) else raw
    if not isinstance(items, list):
        raise ValueError(f"{key} 应为列表")
    parse = Plan.from_dict if key == "plans" else OneOffPlan.from_dict
    ids = set()
    rows = []
    for index, item in enumerate(items, 1):
        try:
            if not isinstance(item, dict) or "id" not in item:
                raise ValueError("缺少计划 ID")
            row = parse(item)
            if row.id in ids:
                raise ValueError("计划 ID 重复")
            ids.add(row.id)
            rows.append(row)
        except (TypeError, ValueError, OverflowError) as exc:
            if strict:
                raise ValueError(f"第 {index} 条计划无效：{exc}") from exc
    return rows


def _load_rows(path, key, *, strict):
    try:
        raw = json.loads(path.read_text(encoding="utf-8-sig"))
        return parse_rows(raw, key, strict=strict)
    except FileNotFoundError:
        return []
    except (OSError, ValueError, RecursionError) as exc:
        if strict:
            raise ValueError(f"{path.name} 读取失败：{exc}") from exc
        return []


def _save_rows(path, key, items):
    data = {"version": 1, key: [item.to_dict() for item in items]}
    parse_rows(data, key)
    atomic_json(path, data)


def load_plans(*, strict: bool = False) -> list[Plan]:
    return _load_rows(PLANS_PATH, "plans", strict=strict)


def save_plans(plans: list[Plan]) -> None:
    _save_rows(PLANS_PATH, "plans", plans)


def upsert_plan(plan: Plan) -> None:
    plans = [item for item in load_plans(strict=True) if item.id != plan.id]
    plan.updated_at = datetime.now().isoformat(timespec="seconds")
    if not plan.created_at:
        plan.created_at = plan.updated_at
    plans.append(plan)
    save_plans(plans)


def delete_plan(plan_id: str) -> None:
    save_plans([item for item in load_plans(strict=True) if item.id != plan_id])


def unique_plan_name(plans: list[Plan], base: str) -> str:
    base = (base or "计划").strip()
    names = {plan.name for plan in plans}
    if base not in names:
        return base
    suffix = 2
    while f"{base} ({suffix})" in names:
        suffix += 1
    return f"{base} ({suffix})"


def plan_from_windows_task(row) -> Plan:
    time_text = str(getattr(row, "time_text", "") or "")
    try:
        _parse_time(time_text)
    except ValueError:
        time_text = "09:00"
    return Plan(
        id="win-" + new_plan_id(),
        name=str(getattr(row, "name", "") or "迁移计划"),
        time_text=time_text,
        task_keys=[str(key) for key in getattr(row, "task_keys", []) if key],
        enabled=bool(getattr(row, "enabled", True)),
        timeout_hours=int(getattr(row, "timeout_hours", 0) or 0),
        exit_after=bool(getattr(row, "exit_after", False)),
        wait_previous=bool(getattr(row, "wait_previous", False)),
        windows_trigger=True,
        windows_time=time_text,
        windows_task_name=str(getattr(row, "name", "") or ""),
        created_at=datetime.now().isoformat(timespec="seconds"),
    )


# --------------------------------------------------------------- 一次性计划
ONE_OFF_PLANS_PATH = CONFIG_DIR / "one_off_plans.json"
# 从模块注册表生成：新游戏模块只要声明 daily_entry() 就自动进入一次性计划。
GAME_DAILY_MODULES = {module.key: module.daily_entry() for module in REGISTRY.modules if module.daily_entry()}
GAME_LABELS = {module.key: module.profile.name for module in REGISTRY.modules}
WEEKDAY_LABELS = ("周一", "周二", "周三", "周四", "周五", "周六", "周日")


def parse_date_text(text: str) -> tuple[int, int, int]:
    try:
        value = datetime.strptime(str(text or "").strip(), "%Y-%m-%d")
    except ValueError as exc:
        raise ValueError("日期格式应为 YYYY-MM-DD。") from exc
    return value.year, value.month, value.day


def new_one_off_id() -> str:
    return "oneoff-" + time.strftime("%Y%m%d%H%M%S") + "-" + uuid.uuid4().hex[:6]


@dataclass
class OneOffPlan:
    """某一天临时接管一个游戏每日任务的一次性计划。"""

    id: str
    game: str
    date_text: str
    time_text: str
    task_key: str = ""
    wait_previous: bool = False
    created_at: str = ""
    updated_at: str = ""

    def __post_init__(self) -> None:
        self.game = str(self.game or "").strip()
        if self.game not in GAME_DAILY_MODULES:
            raise ValueError("未知的游戏。")
        # 一次性计划固定执行该游戏的每日模块，不跟随计划卡片变化。
        self.task_key = GAME_DAILY_MODULES[self.game]
        parse_date_text(self.date_text)
        _parse_time(self.time_text)

    @property
    def module_key(self) -> str:
        return GAME_DAILY_MODULES[self.game]

    @property
    def game_label(self) -> str:
        return GAME_LABELS[self.game]

    @property
    def name(self) -> str:
        return f"{self.game_label}一次性 {self.date_text[5:]} {self.time_text}"

    @property
    def weekday_text(self) -> str:
        try:
            return WEEKDAY_LABELS[datetime.strptime(self.date_text, "%Y-%m-%d").weekday()]
        except ValueError:
            return ""

    def applies_on(self, date_text: str) -> bool:
        return str(self.date_text) == str(date_text)

    def scheduled_at(self) -> datetime | None:
        try:
            year, month, day_value = parse_date_text(self.date_text)
            hour, minute = _parse_time(self.time_text)
            return datetime(year, month, day_value, hour, minute)
        except ValueError:
            return None

    def due(self, now: datetime, catch_up_minutes: int) -> bool:
        if not self.applies_on(now.date().isoformat()):
            return False
        scheduled = self.scheduled_at()
        if scheduled is None or now < scheduled:
            return False
        return (now - scheduled).total_seconds() <= max(1, int(catch_up_minutes)) * 60

    def to_dict(self) -> dict:
        return asdict(self)

    @classmethod
    def from_dict(cls, raw: dict) -> "OneOffPlan":
        _validate_row(raw, daily=False)
        return cls(
            id=raw["id"],
            game=str(raw.get("game") or "").strip(),
            date_text=str(raw.get("date_text") or "").strip(),
            time_text=str(raw.get("time_text") or "").strip(),
            task_key=str(raw.get("task_key") or "").strip(),
            wait_previous=bool(raw.get("wait_previous", False)),
            created_at=str(raw.get("created_at") or ""),
            updated_at=str(raw.get("updated_at") or ""),
        )


def occurrence_key(item, date_text: str) -> str:
    """一次触发的自然日身份，与逻辑日的任务防重标记分开。"""
    kind = "once" if isinstance(item, OneOffPlan) else "recurring"
    return f"{date_text}|{kind}|{item.id}|{item.time_text}"


def queue_expired(item, now: datetime, reset_hour: int) -> bool:
    from .weekly import week_key

    if isinstance(item, OneOffPlan) and not item.applies_on(now.date().isoformat()):
        return True
    scheduled = getattr(item, "_queued_for", None)
    if scheduled is None:
        return False
    offset = timedelta(hours=max(0, min(23, int(reset_hour))))
    return ((scheduled - offset).date() != (now - offset).date()
            or week_key(scheduled) != week_key(now))


def load_one_off_plans(*, strict: bool = False) -> list[OneOffPlan]:
    rows = _load_rows(ONE_OFF_PLANS_PATH, "one_off_plans", strict=strict)
    return sorted(rows, key=lambda row: (row.date_text, row.time_text, row.game))


def save_one_off_plans(items: list[OneOffPlan]) -> None:
    _save_rows(ONE_OFF_PLANS_PATH, "one_off_plans", items)


def upsert_one_off_plan(item: OneOffPlan) -> None:
    items = [row for row in load_one_off_plans(strict=True) if row.id != item.id]
    item.updated_at = datetime.now().isoformat(timespec="seconds")
    if not item.created_at:
        item.created_at = item.updated_at
    items.append(item)
    save_one_off_plans(items)


def delete_one_off_plan(one_off_id: str) -> None:
    save_one_off_plans([row for row in load_one_off_plans(strict=True) if row.id != one_off_id])


def one_off_games_on(date_text: str, one_offs: list[OneOffPlan] | None = None) -> set[str]:
    """Return the games taken over by one-off plans on one calendar day."""
    items = load_one_off_plans() if one_offs is None else one_offs
    return {item.game for item in items if item.applies_on(date_text)}


def strip_one_off_games(task_keys, games: set[str]) -> tuple[list[str], list[str]]:
    """Split keys into (kept, skipped) for games replaced by a one-off plan."""
    keys = list(task_keys or [])
    if not games:
        return normalize_plan_keys(keys), []
    kept: list[str] = []
    skipped: list[str] = []
    for key in keys:
        try:
            game = get_spec(str(key)).game
        except KeyError:
            game = ""
        if game in games:
            skipped.append(str(key))
        else:
            kept.append(str(key))
    return normalize_plan_keys(kept), normalize_plan_keys(skipped)

"""Local one-stop plans with an execution time and optional Windows trigger."""

from __future__ import annotations

import json
import time
import uuid
from dataclasses import asdict, dataclass, field
from datetime import datetime, timedelta
from .paths import CONFIG_DIR
from .scheduler import WEEKDAY_NAMES
from .tasks.registry import get_spec, group_task_keys, schedule_plan_name


PLANS_PATH = CONFIG_DIR / "schedule_plans.json"


def split_plan_lanes(task_keys) -> tuple[list[str], list[str]]:
    """Split plan cards into the cloud-game lane and the client lane.

    The relative order inside each lane is preserved.  Unknown keys stay on
    the client lane so a stale plan never silently loses cards.
    """
    cloud: list[str] = []
    client: list[str] = []
    for key in group_task_keys(task_keys):
        try:
            game = get_spec(key).game
        except KeyError:
            game = ""
        if game == "dna":
            cloud.append(key)
        else:
            client.append(key)
    return group_task_keys(cloud), group_task_keys(client)


def task_lane(task_key: str) -> str:
    """Return the fixed plan row for one task key."""
    try:
        game = get_spec(str(task_key or "")).game
    except KeyError:
        game = ""
    return "cloud" if game == "dna" else "client"


def normalize_plan_keys(task_keys) -> list[str]:
    """Store client-row cards first, then cloud-row cards."""
    cloud, client = split_plan_lanes(task_keys)
    return group_task_keys([*client, *cloud])


def _parse_time(text: str) -> tuple[int, int]:
    parts = str(text or "").strip().split(":")
    if len(parts) != 2 or len(parts[1]) != 2:
        raise ValueError("时间格式应为 HH:MM。")
    if not parts[0].isdigit() or not parts[1].isdigit():
        raise ValueError("时间格式应为 HH:MM。")
    hour, minute = int(parts[0]), int(parts[1])
    if not (0 <= hour < 24 and 0 <= minute < 60):
        raise ValueError("时间超出有效范围。")
    return hour, minute


@dataclass
class Plan:
    id: str
    name: str
    time_text: str
    repeat: str = "每天"
    days: list[int] = field(default_factory=list)
    task_keys: list[str] = field(default_factory=list)
    disabled_task_keys: list[str] = field(default_factory=list)
    enabled: bool = True
    timeout_hours: int = 0
    exit_after: bool = False
    wait_previous: bool = False
    windows_trigger: bool = False
    windows_time: str = ""
    windows_task_name: str = ""
    created_at: str = ""
    updated_at: str = ""

    def __post_init__(self) -> None:
        # Store client-row cards first, then cloud-row cards; within each row
        # cards of one game stay adjacent.
        self.task_keys = normalize_plan_keys(self.task_keys)

    @property
    def weekly(self) -> bool:
        return self.repeat == "每周"

    @property
    def repeat_text(self) -> str:
        if not self.weekly:
            return "每天"
        names = [WEEKDAY_NAMES[day] for day in sorted(set(self.days)) if 0 <= day < 7]
        return "每周 " + ("、".join(names) if names else "")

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

    def matches_day(self, moment: datetime) -> bool:
        return not self.weekly or moment.weekday() in set(self.days)

    def scheduled_today(self, moment: datetime) -> datetime | None:
        if not self.matches_day(moment):
            return None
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
        for offset in range(0, 8):
            day = now + timedelta(days=offset)
            if self.weekly and day.weekday() not in set(self.days):
                continue
            try:
                hour, minute = _parse_time(source_time)
            except ValueError:
                return None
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
        days = [int(day) for day in raw.get("days", []) if str(day).isdigit()]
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
            repeat="每周" if raw.get("repeat") == "每周" else "每天",
            days=days,
            task_keys=keys,
            disabled_task_keys=[key for key in disabled if key in keys],
            enabled=bool(raw.get("enabled", True)),
            timeout_hours=max(0, int(raw.get("timeout_hours", 0) or 0)),
            exit_after=bool(raw.get("exit_after", False)),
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


def load_plans() -> list[Plan]:
    try:
        raw = json.loads(PLANS_PATH.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []
    items = raw.get("plans") if isinstance(raw, dict) else raw
    if not isinstance(items, list):
        return []
    plans: list[Plan] = []
    for item in items:
        if not isinstance(item, dict):
            continue
        try:
            plans.append(Plan.from_dict(item))
        except (TypeError, ValueError):
            continue
    return plans


def save_plans(plans: list[Plan]) -> None:
    PLANS_PATH.parent.mkdir(parents=True, exist_ok=True)
    target = PLANS_PATH.with_suffix(".json.tmp")
    target.write_text(
        json.dumps(
            {"version": 1, "plans": [plan.to_dict() for plan in plans]},
            ensure_ascii=False,
            indent=2,
        )
        + "\n",
        encoding="utf-8",
    )
    target.replace(PLANS_PATH)


def upsert_plan(plan: Plan) -> None:
    plans = [item for item in load_plans() if item.id != plan.id]
    plan.updated_at = datetime.now().isoformat(timespec="seconds")
    if not plan.created_at:
        plan.created_at = plan.updated_at
    plans.append(plan)
    save_plans(plans)


def delete_plan(plan_id: str) -> None:
    save_plans([item for item in load_plans() if item.id != plan_id])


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
    repeat_text = str(getattr(row, "repeat_text", "") or "")
    weekly = repeat_text.startswith("每周")
    days = [index for index, name in enumerate(WEEKDAY_NAMES) if name in repeat_text]
    time_text = str(getattr(row, "time_text", "") or "")
    try:
        _parse_time(time_text)
    except ValueError:
        time_text = "09:00"
    return Plan(
        id="win-" + new_plan_id(),
        name=str(getattr(row, "name", "") or "迁移计划"),
        time_text=time_text,
        repeat="每周" if weekly else "每天",
        days=days if weekly else [],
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

"""Task catalogue used by the launcher UI and the scheduler.

The concrete task metadata now lives in ``garden_pilot.modules``.  This
module keeps the historical names and helpers so existing imports, task
keys and plan files continue to work.
"""

from __future__ import annotations

from ..games import default_game
from ..modules.registry import REGISTRY
from .spec import TaskSpec


DAILY_ENGINE_TASKS: tuple[TaskSpec, ...] = REGISTRY.engine_specs()
TASK_SPECS: tuple[TaskSpec, ...] = REGISTRY.task_specs()

SCHEDULE_MODULES_DAILY: tuple[tuple[str, str, str], ...] = REGISTRY.schedule_modules("每天")
SCHEDULE_MODULES_WEEKLY: tuple[tuple[str, str, str], ...] = REGISTRY.schedule_modules("每周")

# Modules that can be added to a schedule sequence; daily and weekly plans
# deliberately keep separate module lists.
SCHEDULE_MODULES: tuple[tuple[str, str, str], ...] = (
    *SCHEDULE_MODULES_DAILY,
    *SCHEDULE_MODULES_WEEKLY,
)

NTE_DAILY_KEYS = {
    "nte_routine",
    "nte_daily",
    "nte_coffee",
    "nte_store",
    "nte_cinema",
    "nte_anomaly_domain",
    "nte_pilgrimage",
    "nte_hunter",
    "nte_gift",
    "nte_city_delivery",
    "nte_volleyball",
    "nte_volleyball_energy",
}


def schedule_modules_for(repeat: str) -> tuple[tuple[str, str, str], ...]:
    return REGISTRY.schedule_modules("每周" if repeat == "每周" else "每天")


DEFAULT_TASKS: tuple[str, ...] = tuple(
    spec.key for spec in TASK_SPECS if spec.game == default_game().key
)


def specs_for(game: str) -> tuple[TaskSpec, ...]:
    return tuple(spec for spec in TASK_SPECS if spec.game == game)


def default_tasks_for(game: str) -> tuple[str, ...]:
    return tuple(spec.key for spec in specs_for(game))


def get_spec(key: str) -> TaskSpec:
    return REGISTRY.get_spec(key)


def task_names(keys) -> str:
    names = []
    for key in keys:
        try:
            names.append(get_spec(key).name)
        except KeyError:
            continue
    return "、".join(names)


def schedule_plan_name(task_keys) -> str:
    """Human-readable label for a scheduled task's keys."""
    keys = [key for key in task_keys if key]
    schedule_labels = {key: label for key, label, _description in SCHEDULE_MODULES}
    names: list[str] = []
    for key in keys:
        label = schedule_labels.get(key)
        if not label:
            try:
                label = get_spec(key).name
            except KeyError:
                continue
        if label not in names:
            names.append(label)
    return " → ".join(names)


def notification_task_label(task_keys) -> str:
    """Compact task label for notifications, without expanded sub-tasks."""
    keys = list(dict.fromkeys(str(key) for key in task_keys if key))
    labels: list[str] = []
    if "daily" in keys:
        labels.append("鸣潮每日")
    if "nte_routine" in keys:
        labels.append("异环每日")
    schedule_labels = {key: label for key, label, _description in SCHEDULE_MODULES}
    for key in keys:
        if key in ("daily", "nte_routine"):
            continue
        if "nte_routine" in keys and key in NTE_DAILY_KEYS:
            continue
        label = schedule_labels.get(key)
        if not label:
            try:
                label = get_spec(key).name
            except KeyError:
                continue
        if label not in labels:
            labels.append(label)
    return " → ".join(labels)


def report_task_label(task_keys) -> str:
    """Compact task label used by run reports and daily summaries.

    NTE daily runs queue the routine entry plus its configured extras such as
    羁遇赠礼.  Reports display the plan's single name instead of listing the
    expanded sub-tasks.
    """
    keys = [str(key) for key in task_keys if key]
    if not keys:
        return ""
    has_nte_daily = "nte_routine" in keys
    has_ww_daily = "daily" in keys
    labels: list[str] = []
    if has_ww_daily:
        labels.append("鸣潮每日")
    if has_nte_daily:
        labels.append("异环每日")
    schedule_labels = {key: label for key, label, _description in SCHEDULE_MODULES}
    for key in keys:
        if has_ww_daily and key == "daily":
            continue
        if has_nte_daily and key in NTE_DAILY_KEYS:
            continue
        label = schedule_labels.get(key)
        if not label:
            try:
                label = get_spec(key).name
            except KeyError:
                continue
        if label not in labels:
            labels.append(label)
    return "、".join(labels)


def group_by_game(task_keys) -> list[tuple[str, list[str]]]:
    """Split task keys into game groups while keeping the queue order."""
    order: list[str] = []
    groups: dict[str, list[str]] = {}
    for key in task_keys:
        try:
            game = get_spec(key).game
        except KeyError:
            continue
        if game not in groups:
            groups[game] = []
            order.append(game)
        groups[game].append(key)
    return [(game, groups[game]) for game in order]


def group_task_keys(task_keys) -> list[str]:
    """Return task keys with every game's cards kept next to each other.

    Games keep the order in which they first appear, and the relative order
    of cards inside one game is preserved.  Unknown keys stay in their own
    group so a stale plan never drops entries.
    """
    order: list[str] = []
    groups: dict[str, list[str]] = {}
    for key in task_keys:
        if not key:
            continue
        try:
            game = get_spec(key).game
        except KeyError:
            game = "\x00" + str(key)
        if game not in groups:
            groups[game] = []
            order.append(game)
        groups[game].append(key)
    return [key for game in order for key in groups[game]]


def build_task(
    key: str,
    *,
    templates=None,
    capture,
    game_input,
    ocr=None,
    on_log=None,
    on_status=None,
    on_frame=None,
):
    """Instantiate a task runner for *key* through its game module."""
    return REGISTRY.build_task(
        key,
        templates=templates,
        capture=capture,
        game_input=game_input,
        ocr=ocr,
        on_log=on_log,
        on_status=on_status,
        on_frame=on_frame,
    )

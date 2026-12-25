"""Task catalogue used by the launcher UI and the scheduler.

The concrete task metadata now lives in ``garden_pilot.modules``.  This
module keeps the historical names and helpers so existing imports, task
keys and plan files continue to work.
"""

from __future__ import annotations

from ..games import default_game
from ..modules.nte import NTE_DAILY_KEYS
from ..modules.registry import REGISTRY
from .spec import TaskSpec


DAILY_ENGINE_TASKS: tuple[TaskSpec, ...] = REGISTRY.engine_specs()
TASK_SPECS: tuple[TaskSpec, ...] = REGISTRY.task_specs()

# Modules that can be added to a plan; every plan runs once a day at its
# configured start time.
SCHEDULE_MODULES: tuple[tuple[str, str, str], ...] = REGISTRY.schedule_modules()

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


def _task_labels(task_keys) -> list[str]:
    """按模块声明折叠每日入口并生成任务标签列表。

    - 声明 ``hoists_daily_label()`` 的模块（鸣潮 / 异环）：每日入口在 keys 中时，
      每日标签按模块顺序排在最前，并把 ``daily_group_keys()`` 声明的子任务归并进去。
    - 其他每日入口（二重螺旋）：按卡片顺序显示 ``daily_label()``，并归并自己的子任务。
    - 其余 key 依次显示计划模块名或任务名，去重保序。
    """
    keys = [str(key) for key in task_keys if key]
    labels: list[str] = []
    absorbed: set[str] = set()
    entries: set[str] = set()
    for module in REGISTRY.modules:
        entry = module.daily_entry()
        if not entry or entry not in keys or not module.hoists_daily_label():
            continue
        label = module.daily_label()
        if label and label not in labels:
            labels.append(label)
        absorbed.update(module.daily_group_keys())
        entries.add(entry)
    schedule_labels = {key: label for key, label, _description in SCHEDULE_MODULES}
    for key in keys:
        if key in entries or key in absorbed:
            continue
        try:
            module = REGISTRY.get(get_spec(key).game)
        except KeyError:
            module = None
        if module is not None and module.daily_entry() == key and module.daily_label():
            label = module.daily_label()
            absorbed.update(module.daily_group_keys())
        else:
            label = schedule_labels.get(key)
            if not label:
                try:
                    label = get_spec(key).name
                except KeyError:
                    continue
        if label not in labels:
            labels.append(label)
    return labels


def notification_task_label(task_keys) -> str:
    """Compact task label for notifications, without expanded sub-tasks."""
    keys = list(dict.fromkeys(str(key) for key in task_keys if key))
    return " → ".join(_task_labels(keys))


def report_task_label(task_keys) -> str:
    """Compact task label used by run reports and daily summaries.

    NTE daily runs queue the routine entry plus its configured extras such as
    羁遇赠礼.  Reports display the plan's single name instead of listing the
    expanded sub-tasks.
    """
    return "、".join(_task_labels(task_keys))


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

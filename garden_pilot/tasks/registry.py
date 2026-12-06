"""Task catalogue used by the launcher UI and the scheduler."""

from __future__ import annotations

from dataclasses import dataclass

from ..games import default_game, get_game


@dataclass(frozen=True)
class TaskSpec:
    key: str
    name: str
    description: str
    badge: str
    group: str = "每日任务"
    requires_ocr: bool = True
    requires_foreground: bool = False
    game: str = "wuthering"


DAILY_ENGINE_TASKS: tuple[TaskSpec, ...] = (
    TaskSpec(
        key="daily",
        name="每日任务（完整流程）",
        description="登录、月卡、体力副本、日常奖励、邮件与角色循环。",
        badge="日常",
        requires_ocr=True,
        game="wuthering",
    ),
)


TASK_SPECS: tuple[TaskSpec, ...] = (
    TaskSpec(
        key="garden",
        name="自动周常乐园",
        description="自动完成周常乐园，领取每周积分奖励。",
        badge="周常",
        requires_ocr=False,
        requires_foreground=False,
        game="wuthering",
    ),
    TaskSpec(
        key="nte_routine",
        name="每日任务（完整流程）",
        description="自动登录后按配置执行异象、领取、一咖舍、商店、影院约会与羁遇赠礼。",
        badge="日常",
        group="每日任务",
        requires_ocr=True,
        requires_foreground=False,
        game="nte",
    ),
    TaskSpec(
        key="nte_fishing",
        name="自动钓鱼",
        description="自动从大世界进入粉爪大劫案→电话亭传送→地图追踪钓鱼点，跟随图标到点后抛竿、控条、结算与补饵。",
        badge="钓鱼",
        group="钓鱼",
        requires_ocr=False,
        requires_foreground=True,
        game="nte",
    ),
    TaskSpec(
        key="nte_volleyball",
        name="排球之星",
        description="自动从大世界进入周常联赛并传送球场，再按原版流程接发球、扣球；只运行自动周赛。",
        badge="闲趣",
        group="其他",
        requires_ocr=False,
        requires_foreground=True,
        game="nte",
    ),
    TaskSpec(
        key="nte_daily",
        name="每日领取",
        description="依次领取邮件、F1 活跃度奖励与 F2 环期任务奖励，再回到大世界。",
        badge="日常",
        group="每日任务",
        requires_ocr=False,
        requires_foreground=False,
        game="nte",
    ),
    TaskSpec(
        key="nte_coffee",
        name="一咖舍",
        description="F5 进入一咖舍，只领取累计收益，不补货、不优化商品、不购买。",
        badge="日常",
        group="每日任务",
        requires_ocr=False,
        requires_foreground=False,
        game="nte",
    ),
    TaskSpec(
        key="nte_store",
        name="商店购买",
        description="F4 进入常驻活动的九百九十九夜商店，买满异构单元。",
        badge="日常",
        group="每日任务",
        requires_ocr=False,
        requires_foreground=False,
        game="nte",
    ),
    TaskSpec(
        key="nte_cinema",
        name="影院约会",
        description="传送到影院、走到前台并邀请列表顶部的可选目标。",
        badge="日常",
        group="每日任务",
        requires_ocr=False,
        requires_foreground=False,
        game="nte",
    ),
    TaskSpec(
        key="nte_gift",
        name="羁遇赠礼",
        description="按赠礼档案扫描角色列表，给匹配到的角色赠送已配置的礼物。",
        badge="赠礼",
        group="赠礼",
        requires_ocr=True,
        requires_foreground=True,
        game="nte",
    ),
    TaskSpec(
        key="nte_anomaly_domain",
        name="异象界域",
        description="F1 副本选择类型与序号，传送、战斗并领取双倍/单倍奖励。",
        badge="体力",
        group="每日任务",
        requires_ocr=False,
        requires_foreground=False,
        game="nte",
    ),
    TaskSpec(
        key="nte_pilgrimage",
        name="异象巡礼",
        description="进入巡礼列表选择目标，传送后挑战并领取奖励。",
        badge="体力",
        group="每日任务",
        requires_ocr=False,
        requires_foreground=False,
        game="nte",
    ),
    TaskSpec(
        key="nte_hunter",
        name="异象追猎",
        description="F1 追猎页选择目标，传送后战斗并领取 BOSS 宝箱。",
        badge="体力",
        group="每日任务",
        requires_ocr=False,
        requires_foreground=False,
        game="nte",
    ),
)

SCHEDULE_TASKS: tuple[TaskSpec, ...] = (
    *DAILY_ENGINE_TASKS,
    *TASK_SPECS,
)


# The schedule page only offers the two daily plans.  A plan maps to the
# task key that the launcher already knows how to run; per-game settings
# are read from config at run time.
SCHEDULE_PLANS: tuple[TaskSpec, ...] = (
    TaskSpec(
        key="daily",
        name="鸣潮每日",
        description="执行鸣潮每日任务配置：登录、刷取体力与领取日常奖励。",
        badge="每日",
        group="计划任务",
        requires_ocr=True,
        requires_foreground=False,
        game="wuthering",
    ),
    TaskSpec(
        key="nte_routine",
        name="异环每日",
        description="执行异环每日任务配置：日常目标及每日后附加任务。",
        badge="每日",
        group="计划任务",
        requires_ocr=False,
        requires_foreground=False,
        game="nte",
    ),
)

SCHEDULE_MODULES_DAILY: tuple[tuple[str, str, str], ...] = (
    ("daily", "鸣潮每日", "鸣潮每日：登录、月卡、体力副本与日常领奖。"),
    ("nte_routine", "异环每日", "异环每日：自动登录后执行异象、领取、咖舍、商店等配置。"),
)

SCHEDULE_MODULES_WEEKLY: tuple[tuple[str, str, str], ...] = (
    ("garden", "鸣潮周常乐园", "鸣潮周常乐园：自动完成周常乐园并领取每周积分奖励。"),
    ("nte_volleyball", "排球之星", "异环排球之星：接发球、扣球与自动周赛。"),
    ("nte_fishing", "自动钓鱼", "异环自动钓鱼：抛竿、控条、收杆与补饵。"),
)

# Modules that can be added to a schedule sequence; daily and weekly plans
# deliberately keep separate module lists.
SCHEDULE_MODULES: tuple[tuple[str, str, str], ...] = (
    *SCHEDULE_MODULES_DAILY,
    *SCHEDULE_MODULES_WEEKLY,
)


def schedule_modules_for(repeat: str) -> tuple[tuple[str, str, str], ...]:
    return SCHEDULE_MODULES_WEEKLY if repeat == "每周" else SCHEDULE_MODULES_DAILY

DEFAULT_TASKS: tuple[str, ...] = tuple(
    spec.key for spec in TASK_SPECS if spec.game == default_game().key
)


def specs_for(game: str) -> tuple[TaskSpec, ...]:
    return tuple(spec for spec in TASK_SPECS if spec.game == game)


def default_tasks_for(game: str) -> tuple[str, ...]:
    return tuple(spec.key for spec in specs_for(game))


def get_spec(key: str) -> TaskSpec:
    for spec in SCHEDULE_TASKS:
        if spec.key == key:
            return spec
    raise KeyError(f"unknown task: {key}")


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
    names: list[str] = []
    for key in keys:
        if key == "daily":
            label = "鸣潮每日"
        elif key == "nte_routine":
            label = "异环每日"
        else:
            try:
                label = get_spec(key).name
            except KeyError:
                continue
        if label not in names:
            names.append(label)
    return " → ".join(names)


def expand_schedule_keys(task_keys) -> list[str]:
    """Expand a daily plan into the keys that should run at schedule time.

    The NTE daily plan keeps its targets in config/nte.json, so only the
    routine entry plus the configured post-daily tasks need to be queued.
    """
    keys = [key for key in task_keys if key]
    if "nte_routine" not in keys:
        return keys
    try:
        from ..nte.settings import load_settings as load_nte_settings

        extras = list(load_nte_settings().extra_tasks)
    except Exception:
        extras = []
    for key in extras:
        if not key or key in keys:
            continue
        try:
            if get_spec(key).game != "nte":
                continue
        except KeyError:
            continue
        keys.append(key)
    return keys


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
    """Instantiate a task runner for *key*."""
    if key == "garden":
        from ..runner import GardenRunner

        return GardenRunner(
            templates,
            capture,
            game_input,
            ocr=ocr,
            on_log=on_log,
            on_status=on_status,
            on_frame=on_frame,
        )
    from ..nte.settings import load_settings
    from ..nte.tasks import (
        NteCinemaTask,
        NteCoffeeTask,
        NteDailyTask,
        NteFishingTask,
        NteGiftTask,
        NteAnomalyDomainTask,
        NteHunterTask,
        NtePilgrimageTask,
        NteRoutineTask,
        NteStoreTask,
        NteVolleyballTask,
    )

    nte_tasks = {
        "nte_fishing": NteFishingTask,
        "nte_daily": NteDailyTask,
        "nte_routine": NteRoutineTask,
        "nte_coffee": NteCoffeeTask,
        "nte_store": NteStoreTask,
        "nte_cinema": NteCinemaTask,
        "nte_gift": NteGiftTask,
        "nte_volleyball": NteVolleyballTask,
        "nte_anomaly_domain": NteAnomalyDomainTask,
        "nte_pilgrimage": NtePilgrimageTask,
        "nte_hunter": NteHunterTask,
    }
    task_class = nte_tasks.get(key)
    if task_class is None:
        raise KeyError(f"unknown task: {key}")
    return task_class(
        capture,
        game_input,
        ocr=ocr,
        templates=templates,
        settings=load_settings(),
        on_log=on_log,
        on_status=on_status,
        on_frame=on_frame,
    )

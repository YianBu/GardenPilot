"""蓝色星原（AP）· 用户可调参数（config/ap.json）。"""

from __future__ import annotations

from dataclasses import asdict, dataclass, field, fields
from pathlib import Path

from ..paths import CONFIG_DIR
from ..settings_io import SettingsError, read_object, save_object

SETTINGS_PATH = CONFIG_DIR / "ap.json"

# 每日任务入口展开的子任务 key（顺序即执行顺序）。
DAILY_TASK_KEYS: tuple[str, ...] = (
    "ap_home_daily",
    "ap_commission_daily",
    "ap_claim_daily",
    "ap_home_order",
)
DAILY_TASK_LABELS: dict[str, str] = {
    "ap_home_daily": "家园每日",
    "ap_commission_daily": "委托每日",
    "ap_claim_daily": "每日收菜",
    "ap_home_order": "一键家园订单",
}

# 每日入口的核心任务（由 ap_daily 上游一键日常执行）与附加任务
# （每日任务完成后按顺序作为独立任务运行，类似异环的附加任务）。
CORE_TASK_KEYS: tuple[str, ...] = ("ap_commission_daily",)
EXTRA_TASK_KEYS: tuple[str, ...] = (
    "ap_home_daily",
    "ap_claim_daily",
    "ap_home_order",
)
# 每日页执行流程顺序：核心委托在前，附加任务依次在后。
DAILY_RUN_ORDER: tuple[str, ...] = CORE_TASK_KEYS + EXTRA_TASK_KEYS

# 自动买种子：每日限购种子（与上游「自动买种子」任务配置键一致）。
SEED_KEYS: tuple[str, ...] = (
    "金麦种子",
    "新月薯种子",
    "丰盈玉米种子",
    "脆心红萝种子",
    "红茄种子",
    "糖心包菜种子",
    "狼椒种子",
    "水灵瓜种子",
    "金沙南瓜种子",
    "派派种子",
    "月麻种子",
    "云棉种子",
)

# 上游把每日委托分为四类（基础材料 / 首领挑战 / 武备获取 / 活动），
# 每日页按异环风格拆成互斥的目标复选框；分类与副本名与上游保持一致。
COMMISSION_GROUPS: tuple[tuple[str, str, tuple[str, ...]], ...] = (
    ("daily_material", "基础材料", ("银光闪闪", "结晶萃取", "千锤百炼")),
    (
        "daily_boss",
        "首领挑战",
        (
            "无惧之战砧",
            "凋零的挽歌",
            "温和的雷鸣",
            "深巢梦魇",
            "林间幻梦",
            "吞噬之渊",
            "焚灼之域",
        ),
    ),
    (
        "daily_equipment",
        "武备获取",
        (
            "苍雷之卫",
            "烈炎之佑",
            "常青之庇",
            "湍流之守",
            "丘薮之陲",
            "长风之护",
            "厚岩之盾",
            "严寒之屏",
            "日月之捍",
            "急炽之御",
        ),
    ),
    ("event", "活动委托", ("祖灵战歌",)),
)
COMMISSION_GROUP_LABELS: dict[str, str] = {
    key: label for key, label, _stages in COMMISSION_GROUPS
}
COMMISSION_TARGETS: tuple[str, ...] = tuple(
    stage for _key, _label, stages in COMMISSION_GROUPS for stage in stages
)


def commission_group(target: str) -> tuple[str, tuple[str, ...]]:
    """Return ``(分类 key, 该分类副本名)`` for a saved commission target."""
    for key, _label, stages in COMMISSION_GROUPS:
        if target in stages:
            return key, stages
    return COMMISSION_GROUPS[0][0], COMMISSION_GROUPS[0][2]


DEFAULT_HOME_CROP_RATIOS: dict[str, int] = {
    "金麦": 9, "红茄": 6, "派派": 6, "新月薯": 6, "丰盈玉米": 3, "狼椒": 3, "糖心包菜": 1,
}


@dataclass
class ApSettings:
    """蓝色星原每日任务与家园模块设置。"""

    daily_tasks: list[str] = field(default_factory=lambda: list(CORE_TASK_KEYS))
    exit_after_task: bool = True
    extra_tasks: list[str] = field(default_factory=lambda: list(EXTRA_TASK_KEYS))
    home_auto_buy_seeds: bool = False
    home_seeds: list[str] = field(default_factory=list)
    home_seed_threshold: int = 0
    home_auto_add_seeds: bool = False
    home_adjust_farm: bool = False
    home_crop_ratios: dict[str, int] = field(default_factory=lambda: dict(DEFAULT_HOME_CROP_RATIOS))
    home_shiny_treasure: bool = False
    commission_target: str = "银光闪闪"
    commission_in_game_auto: bool = False
    order_submit_normal: bool = False
    order_use_kiln: bool = False
    order_auto_craft: bool = True


def _as_bool(value: object, default: bool) -> bool:
    if isinstance(value, bool):
        return value
    if isinstance(value, (int, float)):
        return bool(value)
    if isinstance(value, str):
        text = value.strip().lower()
        if text in ("1", "true", "yes", "on"):
            return True
        if text in ("0", "false", "no", "off", ""):
            return False
    return default


def load_settings(path: Path | None = None, *, create_missing: bool = True, strict: bool = False) -> ApSettings:
    """Read config/ap.json, creating it with defaults on first run."""
    target = Path(path) if path else SETTINGS_PATH
    defaults = ApSettings()
    raw = read_object(target, strict=strict, defaults=vars(defaults))
    if raw is None:
        if create_missing:
            try:
                save_settings(defaults, target)
            except OSError:
                if strict:
                    raise
        return defaults
    if not raw:
        return defaults
    if strict and "daily_tasks" not in raw:
        raise SettingsError(f"{target.name} 缺少每日任务选择。")
    if strict and "ap_commission_daily" in raw.get("daily_tasks", []) and raw.get("commission_target") not in COMMISSION_TARGETS:
        raise SettingsError(f"{target.name} 委托目标缺失或失效。")
    values: dict = {}
    for item in fields(ApSettings):
        if item.name not in raw:
            continue
        default = getattr(defaults, item.name)
        value = raw[item.name]
        if isinstance(default, bool):
            values[item.name] = _as_bool(value, default)
        elif isinstance(default, list):
            if isinstance(value, list):
                values[item.name] = [str(entry) for entry in value]
        elif isinstance(default, str):
            if isinstance(value, str):
                values[item.name] = value
    # 仅保留已知任务 key 与种子名，顺序固定。
    # 旧版配置只有一个 daily_tasks 列表容纳全部子任务，读取时拆成
    # daily_tasks（核心委托）与 extra_tasks（每日任务后的附加任务）。
    if "daily_tasks" in raw:
        old_set = set(values.get("daily_tasks", []))
        if "extra_tasks" in raw:
            values["extra_tasks"] = [
                key
                for key in EXTRA_TASK_KEYS
                if key in set(values.get("extra_tasks", []))
            ]
        else:
            values["extra_tasks"] = [
                key for key in EXTRA_TASK_KEYS if key in old_set
            ]
        values["daily_tasks"] = [key for key in CORE_TASK_KEYS if key in old_set]
    elif "extra_tasks" in raw:
        values["extra_tasks"] = [
            key
            for key in EXTRA_TASK_KEYS
            if key in set(values.get("extra_tasks", []))
        ]
    if "home_seed_threshold" in raw:
        limit = raw["home_seed_threshold"]
        if type(limit) is int and 0 <= limit <= 99999:
            values["home_seed_threshold"] = limit
        elif strict:
            raise SettingsError("种子库存门槛应为 0 到 99999 之间的整数。")
        else:
            values["home_auto_buy_seeds"] = False
    if "home_crop_ratios" in raw:
        ratios = raw["home_crop_ratios"]
        allowed = {seed.removesuffix("种子") for seed in SEED_KEYS}
        if isinstance(ratios, dict) and all(
            key in allowed and type(n) is int and 0 <= n <= 99999 for key, n in ratios.items()
        ):
            values["home_crop_ratios"] = {key: n for key, n in ratios.items() if n}
        elif strict:
            raise SettingsError("耕作小屋的产物或比例无效。")
        else:
            values["home_adjust_farm"] = False
    seeds = values.get("home_seeds")
    if seeds is not None:
        values["home_seeds"] = [name for name in SEED_KEYS if name in set(seeds)]
    if "commission_target" in raw and values.get("commission_target") not in COMMISSION_TARGETS:
        # 显式配置的关卡失效时禁止回落到另一关消耗体力。
        values["commission_target"] = ""
    return ApSettings(**values)


def daily_actions(selected) -> list[str]:
    enabled = set(selected)
    keys = ["ap_daily"] if "ap_commission_daily" in enabled else []
    keys.extend(key for key in EXTRA_TASK_KEYS if key in enabled)
    return keys


def save_settings(settings: ApSettings, path: Path | None = None) -> Path:
    target = Path(path) if path else SETTINGS_PATH
    save_object(target, asdict(settings), defaults=vars(ApSettings()))
    return target

"""蓝色星原（AP）· 用户可调参数（config/ap.json）。"""

from __future__ import annotations

from dataclasses import asdict, dataclass, field, fields
from datetime import date, datetime, timedelta
from pathlib import Path

from ..paths import CONFIG_DIR
from ..settings_io import SettingsError, read_object, save_object
from .engine.data.home_orders import FOOD_PRIORITIES, SALE_PRICES, TERMINAL_RECIPES, output_ids
from .engine.data.home_recipe_ids import RECIPE_IDS
from .engine.data.home_seeds import DEFAULT_CROP_RATIOS, SHOP_SEEDS

SETTINGS_PATH = CONFIG_DIR / "ap.json"

# 与上游家园配置一致的数量/时间范围（settings 不依赖引擎 home 模块）。
MAX_HOME_QUANTITY = 99999
MINUTES_PER_DAY = 24 * 60

# 每日任务入口展开的子任务 key（顺序即执行顺序）。
DAILY_TASK_KEYS: tuple[str, ...] = (
    "ap_home_daily",
    "ap_commission_daily",
    "ap_claim_daily",
    "ap_home_production",
)
DAILY_TASK_LABELS: dict[str, str] = {
    "ap_home_daily": "家园每日",
    "ap_commission_daily": "委托每日",
    "ap_claim_daily": "每日收菜",
    "ap_home_production": "制作出售",
}

# 每日入口的核心任务（由 ap_daily 上游一键日常执行）与附加任务
# （每日任务完成后按顺序作为独立任务运行，类似异环的附加任务）。
CORE_TASK_KEYS: tuple[str, ...] = ("ap_commission_daily",)
EXTRA_TASK_KEYS: tuple[str, ...] = (
    "ap_home_daily",
    "ap_claim_daily",
    "ap_home_production",
)
# 每日页执行流程顺序：核心委托在前，附加任务依次在后。
DAILY_RUN_ORDER: tuple[str, ...] = CORE_TASK_KEYS + EXTRA_TASK_KEYS
# 旧版「一键家园订单」并入家园每日与制作出售，读取旧配置时迁移。
LEGACY_TASK_ALIASES: dict[str, str] = {"ap_home_order": "ap_home_production"}

# 种子与作物（与上游 SHOP_SEEDS / DEFAULT_CROP_RATIOS 一致）。
SEED_KEYS: tuple[str, ...] = tuple(SHOP_SEEDS)
SEED_PRODUCT_NAMES: dict[str, str] = {name.removesuffix("种子"): name for name in SEED_KEYS}
DEFAULT_HOME_CROP_RATIOS: dict[str, int] = dict(DEFAULT_CROP_RATIOS)
CROP_KEYS: tuple[str, ...] = tuple(DEFAULT_CROP_RATIOS)
DEFAULT_SEED_LIMIT = 1000


def _high_priority_recipe(name: str) -> int:
    return next(
        key
        for key, priority in FOOD_PRIORITIES.items()
        if priority == "high" and TERMINAL_RECIPES[key].recipe_id == RECIPE_IDS[name]
    )


# 上游默认制作/出售清单：暖洋洋炖菜、金麦腿扒千层（各选优先高品质食材）。
DEFAULT_CRAFT_ITEMS: tuple[int, ...] = tuple(
    _high_priority_recipe(name) for name in ("warming_stew", "wheat_and_thigh_layers")
)
DEFAULT_SALE_ITEMS: tuple[int, ...] = tuple(
    key for item in DEFAULT_CRAFT_ITEMS for key in output_ids(item)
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

# 委托难度：普通委托（不含活动）进本前在详情面板选择；0 表示不指定（保持游戏内当前）。
DIFFICULTY_LABELS: tuple[str, ...] = ("I", "II", "III", "IV", "V", "VI")
MAX_DIFFICULTY = len(DIFFICULTY_LABELS)
# 武备获取只有 5 档（I~V），基础材料与首领挑战为 6 档。
COMMISSION_DIFFICULTY_MAX: dict[str, int] = {
    "daily_material": 6,
    "daily_boss": 6,
    "daily_equipment": 5,
}


def difficulty_label(level: int) -> str:
    if 1 <= level <= MAX_DIFFICULTY:
        return DIFFICULTY_LABELS[level - 1]
    return str(level)

# 首领挑战可按顺序轮换的关卡（顺序由用户在每日页勾选并上移/下移）。
BOSS_COMMISSION_GROUP = "daily_boss"
BOSS_COMMISSION_STAGES: tuple[str, ...] = next(
    stages for key, _label, stages in COMMISSION_GROUPS if key == BOSS_COMMISSION_GROUP
)


def normalize_boss_order(value: object) -> list[str]:
    """只保留首领挑战关卡，去重并保持给定顺序。"""
    if not isinstance(value, (list, tuple)):
        return []
    order: list[str] = []
    for item in value:
        name = str(item)
        if name in BOSS_COMMISSION_STAGES and name not in order:
            order.append(name)
    return order


def commission_group(target: str) -> tuple[str, tuple[str, ...]]:
    """Return ``(分类 key, 该分类副本名)`` for a saved commission target."""
    for key, _label, stages in COMMISSION_GROUPS:
        if target in stages:
            return key, stages
    return COMMISSION_GROUPS[0][0], COMMISSION_GROUPS[0][2]


# 周常：往厄残影（三个副本 + I~VI 难度）与星协集会·危机讨伐。
# 两者是独立任务，暂不接入每日流程；运行入口在「周常任务」页。
WANGE_STAGES: tuple[str, ...] = ("暗焰兽", "双翼之舞", "灾陨者")
CRISIS_PERMANENT_BOSSES: tuple[str, ...] = (
    "白费了阳光",
    "别惊扰太多",
    "拿蝶练手",
    "别怪我没拦着",
    "外围清扫",
    "顺便采点草",
    "太烫了，但我想吃",
    "暗焰兽太坏了",
    "卷土重来",
    "……本来想捡海草",
)
# 蓝石限时本：列表最上面两个（带倒计时/惊喜标记），默认各打一次；
# 两个本的领取倍率按周交替（本周 3+2，下周 2+3，周一 05:00 换周），
# 合计每周 5 枚蓝石。
CRISIS_LIMITED_DEFAULT_NAMES: tuple[str, str] = ("拿它们热身", "已确认目标")
CRISIS_LIMITED_BASELINE_WEEK: date = date(2026, 12, 28)
CRISIS_LIMITED_MULTIPLIERS: tuple[int, int] = (3, 2)


def logical_week_start(moment: datetime | None = None) -> date:
    """与 garden_pilot.weekly 一致：周一 05:00 换周。"""
    day = ((moment or datetime.now()) - timedelta(hours=5)).date()
    return day - timedelta(days=day.weekday())


def crisis_limited_multipliers(moment: datetime | None = None) -> tuple[int, int]:
    """两个蓝石限时本当周的领取倍率：基准周（2026-12-28 当周）3+2，隔周 2+3。"""
    weeks = (logical_week_start(moment) - CRISIS_LIMITED_BASELINE_WEEK).days // 7
    return (3, 2) if weeks % 2 == 0 else (2, 3)


def _resolve_task_key(key: str) -> str:
    return LEGACY_TASK_ALIASES.get(key, key)


@dataclass
class ApSettings:
    """蓝色星原每日任务与家园模块设置。"""

    daily_tasks: list[str] = field(default_factory=lambda: list(CORE_TASK_KEYS))
    exit_after_task: bool = True
    extra_tasks: list[str] = field(default_factory=lambda: list(EXTRA_TASK_KEYS))
    # 家园每日（与上游 ok-ap 家园每日页对应）
    home_auto_buy_seeds: bool = False
    # 种子名 -> 库存上限（小屋 + 背包合计低于上限才买满当日余量，0 不买）。
    home_seed_limits: dict[str, int] = field(
        default_factory=lambda: {name: DEFAULT_SEED_LIMIT for name in SEED_KEYS}
    )
    home_adjust_farm: bool = False
    home_crop_ratios: dict[str, int] = field(default_factory=lambda: dict(DEFAULT_HOME_CROP_RATIOS))
    home_orders: bool = False
    order_submit_normal: bool = False
    order_refresh_insufficient: bool = False
    order_use_kiln: bool = False
    home_craft: bool = False
    # 制作清单：物品 id（字符串）-> 预留份数，字典顺序即制作顺序。
    home_craft_items: dict[str, int] = field(
        default_factory=lambda: {str(item): 0 for item in DEFAULT_CRAFT_ITEMS}
    )
    home_sell: bool = False
    # 出售清单：物品 id（字符串）列表，顺序即出售顺序。
    home_sale_items: list[str] = field(default_factory=lambda: [str(item) for item in DEFAULT_SALE_ITEMS])
    home_sell_increased_only: bool = True
    home_timed_collect_sell: bool = True
    home_sell_lead_minutes: int = 30
    commission_target: str = "银光闪闪"
    # 首领挑战按顺序轮换的关卡；非空且目标属于首领挑战时按此顺序轮流挑战，
    # 每打完一场退出换下一个，进度记录在 ap_boss_rotation.json。
    commission_boss_order: list[str] = field(default_factory=list)
    # 委托难度：0 不指定，1~6 对应罗马数字 I~VI（武备获取最高 V）。
    commission_difficulty: int = 0
    # 周常 · 往厄残影：选中的副本、难度（0 不指定，1~6 对应 I~VI）与测试选项。
    weekly_wange_target: str = "暗焰兽"
    weekly_wange_difficulty: int = 0
    # 测试选项：打完在奖励界面选择「不领取结算」，不消耗体力/次数（默认关闭）。
    weekly_wange_test_no_claim: bool = False
    # 周常 · 危机讨伐：常驻目标与两个蓝石限时本名称（留空跳过）。
    weekly_crisis_target: str = "白费了阳光"
    weekly_crisis_limited_first: str = "拿它们热身"
    weekly_crisis_limited_second: str = "已确认目标"
    # 测试选项：打完在奖励界面选择「不领取结算」，不消耗蓝石/晶钥石（默认关闭）。
    weekly_crisis_test_no_claim: bool = False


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


def _valid_quantity(value: object) -> bool:
    return type(value) is int and 0 <= value <= MAX_HOME_QUANTITY


def _normalize_seed_limits(value: object) -> dict[str, int] | None:
    if not isinstance(value, dict):
        return None
    limits: dict[str, int] = {}
    for name in SEED_KEYS:
        raw_value = value.get(name, 0)
        if not _valid_quantity(raw_value):
            return None
        limits[name] = raw_value
    return limits


def _normalize_craft_items(value: object) -> dict[str, int] | None:
    if not isinstance(value, dict):
        return None
    items: dict[str, int] = {}
    for raw_key, reserve in value.items():
        try:
            item = int(str(raw_key))
        except ValueError:
            return None
        if item not in TERMINAL_RECIPES or str(item) in items or not _valid_quantity(reserve):
            return None
        items[str(item)] = reserve
    if len(items) != len(value):
        return None
    return items


def _normalize_sale_items(value: object) -> list[str] | None:
    if not isinstance(value, list):
        return None
    items: list[str] = []
    for raw_key in value:
        if isinstance(raw_key, bool):
            return None
        if isinstance(raw_key, int):
            text = str(raw_key)
        elif isinstance(raw_key, str):
            text = raw_key.strip()
        else:
            return None
        try:
            item = int(text)
        except ValueError:
            return None
        if item not in SALE_PRICES or str(item) in items:
            return None
        items.append(str(item))
    return items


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
        elif isinstance(default, dict):
            if isinstance(value, dict):
                values[item.name] = dict(value)
        elif type(default) is int:
            if type(value) is int:
                values[item.name] = value
        elif isinstance(default, str):
            if isinstance(value, str):
                values[item.name] = value
    # 仅保留已知任务 key；顺序固定。旧版配置只有一个 daily_tasks 列表容纳全部子任务，
    # 以及已合并的「一键家园订单」key，读取时统一迁移。
    raw_extra = set()
    raw_daily = set()
    if "daily_tasks" in raw and isinstance(raw.get("daily_tasks"), list):
        raw_daily = {str(entry) for entry in raw["daily_tasks"]}
    if "extra_tasks" in raw and isinstance(raw.get("extra_tasks"), list):
        raw_extra = {str(entry) for entry in raw["extra_tasks"]}
    if "daily_tasks" in raw:
        if "extra_tasks" in raw:
            selected = {_resolve_task_key(key) for key in raw_extra}
            values["extra_tasks"] = [key for key in EXTRA_TASK_KEYS if key in selected]
        else:
            selected = {_resolve_task_key(key) for key in raw_daily}
            values["extra_tasks"] = [key for key in EXTRA_TASK_KEYS if key in selected]
        core = {_resolve_task_key(key) for key in raw_daily}
        values["daily_tasks"] = [key for key in CORE_TASK_KEYS if key in core]
    elif "extra_tasks" in raw:
        selected = {_resolve_task_key(key) for key in raw_extra}
        values["extra_tasks"] = [key for key in EXTRA_TASK_KEYS if key in selected]
    legacy_order_scheduled = "ap_home_order" in raw_extra or "ap_home_order" in raw_daily

    # 家园 · 种子库存上限：旧版 home_seeds 勾选 + home_seed_threshold 迁移为逐种子上限。
    if "home_seed_limits" in raw:
        limits = _normalize_seed_limits(values.get("home_seed_limits"))
        if limits is None:
            if strict:
                raise SettingsError("种子库存上限应为 0 到 99999 之间的整数。")
            values.pop("home_seed_limits", None)
            values["home_auto_buy_seeds"] = False
        else:
            values["home_seed_limits"] = limits
    elif any(key in raw for key in ("home_seeds", "home_seed_threshold", "home_auto_buy_seeds")):
        old_seeds = raw.get("home_seeds")
        selected = set(old_seeds) if isinstance(old_seeds, list) else set()
        threshold = raw.get("home_seed_threshold", 0)
        limit = threshold if _valid_quantity(threshold) and threshold > 0 else DEFAULT_SEED_LIMIT
        values["home_seed_limits"] = {
            name: (limit if name in selected else 0) for name in SEED_KEYS
        }
    if "home_adjust_farm" not in raw and _as_bool(raw.get("home_auto_add_seeds"), False):
        values["home_adjust_farm"] = True
    if "home_crop_ratios" in raw:
        ratios = values.get("home_crop_ratios")
        allowed = set(CROP_KEYS)
        if isinstance(ratios, dict) and all(
            key in allowed and _valid_quantity(n) for key, n in ratios.items()
        ):
            merged = {name: 0 for name in CROP_KEYS}
            merged.update({key: n for key, n in ratios.items() if n})
            values["home_crop_ratios"] = merged
        elif strict:
            raise SettingsError("耕作小屋的产物或比例无效。")
        else:
            values["home_crop_ratios"] = dict(DEFAULT_HOME_CROP_RATIOS)
            values["home_adjust_farm"] = False
    # 家园 · 订单与制作/出售（旧版 order_* / 一键家园订单 迁移）。
    if "home_orders" not in raw:
        values["home_orders"] = bool(
            legacy_order_scheduled
            or values.get("order_submit_normal", False)
            or values.get("order_use_kiln", False)
        )
    if "home_craft" not in raw:
        if "order_auto_craft" in raw:
            values["home_craft"] = _as_bool(raw.get("order_auto_craft"), True)
        elif legacy_order_scheduled:
            values["home_craft"] = True
    if "home_craft_items" in raw:
        items = _normalize_craft_items(values.get("home_craft_items"))
        if items is None:
            if strict:
                raise SettingsError("制作清单包含无效物品或预留份数。")
            values["home_craft_items"] = {str(item): 0 for item in DEFAULT_CRAFT_ITEMS}
            values["home_craft"] = False
        else:
            values["home_craft_items"] = items
    if "home_sale_items" in raw:
        items = _normalize_sale_items(values.get("home_sale_items"))
        if items is None:
            if strict:
                raise SettingsError("出售清单包含无效物品。")
            values["home_sale_items"] = [str(item) for item in DEFAULT_SALE_ITEMS]
            values["home_sell"] = False
        else:
            values["home_sale_items"] = items
    if "home_sell_lead_minutes" in raw:
        minutes = values.get("home_sell_lead_minutes")
        if not (type(minutes) is int and 1 <= minutes <= MINUTES_PER_DAY):
            if strict:
                raise SettingsError("提前出售分钟数应为 1 到 1440 之间的整数。")
            values["home_sell_lead_minutes"] = 30
    if "commission_difficulty" in raw:
        level = raw["commission_difficulty"]
        if type(level) is int and 0 <= level <= MAX_DIFFICULTY:
            values["commission_difficulty"] = level
        elif strict:
            raise SettingsError("委托难度应为 0 到 6 之间的整数。")
        else:
            values["commission_difficulty"] = 0
    if "commission_target" in raw and values.get("commission_target") not in COMMISSION_TARGETS:
        # 显式配置的关卡失效时禁止回落到另一关消耗体力。
        values["commission_target"] = ""
    if "weekly_wange_difficulty" in raw:
        level = raw["weekly_wange_difficulty"]
        if type(level) is int and 0 <= level <= MAX_DIFFICULTY:
            values["weekly_wange_difficulty"] = level
        elif strict:
            raise SettingsError("往厄残影难度应为 0 到 6 之间的整数。")
        else:
            values["weekly_wange_difficulty"] = 0
    if "weekly_wange_target" in raw and values.get("weekly_wange_target") not in WANGE_STAGES:
        # 与委托目标一致：失效的副本不静默回落到其它副本消耗体力/次数。
        values["weekly_wange_target"] = ""
    if "weekly_crisis_target" in raw and values.get("weekly_crisis_target") not in CRISIS_PERMANENT_BOSSES:
        values["weekly_crisis_target"] = ""
    for key in ("weekly_crisis_limited_first", "weekly_crisis_limited_second"):
        if key in raw:
            values[key] = str(values.get(key) or "").strip()[:40]
    if "commission_boss_order" in raw:
        values["commission_boss_order"] = normalize_boss_order(
            values.get("commission_boss_order")
        )
    if values.get("commission_target") in BOSS_COMMISSION_STAGES:
        if "commission_boss_order" not in raw:
            # 旧配置只选了一个首领关卡：迁成只有一个关卡的顺序。
            values["commission_boss_order"] = [values["commission_target"]]
        order = values.get("commission_boss_order") or []
        if order and values["commission_target"] not in order:
            values["commission_target"] = order[0]
    return ApSettings(**values)


def daily_actions(selected) -> list[str]:
    enabled = {_resolve_task_key(str(key)) for key in selected}
    keys = ["ap_daily"] if "ap_commission_daily" in enabled else []
    keys.extend(key for key in EXTRA_TASK_KEYS if key in enabled)
    return keys


def save_settings(settings: ApSettings, path: Path | None = None) -> Path:
    target = Path(path) if path else SETTINGS_PATH
    save_object(target, asdict(settings), defaults=vars(ApSettings()))
    return target

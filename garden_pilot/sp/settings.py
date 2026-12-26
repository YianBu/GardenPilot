"""白银之城（SP）· 用户可调参数（config/sp.json）。"""

from __future__ import annotations

import json
from dataclasses import asdict, dataclass, field, fields
from pathlib import Path

from ..paths import CONFIG_DIR

SETTINGS_PATH = CONFIG_DIR / "sp.json"

# 每日任务：体力刷本（历练）作为主任务优先执行，其余模块都是「每日任务后运行的附加任务」。
CORE_TASK_KEYS: tuple[str, ...] = ("sp_training",)
EXTRA_TASK_KEYS: tuple[str, ...] = (
    "sp_estate",
    "sp_mail",
    "sp_roam",
    "sp_detective",
)
# 全部每日子任务的执行顺序：历练第一位，其余按附加任务顺序。
DAILY_TASK_KEYS: tuple[str, ...] = CORE_TASK_KEYS + EXTRA_TASK_KEYS
DAILY_TASK_LABELS: dict[str, str] = {
    "sp_training": "历练",
    "sp_coffee": "咖啡工坊",
    "sp_estate": "城市地产",
    "sp_mail": "邮件",
    "sp_roam": "城中漫游/足迹",
    "sp_detective": "侦探行令",
}

TRAINING_OFF = "不刷"
TRAINING_TARGETS: tuple[str, ...] = (
    TRAINING_OFF,
    "日常筹备",
    "潜质探索",
    "行装整顿",
    "手法积累",
    "重案回顾",
)
TRAINING_DUNGEON_PLACEHOLDER = "请选择副本"
TRAINING_DUNGEONS: dict[str, tuple[str, ...]] = {
    "日常筹备": ("实战锻炼", "动机分析", "资金筹集"),
    "潜质探索": (
        "燃烧实验",
        "凝结实验",
        "电激实验",
        "重力实验",
        "辐射实验",
        "纯化实验",
        "腐化实验",
    ),
    "行装整顿": ("狼王的狩猎", "督察的管制", "乱党的骚动", "滚石的炮火"),
    "手法积累": (
        "英雄的道路",
        "护卫的刚韧",
        "凶手的执意",
        "亡者的谕示",
        "救星的援手",
        "证人的裁决",
    ),
    "重案回顾": ("永恒与瞬息",),
}
TRAINING_AUTO_RATE = "自动（按实时精力）"
COFFEE_AUTO_CLAIMS = "自动（剩余行程≥单笔消耗）"


@dataclass
class SpSettings:
    """白银之城一键日常（各功能模块）与咖啡工坊设置。"""

    # 每日主任务（体力刷本）：历练选中分类/副本时包含 sp_training。
    daily_tasks: list[str] = field(default_factory=list)
    # 每日任务后运行的附加任务：城市地产 / 邮件 / 城中漫游/足迹 / 侦探行令。
    exit_after_task: bool = True
    extra_tasks: list[str] = field(
        default_factory=lambda: ["sp_estate", "sp_mail", "sp_roam"]
    )
    auto_authorized: bool = True
    daily_timeout: int = 600
    # 历练（大模块）：选定副本后按实时精力自动消耗领奖
    training_target: str = TRAINING_OFF
    training_dungeons: dict[str, str] = field(default_factory=dict)
    # 按培养目标选副本（上游独立历练功能）：优先读游戏内「培养目标」列表选第一个可打的副本，
    # 没有可用目标时回退到所选分类与副本；不使用稳定剂。
    training_by_goal: bool = False
    training_goal_only: bool = False
    # 战斗方式（简化模式）
    combat_hold_attack: bool = True
    combat_parry: bool = False
    combat_dodge: bool = True
    # 咖啡工坊（每周一执行的周常任务）：自动领取直至剩余行程不足单笔消耗
    coffee_timeout: int = 1800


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


def _as_int(value: object, default: int, minimum: int, maximum: int) -> int:
    if isinstance(value, bool):
        return default
    try:
        number = int(value)
    except (TypeError, ValueError):
        return default
    return max(minimum, min(maximum, number))


def training_dungeon_valid(settings: SpSettings) -> bool:
    target = settings.training_target
    if target not in TRAINING_DUNGEONS:
        return False
    dungeon = str((settings.training_dungeons or {}).get(target, "") or "")
    return dungeon in TRAINING_DUNGEONS[target]


def load_settings(path: Path | None = None, *, create_missing: bool = True) -> SpSettings:
    """Read config/sp.json, creating it with defaults on first run."""
    target = Path(path) if path else SETTINGS_PATH
    defaults = SpSettings()
    if not target.exists():
        if not create_missing:
            return defaults
        try:
            save_settings(defaults, target)
        except OSError:
            pass
        return defaults
    try:
        raw = json.loads(target.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return defaults
    if not isinstance(raw, dict):
        return defaults
    values: dict = {}
    for item in fields(SpSettings):
        if item.name not in raw:
            continue
        default = getattr(defaults, item.name)
        value = raw[item.name]
        if isinstance(default, bool):
            values[item.name] = _as_bool(value, default)
        elif isinstance(default, int):
            bounds = {
                "daily_timeout": (60, 3600),
                "coffee_timeout": (30, 7200),
            }.get(item.name, (0, 10**6))
            values[item.name] = _as_int(value, default, *bounds)
        elif isinstance(default, list):
            if isinstance(value, list):
                values[item.name] = [str(entry) for entry in value]
        elif isinstance(default, dict):
            if isinstance(value, dict):
                values[item.name] = {
                    str(key): str(entry) for key, entry in value.items()
                }
        elif isinstance(default, str):
            if isinstance(value, str):
                values[item.name] = value
    # 旧版配置只有一个 daily_tasks 列表容纳全部模块，读取时拆成
    # daily_tasks（主任务历练）与 extra_tasks（每日任务后运行的附加任务）。
    old_tasks = values.get("daily_tasks")
    if old_tasks is not None:
        wanted = set(old_tasks)
        values["daily_tasks"] = [key for key in CORE_TASK_KEYS if key in wanted]
        chosen = set(values["extra_tasks"]) if "extra_tasks" in values else wanted
        values["extra_tasks"] = [key for key in EXTRA_TASK_KEYS if key in chosen]
    elif "extra_tasks" in values:
        chosen = set(values["extra_tasks"])
        values["extra_tasks"] = [key for key in EXTRA_TASK_KEYS if key in chosen]
    if values.get("training_target") not in TRAINING_TARGETS:
        values["training_target"] = TRAINING_OFF
    dungeons = values.get("training_dungeons")
    if dungeons is not None:
        cleaned: dict[str, str] = {}
        for category, options in TRAINING_DUNGEONS.items():
            chosen = dungeons.get(category, "")
            if chosen in options:
                cleaned[category] = chosen
        values["training_dungeons"] = cleaned
    return SpSettings(**values)


def daily_actions(selected) -> list[str]:
    enabled = set(selected)
    keys = ["sp_daily"] if "sp_training" in enabled else []
    keys.extend(key for key in EXTRA_TASK_KEYS if key in enabled)
    from ..weekly import weekly_due

    if weekly_due("sp_coffee"):
        keys.append("sp_coffee")
    return keys


def save_settings(settings: SpSettings, path: Path | None = None) -> Path:
    target = Path(path) if path else SETTINGS_PATH
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(
        json.dumps(asdict(settings), ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    return target

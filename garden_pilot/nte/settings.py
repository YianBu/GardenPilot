"""异环（NTE）· 用户可调参数。"""

from __future__ import annotations

import json
from dataclasses import asdict, dataclass, field, fields
from pathlib import Path

from ..paths import CONFIG_DIR
from ..settings_io import read_object, save_object, SettingsError
from .assets import nte_asset

SETTINGS_PATH = CONFIG_DIR / "nte.json"

# Fallback labels for the built-in weekly boss templates.  The runtime reads
# the asset folder when it exists so new targets only need the PNG and
# boss_names.json entry to show up in the dropdown.
PILGRIMAGE_FALLBACK_TARGETS = (
    ("永不谢幕的阿拉克涅", "Dress Sleeves of Vanity"),
    ("讨债人", "Eternal Memory"),
    ("墨菲克斯", "Good Boy Stamp"),
    ("贵腐巢母", "Hollowflower Seeds"),
    ("审判官", "Smoldering Branch"),
)
DEFAULT_PILGRIMAGE_TARGET = PILGRIMAGE_FALLBACK_TARGETS[0][1]

# 异象追猎目标（世界 BOSS）素材键与旧版中文名的对应关系。
HUNTER_FALLBACK_TARGETS = (
    ("黑之书", "A Page from Delusion's Shore"),
    ("无首铁驭", "Charging Knight Spark Plug"),
    ("斑蝶", "Colorful Ticket Stub"),
    ("塞润尼缇", "Confessional Flower Seed"),
    ("囿巢鸟", "Nest Guard Fragment"),
    ("海囚", "Tear of the Sea"),
    ("音霸魔王", "Water Moon Pick"),
)
HUNTER_LEGACY_TARGETS = {
    "音霸魔王": "Water Moon Pick",
    "无首铁驭": "Charging Knight Spark Plug",
    "塞润尼缇": "Confessional Flower Seed",
    "黑之书": "A Page from Delusion's Shore",
    "海囚": "Tear of the Sea",
    "围巢鸟": "Nest Guard Fragment",
    "囿巢鸟": "Nest Guard Fragment",
    "斑蝶": "Colorful Ticket Stub",
}
DEFAULT_HUNTER_TARGET = "Water Moon Pick"


def _boss_target_options(folder_name: str, fallback: tuple[tuple[str, str], ...]):
    folder = nte_asset("assets", "game", folder_name)
    try:
        names = json.loads((folder / "boss_names.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        names = {}
    try:
        paths = sorted(
            (
                path
                for path in folder.iterdir()
                if path.is_file() and path.suffix.lower() == ".png"
            ),
            key=lambda path: path.name.casefold(),
        )
    except OSError:
        paths = []
    options: list[tuple[str, str]] = []
    if isinstance(names, dict):
        for path in paths:
            key = path.stem
            entry = names.get(key)
            label = entry.get("zh_CN") if isinstance(entry, dict) else None
            options.append((str(label or key), key))
    return tuple(options) or fallback


class SelectionError(SettingsError):
    """原件结构完整，但任务或目标需要用户重新确认。"""


def _normalize_target(value: object, options, default: str, *, strict=False) -> str:
    keys = {key for _label, key in options}
    labels = {label: key for label, key in options}
    if isinstance(value, str):
        text = value.strip()
        if text in keys:
            return text
        if text in labels:
            return labels[text]
        folded = text.casefold()
        for key in keys:
            if key.casefold() == folded:
                return key
    if strict:
        raise SelectionError("异环的目标缺失或已失效，请重新选择。")
    return default if default in keys else options[0][1]


def _target_label(value: object, options, normalize) -> str:
    target = normalize(value)
    for label, key in options:
        if key == target:
            return label
    return target


def pilgrimage_target_options() -> tuple[tuple[str, str], ...]:
    """Return ``(显示名, 模板键)`` pairs in asset order."""
    folder = nte_asset("assets", "game", "weeklyboss_item")
    try:
        names = json.loads((folder / "boss_names.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        names = {}
    try:
        paths = sorted(
            (
                path
                for path in folder.iterdir()
                if path.is_file() and path.suffix.lower() == ".png"
            ),
            key=lambda path: path.name.casefold(),
        )
    except OSError:
        paths = []
    options: list[tuple[str, str]] = []
    if isinstance(names, dict):
        for path in paths:
            key = path.stem
            entry = names.get(key)
            label = entry.get("zh_CN") if isinstance(entry, dict) else None
            options.append((str(label or key), key))
    return tuple(options) or PILGRIMAGE_FALLBACK_TARGETS


def normalize_pilgrimage_target(value: object) -> str:
    """Accept either a template key or its Chinese display name."""
    options = pilgrimage_target_options()
    return _normalize_target(value, options, options[0][1])


def pilgrimage_target_label(value: object) -> str:
    """Return the Chinese display name for a configured target."""
    return _target_label(value, pilgrimage_target_options(), normalize_pilgrimage_target)


def hunter_target_options() -> tuple[tuple[str, str], ...]:
    """Return ``(显示名, 模板键)`` pairs for world boss hunter targets."""
    return _boss_target_options("worldboss_item", HUNTER_FALLBACK_TARGETS)


def normalize_hunter_target(value: object) -> str:
    """Accept template key, Chinese display name or a legacy Chinese target name."""
    if isinstance(value, str):
        value = HUNTER_LEGACY_TARGETS.get(value.strip(), value)
    return _normalize_target(value, hunter_target_options(), DEFAULT_HUNTER_TARGET)


def hunter_target_label(value: object) -> str:
    return _target_label(value, hunter_target_options(), normalize_hunter_target)


DAILY_EXTRAS = (
    "nte_gift", "nte_cinema", "nte_store", "nte_city_delivery",
    "nte_volleyball_energy", "nte_volleyball",
)


def nte_extra_runs_on(key: str, weekday: int | None = None, *, now=None) -> bool:
    from datetime import datetime, timedelta
    from ..weekly import is_weekly_task, week_key, week_start, weekly_due, weekly_weekday
    from . import energy

    now = now or datetime.now()
    if weekday is not None:
        now = datetime.combine(week_start(now) + timedelta(days=weekday), datetime.min.time()).replace(hour=12)
    if key == "nte_city_delivery":
        return energy.delivery_due(now)
    if key == energy.KEY:
        return energy.can_start(week_key(now), now)
    if not is_weekly_task(key):
        return True
    if weekday is None:
        return weekly_due(key, now)
    first = weekly_weekday(key)
    return first is not None and first <= weekday


def active_nte_extras(extra_tasks, weekday: int | None = None, *, now=None) -> list[str]:
    """排球清活力接替运通的执行位置，独立的排球周赛照常安排。"""
    from datetime import datetime

    now = now or datetime.now()
    selected = set(extra_tasks)
    return [key for key in DAILY_EXTRAS if key in selected and nte_extra_runs_on(key, weekday, now=now)]


@dataclass
class NteSettings:
    """Key names and keywords used by the NTE tasks.

    The defaults follow the common PC layout; everything here can be
    changed in config/nte.json without touching the code.
    """

    fishing_casts: int = 20
    fishing_auto_bait: bool = True
    fishing_control_mode: str = "hold"
    fishing_tap_multiplier: float = 1.0
    fishing_exit_after: bool = False
    volleyball_mode: str = "wc"
    volleyball_minutes: float = 15.0
    volleyball_auto_chase: bool = True
    anomaly_domain_claim_count: int = 0
    anomaly_domain_type: str = "exp"
    anomaly_domain_exp_target: str = "char"
    anomaly_domain_ability_id: int = 1
    anomaly_domain_arc_id: int = 1
    anomaly_domain_console_id: int = 1
    pilgrimage_target: str = DEFAULT_PILGRIMAGE_TARGET
    pilgrimage_start_day: str = "周五"
    hunter_target: str = DEFAULT_HUNTER_TARGET
    hunter_keep_dungeon: bool = False
    trackless_route: str = "限时环线"
    trackless_auto_start: bool = True
    trackless_start_station: int = 1
    trackless_station_count: int = 12
    trackless_upper_team: int = 2
    trackless_lower_team: int = 4
    trackless_claim_reward: bool = False
    city_delivery_limit: int = 3
    exit_after_task: bool = False
    routine_steps: list[str] = field(
        default_factory=lambda: ["domain", "coffee", "claim"]
    )
    extra_tasks: list[str] = field(
        default_factory=lambda: [
            "nte_cinema",
            "nte_gift",
            "nte_store",
            "nte_city_delivery",
            "nte_volleyball",
            "nte_volleyball_energy",
        ]
    )


def _coerce(value, default):
    try:
        if isinstance(default, bool):
            return bool(value)
        if isinstance(default, int):
            return int(value)
        if isinstance(default, float):
            return float(value)
        if isinstance(default, list):
            return [str(item) for item in value]
        if isinstance(default, tuple):
            return tuple(float(item) for item in value)
        return type(default)(value)
    except (TypeError, ValueError):
        return default


def load_settings(path: Path | None = None, *, create_missing: bool = True, strict: bool = False) -> NteSettings:
    """Read config/nte.json, creating it with defaults on first run."""
    target = Path(path) if path else SETTINGS_PATH
    defaults = NteSettings()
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
    values = {}
    for item in fields(NteSettings):
        if item.name in raw:
            values[item.name] = _coerce(raw[item.name], getattr(defaults, item.name))
    if "pilgrimage_target" not in raw and "pilgrimage_targets" in raw:
        legacy_targets = raw.get("pilgrimage_targets")
        if isinstance(legacy_targets, list) and legacy_targets:
            values["pilgrimage_target"] = legacy_targets[0]
        elif isinstance(legacy_targets, str) and legacy_targets.strip():
            values["pilgrimage_target"] = legacy_targets
    if strict:
        if "routine_steps" not in raw:
            raise SelectionError("异环缺少日常步骤，请重新确认。")
        steps = raw["routine_steps"]
        if "pilgrimage" in steps:
            _normalize_target(values.get("pilgrimage_target"), pilgrimage_target_options(), "", strict=True)
        if "hunter" in steps:
            hunter = values.get("hunter_target", "").strip()
            _normalize_target(HUNTER_LEGACY_TARGETS.get(hunter, hunter), hunter_target_options(), "", strict=True)
        if "domain" in steps:
            kind = raw.get("anomaly_domain_type", raw.get("anomaly_domain_tab"))
            if kind not in ("exp", "arc", "console", "skill"):
                raise SelectionError("异象界域类型缺失或无效，请重新选择。")
            if kind == "exp" and raw.get("anomaly_domain_exp_target") not in ("char", "arc", "coin"):
                raise SelectionError("异象界域奖励目标无效，请重新选择。")
            if kind != "exp":
                field_name = "ability" if kind == "skill" else kind
                limit = 6 if kind == "console" else 5
                if not 1 <= raw.get(f"anomaly_domain_{field_name}_id", 0) <= limit:
                    raise SelectionError("异象界域材料序号缺失或无效，请重新选择。")
    values["pilgrimage_target"] = normalize_pilgrimage_target(
        values.get("pilgrimage_target", defaults.pilgrimage_target)
    )
    values["hunter_target"] = normalize_hunter_target(
        values.get("hunter_target", defaults.hunter_target)
    )
    if values.get("trackless_route") not in ("限时环线", "节理环线"):
        values["trackless_route"] = defaults.trackless_route
    values["trackless_start_station"] = max(
        1, min(12, int(values.get("trackless_start_station", defaults.trackless_start_station)))
    )
    values["trackless_station_count"] = max(
        1, min(12, int(values.get("trackless_station_count", defaults.trackless_station_count)))
    )
    values["trackless_upper_team"] = max(
        1, min(4, int(values.get("trackless_upper_team", defaults.trackless_upper_team)))
    )
    values["trackless_lower_team"] = max(
        1, min(4, int(values.get("trackless_lower_team", defaults.trackless_lower_team)))
    )
    if values.get("pilgrimage_start_day") not in (
        "周一",
        "周二",
        "周三",
        "周四",
        "周五",
        "周六",
        "周日",
    ):
        values["pilgrimage_start_day"] = defaults.pilgrimage_start_day
    if "anomaly_domain_claim_count" not in raw and "anomaly_domain_rounds" in raw:
        values["anomaly_domain_claim_count"] = _coerce(raw["anomaly_domain_rounds"], 1)
    if "anomaly_domain_type" not in raw and "anomaly_domain_tab" in raw:
        values["anomaly_domain_type"] = _coerce(raw["anomaly_domain_tab"], "exp")
    # ``routine_steps`` covers the anomaly choice plus the two core daily
    # actions (coffee/claim).  Gift, cinema and store stay as post-routine
    # task keys in ``extra_tasks``.
    step_to_task = {
        "store": "nte_store",
        "cinema": "nte_cinema",
        "gift": "nte_gift",
        "city_delivery": "nte_city_delivery",
    }
    anomaly_steps = {"domain", "pilgrimage", "hunter"}
    core_steps = {"coffee", "claim"}
    steps = list(values.get("routine_steps", defaults.routine_steps))
    # 旧文件可在 routine_steps 中混存附加项目，缺省时不增加新的授权。
    extras = list(values.get("extra_tasks", []))
    kept_steps = []
    for step in steps:
        if step in anomaly_steps or step in core_steps:
            kept_steps.append(step)
        elif step in step_to_task:
            task_key = step_to_task[step]
            if task_key not in extras:
                extras.append(task_key)
    # Coffee and claim are mandatory daily steps.  Keep them in the routine
    # even for old configs that stored them in extra_tasks or omitted them.
    for step in ("coffee", "claim"):
        if step not in kept_steps:
            kept_steps.append(step)
    extras = [item for item in extras if item not in {"nte_coffee", "nte_daily"}]
    values["routine_steps"] = list(dict.fromkeys(kept_steps))
    values["extra_tasks"] = [
        task
        for task in dict.fromkeys(extras)
        if task not in {"nte_fountain", "nte_dialogue", "nte_interact"}
    ]
    values["city_delivery_limit"] = max(
        1, min(20, int(values.get("city_delivery_limit", defaults.city_delivery_limit)))
    )
    return NteSettings(**values)


def save_settings(settings: NteSettings, path: Path | None = None, *, confirm_selection=False) -> Path:
    target = Path(path) if path else SETTINGS_PATH
    try:
        load_settings(target, create_missing=False, strict=True)
    except SelectionError:
        if not confirm_selection:
            raise
    save_object(target, asdict(settings), defaults=vars(NteSettings()))
    return target

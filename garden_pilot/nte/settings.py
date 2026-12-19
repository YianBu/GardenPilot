"""异环（NTE）· 用户可调参数。"""

from __future__ import annotations

import json
from dataclasses import asdict, dataclass, field, fields
from datetime import datetime
from pathlib import Path

from ..paths import CONFIG_DIR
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
)
DEFAULT_PILGRIMAGE_TARGET = PILGRIMAGE_FALLBACK_TARGETS[0][1]

# Weekday-gated daily extras: Monday (0) for the weekly league and Sunday (6)
# for clearing the weekly energy.  Other extras run every day.
NTE_WEEKLY_EXTRA_DAYS = {
    "nte_volleyball": 0,
    "nte_volleyball_energy": 6,
}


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
    return options[0][1]


def pilgrimage_target_label(value: object) -> str:
    """Return the Chinese display name for a configured target."""
    target = normalize_pilgrimage_target(value)
    for label, key in pilgrimage_target_options():
        if key == target:
            return label
    return target


def nte_extra_runs_on(key: str, weekday: int | None = None) -> bool:
    """Return whether a daily extra task is scheduled for *weekday*."""
    target = NTE_WEEKLY_EXTRA_DAYS.get(str(key))
    if target is None:
        return True
    if weekday is None:
        weekday = datetime.now().weekday()
    return int(weekday) == target


def active_nte_extras(extra_tasks, weekday: int | None = None) -> list[str]:
    """Filter the configured daily extras for today's weekday."""
    day = datetime.now().weekday() if weekday is None else int(weekday)
    return [str(key) for key in extra_tasks if nte_extra_runs_on(str(key), day)]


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
    volleyball_repeat_pass: bool = True
    anomaly_domain_claim_count: int = 0
    anomaly_domain_type: str = "exp"
    anomaly_domain_exp_target: str = "char"
    anomaly_domain_ability_id: int = 1
    anomaly_domain_arc_id: int = 1
    anomaly_domain_console_id: int = 1
    pilgrimage_target: str = DEFAULT_PILGRIMAGE_TARGET
    pilgrimage_start_day: str = "周五"
    hunter_target: str = "音霸魔王"
    hunter_keep_dungeon: bool = False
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


def load_settings(path: Path | None = None) -> NteSettings:
    """Read config/nte.json, creating it with defaults on first run."""
    target = Path(path) if path else SETTINGS_PATH
    defaults = NteSettings()
    if not target.exists():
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
    values["pilgrimage_target"] = normalize_pilgrimage_target(
        values.get("pilgrimage_target", defaults.pilgrimage_target)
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
    extras = list(values.get("extra_tasks", defaults.extra_tasks))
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


def save_settings(settings: NteSettings, path: Path | None = None) -> Path:
    target = Path(path) if path else SETTINGS_PATH
    target.parent.mkdir(parents=True, exist_ok=True)
    text = json.dumps(asdict(settings), ensure_ascii=False, indent=2) + "\n"
    target.write_text(text, encoding="utf-8")
    return target

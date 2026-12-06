"""User-tunable knobs for the Neverness to Everness module."""

from __future__ import annotations

import json
from dataclasses import asdict, dataclass, field, fields
from pathlib import Path

from ..paths import CONFIG_DIR

SETTINGS_PATH = CONFIG_DIR / "nte.json"


@dataclass
class NteSettings:
    """Key names and keywords used by the NTE tasks.

    The defaults follow the common PC layout; everything here can be
    changed in config/nte.json without touching the code.
    """

    dialog_key: str = "space"
    dialog_click: bool = True
    confirm_key: str = "f"
    interact_key: str = "f"
    pickup_scroll: bool = True
    move_forward: bool = False
    sprint: bool = False
    forward_key: str = "w"
    sprint_key: str = "shift"
    mouse_sprint_button: bool = True
    dialogue_minutes: float = 30.0
    interact_minutes: float = 30.0
    fishing_casts: int = 20
    fishing_cast_key: str = "f"
    fishing_hook_key: str = "f"
    fishing_timeout: float = 30.0
    fishing_settle: float = 2.0
    fishing_auto_bait: bool = True
    fishing_control_mode: str = "hold"
    fishing_tap_multiplier: float = 1.0
    fishing_exit_after: bool = False
    interact_require_target: bool = True
    volleyball_mode: str = "wc"
    volleyball_minutes: float = 60.0
    volleyball_repeat_pass: bool = False
    volleyball_wc_p1: tuple[float, float] = (0.50, 0.50)
    volleyball_wc_p2: tuple[float, float] = (0.62, 0.50)
    anomaly_domain_tab: str = "exp"
    anomaly_domain_index: int = 1
    anomaly_domain_rounds: int = 1
    anomaly_domain_claim_count: int = 0
    anomaly_domain_type: str = "exp"
    anomaly_domain_exp_target: str = "char"
    anomaly_domain_ability_id: int = 1
    anomaly_domain_arc_id: int = 1
    anomaly_domain_console_id: int = 1
    pilgrimage_row_y: float = 0.30
    pilgrimage_targets: list[str] = field(default_factory=list)
    pilgrimage_start_day: str = "周五"
    pilgrimage_start_date: str = ""
    hunter_index: int = 0
    hunter_target: str = "音霸魔王"
    hunter_keep_dungeon: bool = False
    exit_after_task: bool = False
    routine_steps: list[str] = field(
        default_factory=lambda: ["domain"]
    )
    extra_tasks: list[str] = field(
        default_factory=lambda: [
            "nte_coffee",
            "nte_daily",
            "nte_cinema",
            "nte_gift",
            "nte_store",
        ]
    )
    fishing_bite_keywords: list[str] = field(
        default_factory=lambda: ["上钩", "咬钩", "提竿", "收杆", "鱼上钩", "！"]
    )
    daily_menu_key: str = "esc"
    daily_claim_keywords: list[str] = field(
        default_factory=lambda: ["领取", "一键领取", "全部领取", "每日"]
    )
    confirm_keywords: list[str] = field(
        default_factory=lambda: ["确认", "确定", "继续", "跳过", "知道了", "关闭"]
    )
    dialog_region: tuple[float, float, float, float] = (0.15, 0.52, 0.85, 0.98)
    confirm_region: tuple[float, float, float, float] = (0.2, 0.3, 0.8, 0.95)
    bite_region: tuple[float, float, float, float] = (0.3, 0.15, 0.7, 0.55)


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
    if "anomaly_domain_claim_count" not in raw and "anomaly_domain_rounds" in raw:
        values["anomaly_domain_claim_count"] = _coerce(raw["anomaly_domain_rounds"], 1)
    # ``routine_steps`` is the anomaly run inside the routine job.  All other
    # daily actions (claim/coffee/store/cinema/gift) are post-routine task
    # keys in ``extra_tasks`` so the page can display and persist them.
    step_to_task = {
        "claim": "nte_daily",
        "coffee": "nte_coffee",
        "store": "nte_store",
        "cinema": "nte_cinema",
        "gift": "nte_gift",
    }
    anomaly_steps = {"domain", "pilgrimage", "hunter"}
    steps = list(values.get("routine_steps", defaults.routine_steps))
    extras = list(values.get("extra_tasks", defaults.extra_tasks))
    kept_steps = []
    for step in steps:
        if step in anomaly_steps:
            kept_steps.append(step)
        elif step in step_to_task:
            task_key = step_to_task[step]
            if task_key not in extras:
                extras.append(task_key)
    values["routine_steps"] = list(dict.fromkeys(kept_steps))
    values["extra_tasks"] = [
        task
        for task in dict.fromkeys(extras)
        if task not in {"nte_fountain", "nte_dialogue", "nte_interact"}
    ]
    return NteSettings(**values)


def save_settings(settings: NteSettings, path: Path | None = None) -> Path:
    target = Path(path) if path else SETTINGS_PATH
    target.parent.mkdir(parents=True, exist_ok=True)
    text = json.dumps(asdict(settings), ensure_ascii=False, indent=2) + "\n"
    target.write_text(text, encoding="utf-8")
    return target

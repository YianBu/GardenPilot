"""Persistent desktop/background preferences for GardenPilot."""

from __future__ import annotations

import json
from dataclasses import asdict, dataclass, fields
from pathlib import Path

from .paths import CONFIG_DIR
from .themes import DEFAULT_THEME, theme_for

SETTINGS_PATH = CONFIG_DIR / "app_settings.json"

CLOSE_ACTIONS = ("ask", "tray", "exit")


@dataclass
class AppSettings:
    close_action: str = "ask"
    autostart_enabled: bool = False
    background_schedule: bool = True
    wake_for_plans: bool = True
    catch_up_minutes: int = 10
    notify_on_finish: bool = True
    daily_reset_hour: int = 5
    theme: str = DEFAULT_THEME
    interface_motion: bool = True
    ambient_motion: bool = True

    def __post_init__(self) -> None:
        self.theme = theme_for(self.theme).key
        if self.close_action not in CLOSE_ACTIONS:
            self.close_action = "ask"


def _coerce(value, default):
    try:
        if isinstance(default, bool):
            return bool(value)
        if isinstance(default, int):
            return int(value)
        return type(default)(value)
    except (TypeError, ValueError):
        return default


def load_settings(path: Path | None = None) -> AppSettings:
    target = Path(path) if path else SETTINGS_PATH
    defaults = AppSettings()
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
    for item in fields(AppSettings):
        if item.name in raw:
            values[item.name] = _coerce(raw[item.name], getattr(defaults, item.name))
    return AppSettings(**values)


def save_settings(settings: AppSettings, path: Path | None = None) -> Path:
    target = Path(path) if path else SETTINGS_PATH
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(
        json.dumps(asdict(settings), ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    return target

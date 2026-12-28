"""Persistent desktop/background preferences for GardenPilot."""

from __future__ import annotations

from dataclasses import asdict, dataclass, fields
from pathlib import Path
from typing import ClassVar

from .paths import CONFIG_DIR
from .themes import DEFAULT_THEME, theme_for
from .settings_io import atomic_json, read_object, SettingsError

SETTINGS_PATH = CONFIG_DIR / "app_settings.json"

CLOSE_ACTIONS = ("ask", "tray", "exit")


@dataclass
class AppSettings:
    load_error: ClassVar[str] = ""  # 仅供界面提示，不写入配置。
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


def _parse(raw: dict) -> AppSettings:
    values = {item.name: raw[item.name] for item in fields(AppSettings) if item.name in raw}
    if not 0 <= values.get("catch_up_minutes", 10) <= 60 or not 0 <= values.get("daily_reset_hour", 5) <= 23:
        raise SettingsError("补跑时间应为 0 至 60 分钟，刷新时间应为 0 至 23 时。")
    return AppSettings(**values)


def load_settings(path: Path | None = None, *, strict=False) -> AppSettings:
    target = Path(path) if path else SETTINGS_PATH
    defaults = AppSettings()
    try:
        raw = read_object(target, defaults=vars(defaults))
        if raw is not None:
            return _parse(raw)
    except SettingsError as exc:
        if strict:
            raise
        paused = AppSettings(background_schedule=False, wake_for_plans=False)
        paused.load_error = str(exc)
        return paused
    if not strict:
        try:
            save_settings(defaults, target)
        except OSError:
            pass
    return defaults


def save_settings(settings: AppSettings, path: Path | None = None) -> Path:
    target = Path(path) if path else SETTINGS_PATH
    try:
        load_settings(target, strict=True)
        data = asdict(settings)
        _parse(data)
    except SettingsError as exc:
        raise OSError(f"后台设置异常，请先恢复配置。{exc}") from exc
    atomic_json(target, data)
    return target

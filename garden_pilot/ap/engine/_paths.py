"""Shared resource and writable state paths for the internal game engine."""

from garden_pilot.ap.assets import ASSETS_DIR
from garden_pilot.paths import CONFIG_DIR, LOG_DIR as LOGS_DIR

ENGINE_DIR = CONFIG_DIR / "ap" / "engine"
CONFIGS_DIR = ENGINE_DIR / "configs"
USER_DATA_DIR = ENGINE_DIR / "user_data"
SCREENSHOTS_DIR = ENGINE_DIR / "screenshots"
CACHE_DIR = ENGINE_DIR / "cache"


def ensure_dirs() -> None:
    for folder in (
        ENGINE_DIR,
        CONFIGS_DIR,
        USER_DATA_DIR,
        SCREENSHOTS_DIR,
        CACHE_DIR,
        USER_DATA_DIR / "configs",
        USER_DATA_DIR / "home",
        USER_DATA_DIR / "reports",
        USER_DATA_DIR / "combat",
        LOGS_DIR,
    ):
        try:
            folder.mkdir(parents=True, exist_ok=True)
        except OSError:
            pass

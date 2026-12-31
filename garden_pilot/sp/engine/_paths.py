"""Shared resource and writable state paths for the internal game engine."""

from garden_pilot.sp.assets import ASSETS_DIR
from garden_pilot.paths import CONFIG_DIR, LOG_DIR as LOGS_DIR

ENGINE_DIR = CONFIG_DIR / "sp" / "engine"
CONFIGS_DIR = ENGINE_DIR / "configs"
SCREENSHOTS_DIR = ENGINE_DIR / "screenshots"
CACHE_DIR = ENGINE_DIR / "cache"


def ensure_dirs() -> None:
    for folder in (ENGINE_DIR, CONFIGS_DIR, SCREENSHOTS_DIR, CACHE_DIR, LOGS_DIR):
        try:
            folder.mkdir(parents=True, exist_ok=True)
        except OSError:
            pass

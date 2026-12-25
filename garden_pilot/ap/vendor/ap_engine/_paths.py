"""Vendored 蓝色星原 runtime locations owned by GardenPilot.

The upstream project resolves ``assets/``, ``user_data/`` and friends relative
to its working directory.  GardenPilot keeps the immutable assets inside this
vendor folder and writes mutable engine state under ``config/ap/engine`` and
``logs/``.
"""

from __future__ import annotations

from pathlib import Path

VENDOR_DIR = Path(__file__).resolve().parents[1]
ASSETS_DIR = VENDOR_DIR / "assets"


def _garden_dirs() -> tuple[Path, Path]:
    try:
        from garden_pilot.paths import CONFIG_DIR, LOG_DIR

        return CONFIG_DIR / "ap" / "engine", LOG_DIR
    except Exception:  # pragma: no cover - source checkouts always resolve
        runtime = VENDOR_DIR / "runtime"
        return runtime / "config", runtime / "logs"


ENGINE_DIR, LOGS_DIR = _garden_dirs()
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

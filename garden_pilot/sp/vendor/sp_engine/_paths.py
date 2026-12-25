"""Vendored 白银之城 runtime locations owned by GardenPilot.

Upstream resolves ``assets/``, ``configs/`` and ``logs/`` relative to its
working directory.  GardenPilot keeps immutable assets in the vendor folder
and writes mutable engine state under ``config/sp/engine`` and ``logs/``.
"""

from __future__ import annotations

from pathlib import Path

VENDOR_DIR = Path(__file__).resolve().parents[1]
ASSETS_DIR = VENDOR_DIR / "assets"


def _garden_dirs() -> tuple[Path, Path]:
    try:
        from garden_pilot.paths import CONFIG_DIR, LOG_DIR

        return CONFIG_DIR / "sp" / "engine", LOG_DIR
    except Exception:  # pragma: no cover - source checkouts always resolve
        runtime = VENDOR_DIR / "runtime"
        return runtime / "config", runtime / "logs"


ENGINE_DIR, LOGS_DIR = _garden_dirs()
CONFIGS_DIR = ENGINE_DIR / "configs"
SCREENSHOTS_DIR = ENGINE_DIR / "screenshots"
CACHE_DIR = ENGINE_DIR / "cache"


def ensure_dirs() -> None:
    for folder in (ENGINE_DIR, CONFIGS_DIR, SCREENSHOTS_DIR, CACHE_DIR, LOGS_DIR):
        try:
            folder.mkdir(parents=True, exist_ok=True)
        except OSError:
            pass

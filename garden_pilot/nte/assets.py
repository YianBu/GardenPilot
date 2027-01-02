"""Locate the NTE-only asset tree used by the vendored combat runtime.

The WuWa engine keeps its own assets under ``garden_pilot/ww/engine/assets``.
NTE must never fall back to that tree, so every vendored lookup that needs
game art, models, sounds or presets asks this module instead of resolving
paths relative to the running executable.
"""

from __future__ import annotations

import sys
from pathlib import Path

from ..game_packs import managed
from ..paths import APP_DIR, CONFIG_DIR


COMBAT_ASSETS = Path(__file__).resolve().parent / "combat_assets"


def nte_home() -> Path:
    """Return the folder that holds ``assets``, ``i18n`` and ``custom_chars``."""
    local_home = Path(__file__).resolve().parent / "app_home"
    if getattr(sys, "frozen", False) and not managed():
        writable = Path(sys.executable).resolve().parent / "nte_assets"
        if writable.is_dir():
            return writable
        return local_home
    return local_home


def nte_asset(*parts: str) -> Path:
    """Return a path inside the NTE asset home."""
    if managed() and parts and parts[0] in {"custom_chars", "configs", "mid_lib"}:
        legacy = APP_DIR / "nte_assets"
        home = legacy if legacy.is_dir() else CONFIG_DIR / "nte_profile"
        return home.joinpath(*parts)
    return nte_home().joinpath(*parts)


def ensure_nte_home() -> Path:
    """Create the writable parts of the NTE home before the engine starts."""
    home = nte_home()
    for folder in (
        nte_asset("custom_chars"),
        nte_asset("custom_chars", "features"),
        nte_asset("custom_chars", "external_chars"),
        nte_asset("configs"),
        nte_asset("mid_lib"),
    ):
        try:
            folder.mkdir(parents=True, exist_ok=True)
        except OSError:
            pass
    return home

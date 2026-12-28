"""Locate the NTE-only asset tree used by the vendored combat runtime.

The WuWa engine keeps its own assets under ``garden_pilot/ww/engine/assets``.
NTE must never fall back to that tree, so every vendored lookup that needs
game art, models, sounds or presets asks this module instead of resolving
paths relative to the running executable.
"""

from __future__ import annotations

import sys
from pathlib import Path


COMBAT_ASSETS = Path(__file__).resolve().parent / "combat_assets"


def nte_home() -> Path:
    """Return the folder that holds ``assets``, ``i18n`` and ``custom_chars``."""
    local_home = Path(__file__).resolve().parent / "app_home"
    if getattr(sys, "frozen", False):
        writable = Path(sys.executable).resolve().parent / "nte_assets"
        if writable.is_dir():
            return writable
        return local_home
    return local_home


def nte_asset(*parts: str) -> Path:
    """Return a path inside the NTE asset home."""
    return nte_home().joinpath(*parts)


def ensure_nte_home() -> Path:
    """Create the writable parts of the NTE home before the engine starts."""
    home = nte_home()
    for folder in (
        home / "custom_chars",
        home / "custom_chars" / "features",
        home / "custom_chars" / "external_chars",
        home / "configs",
        home / "mid_lib",
    ):
        try:
            folder.mkdir(parents=True, exist_ok=True)
        except OSError:
            pass
    return home

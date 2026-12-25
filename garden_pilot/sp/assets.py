"""白银之城（SP）· 内置引擎素材定位。

引擎源码与素材全部位于 ``garden_pilot/sp/vendor``（兼容区，沿用上游包结构）。
"""

from __future__ import annotations

from pathlib import Path

PACKAGE_DIR = Path(__file__).resolve().parent
VENDOR_DIR = PACKAGE_DIR / "vendor"
VENDOR_ENGINE_DIR = VENDOR_DIR / "sp_engine"
ASSETS_DIR = VENDOR_DIR / "assets"


def sp_asset(*parts: str) -> Path:
    """Return a path inside the vendored 白银之城 asset folder."""
    return ASSETS_DIR.joinpath(*parts)


def sp_assets_ready() -> bool:
    return (
        (ASSETS_DIR / "templates").is_dir()
        and (ASSETS_DIR / "features.json").is_file()
        and VENDOR_ENGINE_DIR.is_dir()
    )

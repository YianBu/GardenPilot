"""蓝色星原（AP）· 内置引擎素材定位。

引擎源码与素材全部位于 ``garden_pilot/ap/vendor``（兼容区，沿用上游包结构）。
"""

from __future__ import annotations

from pathlib import Path

PACKAGE_DIR = Path(__file__).resolve().parent
VENDOR_DIR = PACKAGE_DIR / "vendor"
VENDOR_ENGINE_DIR = VENDOR_DIR / "ap_engine"
ASSETS_DIR = VENDOR_DIR / "assets"


def ap_asset(*parts: str) -> Path:
    """Return a path inside the vendored 蓝色星原 asset folder."""
    return ASSETS_DIR.joinpath(*parts)


def ap_assets_ready() -> bool:
    return (
        ap_asset("templates").is_dir()
        and ap_asset("char_portraits", "index.json").is_file()
        and VENDOR_ENGINE_DIR.is_dir()
    )

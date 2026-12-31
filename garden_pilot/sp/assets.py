"""白银之城（SP）· 内置引擎素材定位。

引擎、素材、翻译与许可使用同一游戏包下的独立目录。
"""

from __future__ import annotations

from pathlib import Path

PACKAGE_DIR = Path(__file__).resolve().parent
I18N_DIR = PACKAGE_DIR / "i18n"
LICENSES_DIR = PACKAGE_DIR / "licenses"
ENGINE_SOURCE_DIR = PACKAGE_DIR / "engine"
ASSETS_DIR = PACKAGE_DIR / "assets"


def sp_asset(*parts: str) -> Path:
    """Return a path inside the built-in 白银之城 asset folder."""
    return ASSETS_DIR.joinpath(*parts)


def sp_assets_ready() -> bool:
    return (
        (ASSETS_DIR / "templates").is_dir()
        and (ASSETS_DIR / "features.json").is_file()
        and ENGINE_SOURCE_DIR.is_dir()
    )

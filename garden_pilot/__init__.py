"""GardenPilot automation package.

The recognition assets under assets/templates are independent captures of
the game UI. Third-party licensed material is documented in
assets/THIRD_PARTY_LICENSE.txt.
"""

from __future__ import annotations

from .game_packs import enable_imports

enable_imports()

__all__ = ["TemplateSet", "GardenRunner"]


def __getattr__(name: str):
    """延迟导入公开对象：只导入子模块（如 build_manifest、modules）时不加载 cv2 与引擎。"""
    if name == "TemplateSet":
        from .features import TemplateSet

        return TemplateSet
    if name == "GardenRunner":
        from .ww.runner import GardenRunner

        return GardenRunner
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")

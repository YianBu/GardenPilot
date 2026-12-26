"""Vector artwork shared by the theme picker, rail and cards."""

from dataclasses import dataclass
from functools import lru_cache

from PySide6.QtCore import QRectF, Qt
from PySide6.QtGui import QPainter
from PySide6.QtSvg import QSvgRenderer

from .paths import ASSETS_DIR

# Each SVG has one landscape and separate transparent motifs for text-heavy cards.
_VIEWS = {
    "preview": ("scene", QRectF(0, 0, 320, 135)),
    "rail": ("scene", QRectF(62, -99, 196, 234)),
    "hills": ("banner", QRectF(0, 0, 974, 142)),
    "left": ("card", QRectF(0, 0, 128, 118)),
    "right": ("card", QRectF(0, 0, 128, 118)),
}


@lru_cache(maxsize=6)
def _artwork(key: str) -> QSvgRenderer:
    return QSvgRenderer(str(ASSETS_DIR / "themes" / f"{key}.svg"))


@dataclass(frozen=True)
class Landscape:
    svg: QSvgRenderer
    part: str

    def _draw(self, painter: QPainter, element: str) -> None:
        # Supplying the original bounds keeps the SVG group's margins intact.
        self.svg.render(painter, element, self.svg.boundsOnElement(element))

    def render(self, painter: QPainter, target: QRectF | None = None) -> None:
        element, view = _VIEWS[self.part]
        target = target if target is not None else QRectF(painter.viewport())
        if target.isEmpty():
            return
        sx, sy = target.width() / view.width(), target.height() / view.height()
        painter.save()
        try:
            painter.setRenderHint(QPainter.Antialiasing)
            painter.setClipRect(target, Qt.IntersectClip)
            painter.translate(target.topLeft())
            if element == "banner":
                # Stretch only the ground. Pin each illustration to its own edge.
                painter.save()
                painter.scale(sx, sy)
                self._draw(painter, "banner")
                painter.restore()
                scale = min(sx, sy)
                for side, anchor, factor in (("start", 0, scale), ("end", 1, .87 * scale)):
                    painter.save()
                    painter.translate(anchor * (target.width() - view.width() * factor),
                                      target.height() - view.height() * factor)
                    painter.scale(factor, factor)
                    self._draw(painter, side)
                    painter.restore()
            else:
                painter.scale(sx, sy)
                painter.translate(-view.topLeft())
                self._draw(painter, element)
        finally:
            painter.restore()


@lru_cache(maxsize=30)
def landscape(theme, part: str) -> Landscape:
    return Landscape(_artwork(theme.key), part)

"""Direction-B badges: a 24-grid stroke glyph on a soft tinted rounded tile.

Every task, flow step and navigation entry gets one badge.  The glyph is drawn
with ``currentColor`` strokes and recolored per tone at paint time; the tile
carries a pastel category background with a hairline border.  Tones use the
current neutral-light / indigo palette from :mod:`garden_pilot.ui_theme`.
"""

from __future__ import annotations

from functools import lru_cache

from PySide6.QtCore import QByteArray, QRectF, QSize, Qt
from PySide6.QtGui import QColor, QIcon, QIconEngine, QImage, QPainter, QPen, QPixmap
from PySide6.QtSvg import QSvgRenderer
from PySide6.QtWidgets import QWidget

# glyph name -> SVG body on a 24x24 grid (2.0 stroke, round caps/joins)
GLYPH_PATHS: dict[str, str] = {
    "calendar": (
        '<rect x="3.5" y="5" width="17" height="15.5" rx="3"/>'
        '<path d="M3.5 10h17M8 3v4M16 3v4"/>'
        '<path d="M8.5 14h2M13.5 14h2M8.5 17h2"/>'
    ),
    "wave": (
        '<path d="M3 9.2c2.2-2.5 4.4-2.5 6.6 0s4.4 2.5 6.6 0 3.1-2 4.8-1"/>'
        '<path d="M3 15.2c2.2-2.5 4.4-2.5 6.6 0s4.4 2.5 6.6 0 3.1-2 4.8-1"/>'
    ),
    "ring": '<circle cx="9.6" cy="12" r="6.6"/><circle cx="14.4" cy="12" r="6.6"/>',
    "helix": (
        '<path d="M6.5 3c8.5 4.2-8.5 13.8 0 18"/>'
        '<path d="M17.5 3c-8.5 4.2 8.5 13.8 0 18"/>'
        '<path d="M8.7 7.4h6.6M8.7 16.6h6.6"/>'
    ),
    "chart": '<rect x="3.5" y="4" width="17" height="16" rx="3"/><path d="M8 16v-4M12 16V8M16 16v-6"/>',
    "list": (
        '<path d="M8.5 6.5h12M8.5 12h12M8.5 17.5h12"/>'
        '<path d="M4 6.5h.01M4 12h.01M4 17.5h.01"/>'
    ),
    "gear": (
        '<circle cx="12" cy="12" r="3.1"/>'
        '<path d="M12 2.8v3M12 18.2v3M2.8 12h3M18.2 12h3M5.5 5.5l2.1 2.1'
        'M16.4 16.4l2.1 2.1M18.5 5.5l-2.1 2.1M7.6 16.4l-2.1 2.1"/>'
    ),
    "routine": (
        '<rect x="5" y="5" width="14" height="16" rx="3"/>'
        '<path d="M9 3.5h6a1 1 0 0 1 1 1V6H8V4.5a1 1 0 0 1 1-1z"/>'
        '<path d="M8.6 12.2l1.6 1.6 3-3.1M14.6 12.7h1.6M8.6 17h7.6"/>'
    ),
    "power": '<path d="M12 3.5v8.5"/><path d="M6.8 6.6a7.5 7.5 0 1 0 10.4 0"/>',
    "login": (
        '<path d="M14.5 3.5h3.5a2 2 0 0 1 2 2v13a2 2 0 0 1-2 2h-3.5"/>'
        '<path d="M4 12h11M11.2 8.2 15 12l-3.8 3.8"/>'
    ),
    "card": '<rect x="3" y="5.5" width="18" height="13" rx="3"/><path d="M3 10h18M7 15h4.5"/>',
    "bolt": '<path d="M13 2.8 5 13.6h6l-1 7.6 8-11h-6z"/>',
    "award": (
        '<circle cx="12" cy="9.3" r="6"/><path d="M9.3 9.3l1.9 1.9 3.5-3.6"/>'
        '<path d="M8.7 14.4 7.6 20.8l4.4-2.4 4.4 2.4-1.1-6.4"/>'
    ),
    "mail": '<rect x="3" y="5.5" width="18" height="13" rx="3"/><path d="M4.2 7.8 12 13.8l7.8-6"/>',
    "radio": (
        '<rect x="3" y="8.5" width="18" height="11.5" rx="3"/>'
        '<circle cx="8.3" cy="14.3" r="2.3"/><path d="M13.5 12.6h4.5M13.5 16.2h3M6.2 8.5 15 3.4"/>'
    ),
    "arch": (
        '<path d="M5 20.5V10a7 7 0 0 1 14 0v10.5"/>'
        '<path d="M3.5 20.5h17"/><path d="M9 20.5v-9a3 3 0 0 1 6 0v9"/>'
    ),
    "merge": (
        '<rect x="3.5" y="3.5" width="7" height="7" rx="2"/>'
        '<rect x="13.5" y="3.5" width="7" height="7" rx="2"/>'
        '<rect x="8.5" y="14.5" width="7" height="6.5" rx="2"/>'
        '<path d="M7 10.5V12h10v-1.5"/><path d="M12 12v2.5"/>'
    ),
    "target": (
        '<circle cx="12" cy="12" r="7.8"/><circle cx="12" cy="12" r="3.4"/>'
        '<path d="M12 2.5v3M12 18.5v3M2.5 12h3M18.5 12h3"/>'
    ),
    "flag": (
        '<path d="M5.5 21V3.5"/>'
        '<path d="M5.5 4.6c4-1.8 7 1.8 12 0v8.4c-5 1.8-8-1.8-12 0z"/>'
    ),
    "portal": '<path d="M12 3.2 20.8 12 12 20.8 3.2 12z"/><path d="M12 8 16 12l-4 4-4-4z"/>',
    "cup": (
        '<path d="M5 9h11v5.5a5 5 0 0 1-5 5h-1a5 5 0 0 1-5-5z"/>'
        '<path d="M16 10.5h1.3a2.8 2.8 0 0 1 0 5.6H16"/>'
        '<path d="M8.2 3.2c0 1.2.9 1.4.9 2.6M11.8 3.2c0 1.2.9 1.4.9 2.6"/>'
    ),
    "gift": (
        '<rect x="4" y="10.5" width="16" height="10" rx="2"/>'
        '<path d="M12 10.5v10M4 10.5h16M12 10.5C10.6 7 6.2 6 6.2 8.8S9.2 10.5 12 10.5z'
        'M12 10.5c1.4-3.5 5.8-4.5 5.8-1.7S14.8 10.5 12 10.5z"/>'
    ),
    "ticket": (
        '<path d="M3.5 8.5a2 2 0 0 1 2-2h13a2 2 0 0 1 2 2v2.2a1.6 1.6 0 0 0 0 3.1v2.2'
        'a2 2 0 0 1-2 2h-13a2 2 0 0 1-2-2v-2.2a1.6 1.6 0 0 0 0-3.1z"/>'
        '<path d="M14.5 7.2v2M14.5 11v2M14.5 14.8v2"/>'
    ),
    "bag": '<rect x="4.5" y="8" width="15" height="12.5" rx="3"/><path d="M8.5 11V7.2a3.5 3.5 0 0 1 7 0V11"/>',
    "parcel": (
        '<path d="M12 3 20.5 7.5v9L12 21l-8.5-4.5v-9z"/>'
        '<path d="M3.5 7.5 12 12l8.5-4.5M12 12v9"/>'
    ),
    "ball": (
        '<circle cx="12" cy="12" r="8.5"/>'
        '<path d="M8.2 4.3c2 3.2 3 7.2 3 12 0 1.6-.3 3.1-.8 4.5"/>'
        '<path d="M4 9.2c3.6 1.4 8 1.6 12 .6 1.6-.4 3.1-1 4.5-1.9"/>'
        '<path d="M6.3 18.6c3-2.5 6.8-4 11-4.4"/>'
    ),
    "flame": (
        '<path d="M12 21c3.3 0 6-2.4 6-5.8 0-3.3-2.5-5.2-3.8-8.7-.6-1.6-.7-3-.2-4'
        '-2.6 1-4.6 3.4-4.6 6.2-1.1-.3-1.9-1.1-2.3-2.2C5.6 8 5 10 5 12.2 5 16.6 8.2 21 12 21z"/>'
    ),
    "fish": (
        '<path d="M3.5 12c3-4.2 8.4-4.6 12.3-1l4.7-4.5-1.3 5.5 1.3 5.5-4.7-4.5'
        'c-3.9 3.6-9.3 3.2-12.3-1z"/>'
        '<circle cx="8" cy="11.3" r="0.7" fill="currentColor" stroke="none"/>'
    ),
    "sword": (
        '<path d="M20 4l-1 3.2-8.8 8.8-2.2-2.2 8.8-8.8z"/>'
        '<path d="M6.4 11.6l6 6"/><path d="M8 16 4.5 19.5"/>'
    ),
    "maze": (
        '<path d="M12 12a1.4 1.4 0 0 1 1.4-1.4 2.8 2.8 0 0 1 2.8 2.8 4.2 4.2 0 0 1-4.2 4.2'
        ' 5.6 5.6 0 0 1-5.6-5.6 7 7 0 0 1 7-7 8.4 8.4 0 0 1 8.4 8.4"/>'
    ),
    "user": '<circle cx="12" cy="8.2" r="3.8"/><path d="M4.5 20.5c1-3.9 3.9-5.8 7.5-5.8s6.5 1.9 7.5 5.8"/>',
    "leaf": '<path d="M5 19C5 10.5 10.5 5 19 5c0 8.5-5.5 14-14 14z"/><path d="M5 19l8.5-8.5"/>',
}

GLYPH_NAMES = tuple(GLYPH_PATHS)

# tone -> (tile background, glyph / accent color, hairline border)
TONES: dict[str, tuple[str, str, str]] = {
    "indigo": ("#EEF0FF", "#4338CA", "#C7D2FE"),
    "blue": ("#E0F2FE", "#0369A1", "#BAE6FD"),
    "violet": ("#F3E8FF", "#7E22CE", "#E9D5FF"),
    "teal": ("#CCFBF1", "#0F766E", "#99F6E4"),
    "coral": ("#FFEDD5", "#C2410C", "#FED7AA"),
    "pink": ("#FCE7F3", "#BE185D", "#FBCFE8"),
    "green": ("#DCFCE7", "#15803D", "#BBF7D0"),
    "amber": ("#FEF3C7", "#B45309", "#FDE68A"),
    "slate": ("#F1F5F9", "#475569", "#E2E8F0"),
}

# default tone for each glyph when the caller does not override it
GLYPH_TONES: dict[str, str] = {
    "calendar": "indigo",
    "wave": "blue",
    "ring": "violet",
    "helix": "coral",
    "chart": "teal",
    "list": "amber",
    "gear": "slate",
    "routine": "indigo",
    "power": "slate",
    "login": "indigo",
    "card": "green",
    "bolt": "amber",
    "award": "green",
    "mail": "blue",
    "radio": "violet",
    "arch": "teal",
    "merge": "violet",
    "target": "coral",
    "flag": "amber",
    "portal": "amber",
    "cup": "coral",
    "gift": "pink",
    "ticket": "pink",
    "bag": "blue",
    "parcel": "blue",
    "ball": "teal",
    "flame": "amber",
    "fish": "teal",
    "sword": "coral",
    "maze": "violet",
    "user": "indigo",
    "leaf": "teal",
}

# left navigation: page key -> (glyph, tone)
NAV_BADGES: dict[str, tuple[str, str]] = {
    "schedule": ("calendar", "indigo"),
    "wuthering": ("wave", "blue"),
    "nte": ("ring", "violet"),
    "dna": ("helix", "coral"),
    "reports": ("chart", "teal"),
    "logs": ("list", "amber"),
    "settings": ("gear", "slate"),
}

# daily flow step key -> (glyph, tone); shared across the three game pages
STEP_BADGES: dict[str, tuple[str, str]] = {
    "launch": ("power", "slate"),
    "login": ("login", "indigo"),
    "monthly": ("card", "green"),
    "farm": ("bolt", "amber"),
    "reward": ("award", "green"),
    "mail": ("mail", "blue"),
    "pass": ("radio", "violet"),
    "garden": ("arch", "teal"),
    "merge": ("merge", "violet"),
    "fourc": ("target", "coral"),
    "pilgrimage": ("flag", "amber"),
    "domain": ("portal", "amber"),
    "hunter": ("target", "amber"),
    "coffee": ("cup", "coral"),
    "claim": ("award", "green"),
    "gift": ("gift", "pink"),
    "cinema": ("ticket", "pink"),
    "store": ("bag", "blue"),
    "city_delivery": ("parcel", "blue"),
    "volleyball": ("ball", "teal"),
    "volleyball_energy": ("flame", "amber"),
    "battle": ("sword", "coral"),
    "mijin": ("maze", "violet"),
}

DEFAULT_BADGE = ("routine", "indigo")


def badge_spec(glyph: str, tone: str | None = None) -> tuple[str, str]:
    """Resolve a glyph name to a known glyph and tone, with a safe fallback."""
    name = glyph if glyph in GLYPH_PATHS else DEFAULT_BADGE[0]
    resolved = tone if tone in TONES else GLYPH_TONES.get(name, DEFAULT_BADGE[1])
    return name, resolved


def step_badge(step_key: str) -> tuple[str, str]:
    glyph, tone = STEP_BADGES.get(step_key, DEFAULT_BADGE)
    return badge_spec(glyph, tone)


def nav_badge(page_key: str) -> tuple[str, str]:
    glyph, tone = NAV_BADGES.get(page_key, DEFAULT_BADGE)
    return badge_spec(glyph, tone)


def spec_icon(key: str) -> str:
    """Glyph name declared by the TaskSpec for a task key, or the routine glyph."""
    try:
        from .tasks import get_spec

        return get_spec(key).icon or "routine"
    except Exception:
        return "routine"


def glyph_markup(name: str, color, stroke_width: float = 2.0) -> str:
    """Full SVG document for badge glyph ``name`` drawn in ``color``."""
    try:
        body = GLYPH_PATHS[name]
    except KeyError:
        raise KeyError(f"unknown badge glyph: {name!r}") from None
    value = QColor(color).name()
    return (
        '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" fill="none" '
        f'stroke="{value}" stroke-width="{stroke_width}" stroke-linecap="round" '
        f'stroke-linejoin="round" color="{value}">{body.replace("currentColor", value)}</svg>'
    )


@lru_cache(maxsize=128)
def _glyph_renderer(name: str, color: str) -> QSvgRenderer:
    return QSvgRenderer(QByteArray(glyph_markup(name, color).encode("utf-8")))


def badge_radius(width: float) -> float:
    return width * 0.27


def paint_badge(painter: QPainter, rect: QRectF, glyph: str, tone: str | None = None) -> None:
    """Paint one badge tile and its glyph into ``rect`` (square)."""
    name, tone_name = badge_spec(glyph, tone)
    background, foreground, border = TONES[tone_name]
    side = min(rect.width(), rect.height())
    radius = badge_radius(side)
    painter.save()
    painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
    painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)
    outline = QRectF(rect.x() + 0.5, rect.y() + 0.5, rect.width() - 1.0, rect.height() - 1.0)
    painter.setPen(QPen(QColor(border), 1.0))
    painter.setBrush(QColor(background))
    painter.drawRoundedRect(outline, max(1.0, radius - 0.5), max(1.0, radius - 0.5))
    inset = side * 0.225
    renderer = _glyph_renderer(name, foreground)
    renderer.render(painter, rect.adjusted(inset, inset, -inset, -inset))
    painter.restore()


class IconBadge(QWidget):
    """Small square widget showing one badge; used in lists, cards and headers."""

    def __init__(self, glyph: str = "routine", size: int = 28, tone: str | None = None, parent=None) -> None:
        super().__init__(parent)
        self._glyph, self._tone = badge_spec(glyph, tone)
        self.setFixedSize(size, size)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)

    def set_badge(self, glyph: str, tone: str | None = None) -> None:
        resolved = badge_spec(glyph, tone)
        if resolved != (self._glyph, self._tone):
            self._glyph, self._tone = resolved
            self.update()

    def paintEvent(self, event) -> None:  # noqa: N802 - Qt API
        painter = QPainter(self)
        paint_badge(painter, QRectF(0, 0, self.width(), self.height()), self._glyph, self._tone)
        painter.end()


class _BadgeIconEngine(QIconEngine):
    """QIcon engine that paints a badge at any requested size and DPR."""

    def __init__(self, glyph: str, tone: str | None = None):
        super().__init__()
        self.glyph, self.tone = badge_spec(glyph, tone)

    def _render(self, size: QSize, scale: float) -> QPixmap:
        side = max(1, min(size.width(), size.height()))
        pixels = max(1, round(side * scale))
        image = QImage(pixels, pixels, QImage.Format.Format_ARGB32_Premultiplied)
        image.fill(Qt.GlobalColor.transparent)
        painter = QPainter(image)
        paint_badge(painter, QRectF(0, 0, pixels, pixels), self.glyph, self.tone)
        painter.end()
        pixmap = QPixmap.fromImage(image)
        pixmap.setDevicePixelRatio(scale)
        return pixmap

    def paint(self, painter, rect, mode, state):
        device = painter.device()
        scale = device.devicePixelRatioF() if device is not None else 1.0
        pixmap = self._render(QSize(max(1, round(rect.width())), max(1, round(rect.height()))), scale)
        painter.save()
        if mode == QIcon.Mode.Disabled:
            painter.setOpacity(painter.opacity() * 0.4)
        painter.drawPixmap(rect, pixmap)
        painter.restore()

    def pixmap(self, size, mode, state):
        result = self._render(size, 1.0)
        return self._disabled(result, mode)

    def scaledPixmap(self, size, mode, state, scale):
        result = self._render(size, scale)
        return self._disabled(result, mode)

    @staticmethod
    def _disabled(pixmap: QPixmap, mode) -> QPixmap:
        if mode != QIcon.Mode.Disabled:
            return pixmap
        image = pixmap.toImage()
        painter = QPainter(image)
        painter.setCompositionMode(QPainter.CompositionMode.CompositionMode_DestinationIn)
        painter.fillRect(image.rect(), QColor(0, 0, 0, 100))
        painter.end()
        result = QPixmap.fromImage(image)
        result.setDevicePixelRatio(pixmap.devicePixelRatio())
        return result

    def clone(self):
        return _BadgeIconEngine(self.glyph, self.tone)


def badge_icon(glyph: str, tone: str | None = None) -> QIcon:
    """QIcon for buttons and actions using the badge painter."""
    return QIcon(_BadgeIconEngine(glyph, tone))


def badge_pixmap(glyph: str, size: int = 28, tone: str | None = None, scale: float = 2.0) -> QPixmap:
    """Standalone pixmap of one badge (for QLabel.setPixmap or previews)."""
    return _BadgeIconEngine(glyph, tone)._render(QSize(size, size), scale)

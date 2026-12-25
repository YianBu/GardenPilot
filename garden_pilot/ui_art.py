"""Scalable line icons and botanical illustrations for the desktop shell."""

from functools import lru_cache

from PySide6.QtCore import Qt
from PySide6.QtGui import QIcon, QPainter, QPixmap
from PySide6.QtSvg import QSvgRenderer

from .ui_theme import ACCENT_HOVER, AMBER_TEXT, BRAND, FAILED, TEXT_SECONDARY, current_theme, ink

_PATHS = {
    "calendar": "M5 5h14q2 0 2 2v12q0 2-2 2H5q-2 0-2-2V7q0-2 2-2M7 3v4m10-4v4M3 10h18m-13 5 3 3 5-5",
    "grid": "M4 4h6v6H4zM14 4h6v6h-6zM4 14h6v6H4zM14 14h6v6h-6z",
    "report": "M4 3v18h17M9 16v-4m5 4V5m5 11V9",
    "log": "M6 3h9l4 4v14H5V3zM14 3v5h5M9 12h6m-6 4h5",
    "test": "M9 3h6m-5 0v7L4 19q-1 2 2 2h12q3 0 2-2l-6-9V3M8 14h8",
    "settings": "M3 7h4m4 0h10M3 17h10m4 0h4M7 7a2 2 0 1 0 4 0 2 2 0 1 0-4 0M13 17a2 2 0 1 0 4 0 2 2 0 1 0-4 0",
    "plus": "M12 4v16M4 12h16",
    "arrow": "M4 12h16m-6-6 6 6-6 6",
    "refresh": "M20 5v6h-6M4 19v-6h6M20 10a8 8 0 0 0-15-2m-1 6a8 8 0 0 0 15 2",
    "client": "M3 4h18v13H3zM12 17v3m-5 0h10",
    "cloud": "M7 18a4.5 4.5 0 0 1-.6-9 6 6 0 0 1 11.5 1.2A4 4 0 1 1 18 18Z",
    "done": "M22 12a10 10 0 1 1-20 0 10 10 0 1 1 20 0M7.5 12l3.2 3.2 6-6.2",
    "pending": "M22 12a10 10 0 1 1-20 0 10 10 0 1 1 20 0M12 6v6l4 2",
    "running": "M21 12a9 9 0 1 1-9-9m0 6v6m4-6v6",
    "failed": "M22 12a10 10 0 1 1-20 0 10 10 0 1 1 20 0M12 7v6m0 4v.1",
    "leaf": "M12 21v-8q0-9 10-10 0 10-10 10m0 4Q2 17 2 8q10 0 10 9",
    "play": "M6 4l13 8-13 8z",
    "stopped": "M5 5h14v14H5z",
    "info": "M22 12a10 10 0 1 1-20 0 10 10 0 1 1 20 0M12 11v6m0-10v.1",
}

STATE_INK = {
    "done": ACCENT_HOVER, "pending": TEXT_SECONDARY, "failed": FAILED[0],
    "running": AMBER_TEXT, "stopped": TEXT_SECONDARY, "info": TEXT_SECONDARY,
}


def glyph(name: str, size: int = 16, color: str = "") -> QPixmap:
    return symbol_pixmap(name, size, ink(color or STATE_INK.get(name, BRAND)))


@lru_cache(maxsize=180)
def symbol_pixmap(name: str, size: int, ink: str) -> QPixmap:
    svg = (
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24">'
        f'<path d="{_PATHS[name]}" fill="none" stroke="{ink}" stroke-width="1.75" '
        'stroke-linecap="round" stroke-linejoin="round"/></svg>'
    )
    pixmap = QPixmap(size * 2, size * 2)
    pixmap.fill(Qt.transparent)
    painter = QPainter(pixmap)
    QSvgRenderer(svg.encode()).render(painter)
    painter.end()
    pixmap.setDevicePixelRatio(2)
    return pixmap


def set_symbol(widget, name: str, size: int = 16, color: str = "") -> None:
    widget._gp_symbol = (name, size, color)
    if hasattr(widget, "setIcon"):
        widget.setIcon(QIcon(glyph(name, max(22, size), color)))
    else:
        widget.setPixmap(glyph(name, size, color))


def _branch(x, y, angle, scale, color, bloom=False):
    parts = [
        f'<g transform="translate({x} {y}) rotate({angle}) scale({scale})" fill="{color}">',
        f'<path d="M0 0Q-16-65 5-133" fill="none" stroke="{color}" stroke-width="1.7"/>',
    ]
    for i in range(7):
        width = (1 - i * 0.06) * (-1 if i % 2 else 1)
        dx = -6 + (i - 3) ** 2 * 0.53
        parts.append(
            f'<g transform="translate({dx} {-10-16*i}) scale({width} {abs(width)})">'
            '<path d="M0 0Q4-32 40-38Q37-8 0 0"/>'
            '<path d="M0 0Q14-21 32-32" fill="none" stroke="#fffdf8" opacity=".48"/></g>'
        )
    if bloom:
        for degree in range(0, 360, 60):
            parts.append(
                '<ellipse cx="5" cy="-145" rx="6" ry="11" fill="#dca554" '
                f'transform="rotate({degree} 5 -133)"/>'
            )
    else:
        parts.append('<path d="M3-122Q-11-148 17-170Q26-148 3-122"/>')
    return "".join(parts) + "</g>"


def illustration(name: str) -> QSvgRenderer:
    from .ui_landscapes import landscape

    theme = current_theme()
    if theme.key != "paper":
        return landscape(theme, name)
    return _paper_art(name)


@lru_cache(maxsize=4)
def _paper_art(name: str) -> QSvgRenderer:
    if name == "rail":
        size = "200 260"
        body = (
            '<circle cx="133" cy="78" r="25" fill="#f2c074"/>'
            '<path d="M28 51q7-4 12 3q6-8 14-5M64 34q6-3 10 3q5-6 11-4" fill="none" stroke="#819379" stroke-width="1.3"/>'
            '<path d="M0 122Q38 89 90 96T200 73V260H0" fill="#e4e8d3"/>'
            '<path d="M0 105Q52 110 94 136T200 150V260H0" fill="#c8d8b7"/>'
            '<path d="M0 179Q36 153 91 135T200 110V260H0" fill="#a0bca0"/>'
            '<path d="M0 195Q120 120 215 148V270H0" fill="#779d80"/>'
            '<path d="M0 166Q51 160 119 203T220 204V260H0" fill="#527c60"/>'
            + _branch(25, 271, 26, 1.11, "#245940")
            + _branch(55, 272, -22, .85, "#397052", True)
            + _branch(83, 276, 49, .68, "#a5bc80")
            + _branch(177, 280, -11, .59, "#335c43", True)
            + _branch(123, 288, 54, .78, "#214e38")
        )
    elif name == "hills":
        size = "974 142"
        body = (
            '<path d="M0 101Q120 140 235 119T442 120T745 114T974 57V142H0" fill="#ccddbb" opacity=".48"/>'
            '<path d="M0 114Q53 135 159 129T423 140T690 137T974 95V142H0" fill="#9aba8a" opacity=".28"/>'
            '<g opacity=".32">'
            + _branch(997, 165, -28, .88, "#6a9165")
            + _branch(968, 158, -64, .55, "#7ba068")
            + _branch(149, 167, -12, .46, "#829e69", True) + "</g>"
        )
    else:
        size = "128 118"
        body = _branch(88, 124, -21, .68, "#719675", name == "left")
        body += _branch(67, 125, 31, .59, "#94a471", name == "right")
    return QSvgRenderer(
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {size}">{body}</svg>'.encode()
    )

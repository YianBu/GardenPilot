"""Scalable line icons and theme-specific marks for the desktop shell."""

from functools import lru_cache

from PySide6.QtCore import Qt
from PySide6.QtGui import QIcon, QPainter, QPixmap
from PySide6.QtSvg import QSvgRenderer

from .ui_landscapes import Landscape, landscape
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


def _daisy(ink: str) -> str:
    petals = "".join(
        f'<ellipse cx="18" cy="6.5" rx="3.35" ry="5.5" transform="rotate({angle} 18 18)"/>'
        for angle in range(0, 360, 45)
    )
    return f'<g fill="{ink}">{petals}<circle cx="18" cy="18" r="4"/></g>'


def _blossom(mono: str) -> str:
    petals = []
    for i, tint in enumerate(("#D7527E", "#EA85A5", "#D45987", "#B9396B", "#EF95AC")):
        petals.append(
            f'<g transform="rotate({i * 72} 18 18)">'
            f'<path fill="{mono or tint}" d="M18 14C12 12 9 4 15.5 1L18 4L20.5 1C27 4 24 12 18 14Z"/>'
        )
        if not mono:
            petals.append('<path fill="#AA305D" d="M18 18Q15 14 18 8Q21 14 18 18Z"/>')
        petals.append('</g>')
    return "".join(petals) + f'<circle cx="18" cy="18" r="2.6" fill="{mono or "#FFD583"}"/>'


def _sailboat(mono: str) -> str:
    sky = "" if mono else '<circle cx="28" cy="8" r="5" fill="#FFB644"/>'
    return sky + (
        f'<path fill="{mono or "#146598"}" d="M18 1C15 10 10 16 3 22Q10 20 18 22Z"/>'
        f'<path fill="{mono or "#39ABD4"}" d="M21 7Q29 12 32 21Q26 20 21 22Z"/>'
        f'<path fill="{mono or "#113F66"}" d="M1 24Q18 27 35 23Q31 29 26 30H9Q4 29 1 24Z"/>'
        f'<path fill="{mono or "#228EB8"}" d="M3 34Q10 30 18 32T33 32Q28 36 18 34T3 34Z"/>'
    )


@lru_cache(maxsize=24)
def _brand_mark(key: str, size: int, mono: str = "") -> QPixmap:
    """Full colour on the rail, single-ink silhouettes for the harvest seals."""
    shapes = {
        "paper": _daisy(mono) if mono else (
            '<circle cx="10" cy="6" r="4.5" fill="#E8A03C"/>'
            '<path fill="#387553" d="M17 26C4 26 2 18 2 12Q17 12 17 26"/>'
            '<path fill="#78A657" d="M18 21Q15 5 34 4Q34 21 18 21"/>'
            '<path d="M17 33Q15 20 27 11M17 28Q14 22 8 18" fill="none" stroke="#225B3F" stroke-width="2.2" stroke-linecap="round"/>'
        ),
        "sakura": _blossom(mono),
        "coast": _sailboat(mono),
        "moon": (
            f'<path d="M20 2A16 16 0 1 0 34 22A14 14 0 0 1 20 2" fill="{mono or "#FDE0A0"}"/>'
            f'<path d="M27 3Q28 10 34 11Q28 12 27 19Q26 12 20 11Q26 10 27 3Z" fill="{mono or "#95DFB3"}"/>'
        ),
        "orbit": (
            f'<g transform="rotate(-23 18 18)" fill="{mono}">'
            '<path d="M6 14.5A12.5 12.5 0 0 1 30 14.5ZM6 22A12.5 12.5 0 0 0 30 22Z"/>'
            '<ellipse cx="18" cy="18.2" rx="19" ry="1.7"/></g>'
        ) if mono else (
            '<g transform="translate(18 18) rotate(-25)">'
            '<ellipse rx="18" ry="3.9" fill="none" stroke="#A493ED" stroke-width="2"/>'
            '<circle r="12" fill="#977FE5"/>'
            '<path d="M-12 0Q0 4 12 0A12 12 0 0 0-12 0" fill="#E3B9FF"/>'
            '<path d="M-18 0A18 3.9 0 0 0 18 0" fill="none" stroke="#FFF0FF" stroke-width="2.4"/></g>'
            '<circle cx="4" cy="6" r="1.8" fill="#FFDF97"/>'
        ),
        "amber": (
            f'<path d="M6 15A12 12 0 0 1 30 15Z" fill="{mono or "#FFC15B"}"/>'
            f'<path d="M2 17L18 25L34 17M2 24L18 32L34 24" stroke="{mono or "#EF9A26"}" stroke-width="2.8" fill="none"/>'
        ),
    }
    svg = f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 36 36">{shapes[key]}</svg>'
    pixmap = QPixmap(size * 2, size * 2)
    pixmap.fill(Qt.transparent)
    with QPainter(pixmap) as painter:
        painter.setRenderHint(QPainter.Antialiasing)
        QSvgRenderer(svg.encode()).render(painter)
    pixmap.setDevicePixelRatio(2)
    return pixmap


def glyph(name: str, size: int = 16, color: str = "") -> QPixmap:
    if name == "brand":
        return _brand_mark(current_theme().key, size)
    if name == "harvest":
        return _brand_mark(current_theme().key, size, color or ink(BRAND))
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


def illustration(name: str) -> Landscape:
    return landscape(current_theme(), name)

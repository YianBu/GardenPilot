"""Theme illustrations and ambient motion at the foot of the navigation rail."""

from math import cos, pi, sin, tau

from PySide6.QtCore import QElapsedTimer, QPointF, QRectF, Qt, QTimer
from PySide6.QtGui import QColor, QPainter, QPainterPath, QPen, QPixmap, QRadialGradient
from PySide6.QtWidgets import QPushButton, QWidget

from .ui_art import glyph, illustration
from .ui_theme import current_theme


class RailButton(QPushButton):
    """Native checkable navigation, with a fixed icon and text column."""

    def __init__(self, text, symbol):
        super().__init__(text)
        self.symbol = symbol
        self.setObjectName("nav")
        self.setFixedHeight(44)
        self.setCheckable(True)
        self.setCursor(Qt.PointingHandCursor)

    def paintEvent(self, event):
        theme = current_theme()
        active = self.isChecked()
        color = theme.heading if active else theme.text
        with QPainter(self) as p:
            p.setRenderHint(QPainter.Antialiasing)
            bounds = QRectF(self.rect()).adjusted(1, 1, -1, -1)
            radius = min(12, theme.radius)
            focused = self.hasFocus() and self.window().testAttribute(Qt.WA_KeyboardFocusChange)
            p.setPen(QPen(QColor(theme.accent), 1) if focused else Qt.NoPen)
            fill = theme.soft if active or self.isDown() else theme.layer if self.underMouse() else Qt.transparent
            p.setBrush(QColor(fill))
            p.drawRoundedRect(bounds, radius, radius)
            if active:
                p.setPen(Qt.NoPen)
                p.setBrush(QColor(theme.accent))
                p.drawRoundedRect(QRectF(5, 12, 3, 20), 1.5, 1.5)
            p.drawPixmap(18, 12, glyph(self.symbol, 20, theme.accent if active else theme.muted))
            font = self.font()
            font.setBold(active)
            p.setFont(font)
            p.setPen(QColor(color))
            p.drawText(self.rect().adjusted(51, 0, -12, 0), Qt.AlignVCenter | Qt.AlignLeft, self.text())


def _garden(p, t):
    # Small disturbances on the pond, below the bridge and beside the lotus.
    p.setBrush(Qt.NoBrush)
    p.setPen(QPen(QColor("#FFFAE3"), 1.1))
    for x, y, delay in ((70, 202, .1), (120, 213, .48), (143, 193, .8)):
        u = (t * 2 + delay) % 1
        p.setOpacity(.9 * sin(pi * u))
        p.drawEllipse(QPointF(x, y), 2 + 20 * u, .6 + 4 * u)
        if u > .28:
            p.drawEllipse(QPointF(x, y), 15 * (u - .28), 3 * (u - .28))
    p.setPen(Qt.NoPen)
    p.setBrush(QColor("#668659"))
    leaf = QPainterPath()
    leaf.moveTo(-6, 0)
    leaf.quadTo(0, -4, 6, 0)
    leaf.quadTo(0, 2, -6, 0)
    for i in range(2):
        u = (t + i * .48) % 1
        p.save()
        p.setOpacity(.74 * sin(pi * u))
        p.translate(177 - 96 * u + 13 * sin(tau * u * 2 + i), 44 + 94 * u)
        p.rotate(20 + 67 * sin(tau * u * 2 + i))
        p.drawPath(leaf)
        p.restore()


def _petals(p, t):
    petal = QPainterPath()
    petal.moveTo(0, 5)
    petal.cubicTo(-5, 1, -3, -4, -1, -5)
    petal.lineTo(0, -3)
    petal.lineTo(1, -5)
    petal.cubicTo(4, -4, 5, 1, 0, 5)
    p.setPen(Qt.NoPen)
    for i in range(10):
        u = (t * (1 + i % 2) + i * .37) % 1
        swing = tau * (u * 1.6 + i * .25)
        p.save()
        p.setOpacity(.88 * sin(pi * u) ** .55)
        p.translate(37 + (i * 71) % 163 - 53 * u + 12 * sin(swing), 25 + 194 * u)
        p.rotate(360 * u + 50 * cos(swing) + i * 43)
        p.scale(.32 + .68 * abs(cos(swing)), .64 + .15 * (i % 3))
        p.setBrush(QColor(("#E35A85", "#FFF6F0", "#F290AD")[i % 3]))
        p.drawPath(petal)
        p.restore()


def _waves(p, t):
    p.setBrush(Qt.NoBrush)
    for i in range(3):
        u = (2 * t + i / 3) % 1
        y = 202 + 21 * u
        wave = QPainterPath(QPointF(-3, y - 8))
        wave.cubicTo(45, y + 5, 142, y + 4, 201, y - 12)
        p.setPen(QPen(QColor("#F6FFFE"), .7 + u))
        p.setOpacity(.85 * sin(pi * u))
        p.drawPath(wave)
    for i in range(9):
        u = (t * 3 + i * .38) % 1
        x = (14 + 41 * i) % 184 + 8 * u
        y = 202 + i % 5 * 2 if 55 < x < 125 else 178 + i % 5 * 5
        p.setOpacity(sin(pi * u))
        p.setPen(QPen(QColor("#FFF9CA"), 1.4, Qt.SolidLine, Qt.RoundCap))
        p.drawLine(QPointF(x, y), QPointF(x + 11 * sin(pi * u), y))


def _glow(p, x, y, tint, radius):
    color = QColor(tint)
    center = QPointF(x, y)
    glow = QRadialGradient(center, radius)
    glow.setColorAt(0, color)
    color.setAlpha(0)
    glow.setColorAt(1, color)
    p.setPen(Qt.NoPen)
    p.setBrush(glow)
    p.drawEllipse(center, radius, radius)
    p.setBrush(QColor("#FFFDDF"))
    p.drawEllipse(center, 1.45, 1.45)


def _fireflies(p, t):
    for i in range(9):
        angle = tau * (t + i * .14)
        x = 14 + (i * 53) % 170 + 10 * sin(angle)
        y = 135 + (i * 41) % 87 + 6 * cos(2 * angle + i)
        p.setOpacity(.15 + .8 * (.5 + .5 * sin(2 * angle + i)) ** 2)
        _glow(p, x, y, "#F5F589", 6 + i % 4)


def _stars(p, t):
    for i in range(8):
        x, y = 11 + (i * 47) % 177, 48 + (i * 29) % 72
        strength = (.5 + .5 * sin(tau * 2 * t + 4 * i)) ** 3
        p.setOpacity(strength)
        p.setPen(QPen(QColor("#F6E4FF"), 1))
        p.drawLine(x - 2, y, x + 2, y)
        p.drawLine(x, y - 3, x, y + 3)
    u = ((2 * t) % 1) * 3
    if u < 1:
        x, y = (190 if t < .5 else 125) - 110 * u, 44 + 55 * u
        for j in range(20):
            p.setOpacity((1 - j / 20) * sin(pi * u))
            p.setPen(QPen(QColor("#E7D4FF"), 1.4))
            p.drawLine(QPointF(x + 2 * j, y - j), QPointF(x + 2 * j + 2, y - j - 1))
        p.setOpacity(sin(pi * u))
        _glow(p, x, y, "#EDDCFF", 5)


def _signal(p, t):
    # Follow the existing gold ridge in the amber illustration.
    ridge = QPainterPath(QPointF(-4, 154))
    for x, y in ((21, 140), (55, 161), (69, 158), (93, 177), (137, 148),
                 (150, 153), (175, 131), (199, 147)):
        ridge.lineTo(x, y)
    for j in range(20, -1, -1):
        u = (2 * t - .005 * j) % 1
        dot = ridge.pointAtPercent(u)
        p.setOpacity((1 - j / 21) * .9)
        if j == 0:
            _glow(p, dot.x(), dot.y(), "#FFAE32", 8)
        else:
            p.setPen(QPen(QColor("#FFE999"), 1.9))
            p.drawPoint(dot)


_EFFECTS = {"paper": _garden, "sakura": _petals, "coast": _waves,
            "moon": _fireflies, "orbit": _stars, "amber": _signal}


class RailGardenArt(QWidget):
    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.setObjectName("railArt")
        self.setFixedHeight(236)
        self.setAttribute(Qt.WA_TransparentForMouseEvents, True)
        self._enabled = False
        self._cache_key = None
        self._clock = QElapsedTimer()
        self._timer = QTimer(self)
        self._timer.setInterval(50)
        self._timer.timeout.connect(self.update)

    def set_ambient(self, enabled: bool):
        self._enabled = enabled
        self._sync_timer()

    def _sync_timer(self):
        play = self._enabled and self.isVisible() and not self.window().isMinimized()
        if play == self._timer.isActive():
            return
        if play:
            self._clock.start()
            self._timer.start()
        else:
            self._timer.stop()
        self.update()

    def showEvent(self, event):
        super().showEvent(event)
        self._sync_timer()

    def hideEvent(self, event):
        self._timer.stop()
        super().hideEvent(event)

    def paintEvent(self, event):
        key = current_theme().key
        dpr = self.devicePixelRatioF()
        cache_key = (key, self.size(), dpr)
        if self._cache_key != cache_key:
            self._backdrop = QPixmap(self.size() * dpr)
            self._backdrop.setDevicePixelRatio(dpr)
            self._backdrop.fill(Qt.transparent)
            with QPainter(self._backdrop) as background:
                illustration("rail").render(background, QRectF(self.rect()))
            self._cache_key = cache_key
        with QPainter(self) as painter:
            painter.drawPixmap(0, 0, self._backdrop)
            if self._timer.isActive() and key in _EFFECTS:
                painter.setRenderHint(QPainter.Antialiasing)
                painter.scale(self.width() / 198, self.height() / 236)
                _EFFECTS[key](painter, self._clock.elapsed() % 8000 / 8000)

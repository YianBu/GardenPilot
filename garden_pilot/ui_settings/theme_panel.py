"""One-click theme selection with local vector previews."""

from PySide6.QtCore import QRectF, QSize, Qt, Signal
from PySide6.QtGui import QColor, QFont, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import (
    QAbstractButton, QButtonGroup, QGridLayout, QHBoxLayout, QLabel,
    QPushButton, QSizePolicy, QVBoxLayout, QWidget,
)

from ..themes import DEFAULT_THEME, THEMES, Theme, theme_for
from ..ui_landscapes import landscape
from ..ui_theme import current_theme


class ThemeCard(QAbstractButton):
    def __init__(self, theme: Theme):
        super().__init__()
        self.theme = theme
        self.setCheckable(True)
        self.setText(theme.name)
        self.setAccessibleName(theme.name)
        self.setAccessibleDescription(theme.description)
        self.setCursor(Qt.PointingHandCursor)
        self.setFocusPolicy(Qt.StrongFocus)
        self.setMinimumHeight(188)
        self.setMaximumHeight(275)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)

    def sizeHint(self):
        return QSize(280, 214)

    def paintEvent(self, event):
        style = self.theme
        host = current_theme()
        selected = self.isChecked()
        hover = self.underMouse() or self.hasFocus()
        rect = QRectF(self.rect()).adjusted(2, 2, -2, -2)
        radius = min(style.radius, 15)
        with QPainter(self) as painter:
            painter.setRenderHint(QPainter.Antialiasing)
            clip = QPainterPath()
            clip.addRoundedRect(rect, radius, radius)
            painter.setClipPath(clip)
            painter.fillRect(rect, QColor(style.card))
            hero = rect.adjusted(0, 0, 0, -80)
            painter.setClipRect(hero, Qt.IntersectClip)
            # Crop from the centre, keeping circular suns and planets round.
            scale = max(hero.width() / 320, hero.height() / 135)
            frame = QRectF(0, 0, 320 * scale, 135 * scale)
            frame.moveCenter(hero.center())
            landscape(style, "preview").render(painter, frame)
            painter.setClipping(False)
            edge = host.accent if selected or hover else host.line
            painter.setPen(QPen(QColor(edge), 3 if selected else 1.6 if hover else 1))
            painter.drawPath(clip)

            font = QFont(style.font)
            font.setPixelSize(18)
            font.setBold(True)
            painter.setFont(font)
            painter.setPen(QColor(style.heading))
            painter.drawText(20, self.height() - 48, style.name)
            font = QFont("Microsoft YaHei UI")
            font.setPixelSize(13)
            painter.setFont(font)
            painter.setPen(QColor(style.muted))
            painter.drawText(20, self.height() - 22, style.description)
            painter.setPen(Qt.NoPen)
            for index, color in enumerate((style.highlight, style.accent, style.soft)):
                painter.setBrush(QColor(color))
                painter.drawEllipse(QRectF(self.width() - 74 + index * 20, self.height() - 61, 13, 13))
            if selected:
                x = self.width() - 28
                painter.setPen(QPen(QColor("#FFFFFF"), 2))
                painter.setBrush(QColor(host.button))
                painter.drawEllipse(QRectF(x - 13, 13, 26, 26))
                painter.drawLine(x - 5, 26, x - 1, 30)
                painter.drawLine(x - 1, 30, x + 6, 22)
            if self.hasFocus():
                painter.setBrush(Qt.NoBrush)
                painter.setPen(QPen(QColor(host.accent), 1, Qt.DotLine))
                painter.drawRoundedRect(rect.adjusted(4, 4, -4, -4), radius, radius)


class ThemePanel(QWidget):
    requested = Signal(str)

    def __init__(self, key: str):
        super().__init__()
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 6, 6, 6)
        layout.setSpacing(12)
        header = QHBoxLayout()
        title = QLabel("界面主题")
        title.setObjectName("scheduleSection")
        header.addWidget(title)
        self.status = QLabel()
        self.status.setTextFormat(Qt.PlainText)
        self.status.setObjectName("paperHint")
        self.status.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
        self.status.setWordWrap(True)
        header.addWidget(self.status, 1)
        self.reset = QPushButton("恢复默认主题")
        self.reset.setObjectName("paperLink")
        self.reset.clicked.connect(lambda: self.requested.emit(DEFAULT_THEME))
        header.addWidget(self.reset)
        layout.addLayout(header)
        grid = QGridLayout()
        grid.setSpacing(15)
        self.group = QButtonGroup(self)
        self.cards = {}
        for i, theme in enumerate(THEMES.values()):
            card = ThemeCard(theme)
            self.cards[theme.key] = card
            self.group.addButton(card)
            grid.addWidget(card, i // 3, i % 3)
        self.group.buttonClicked.connect(lambda card: self.requested.emit(card.theme.key))
        layout.addLayout(grid, 1)
        self.set_current(key)

    def set_current(self, key, error=""):
        theme = theme_for(key)
        self.cards[theme.key].setChecked(True)
        self.status.setText(error or f"当前使用「{theme.name}」。选择后立即生效并自动保存。")
        self.reset.setVisible(theme.key != DEFAULT_THEME)
        self.update()

"""One-click theme selection with local vector previews."""

from PySide6.QtCore import QRectF, QSize, Qt, Signal
from PySide6.QtGui import QColor, QFont, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import (
    QAbstractButton, QButtonGroup, QCheckBox, QGridLayout, QHBoxLayout, QLabel,
    QPushButton, QSizePolicy, QVBoxLayout, QWidget,
)

from ..themes import DEFAULT_THEME, THEMES, Theme, theme_for
from ..ui_landscapes import landscape
from ..ui_common import HarvestStamp
from ..ui_theme import current_theme, motion_enabled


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
        return QSize(280, 196)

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

    def __init__(self, key: str, interface_motion: bool = True, ambient_motion: bool = True):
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
        motion = QHBoxLayout()
        self.motion_check = QCheckBox("界面动效")
        self.motion_check.setChecked(interface_motion)
        self.motion_check.setToolTip("切换后立即保存。系统开启减少动态效果时，界面始终使用静态反馈。")
        motion.addWidget(self.motion_check)
        self.ambient_check = QCheckBox("侧栏环境动效")
        self.ambient_check.setChecked(ambient_motion)
        self.ambient_check.setToolTip("随主题切换。任务运行、窗口隐藏或最小化时暂停。")
        motion.setSpacing(14)
        motion.addWidget(self.ambient_check)
        self.motion_hint = QLabel()
        self.motion_hint.setObjectName("paperHint")
        self.motion_hint.setWordWrap(True)
        motion.addWidget(self.motion_hint, 1)
        self.preview_button = QPushButton("预览盖章")
        self.preview_button.setObjectName("ghost")
        self.preview_button.clicked.connect(self._preview_imprint)
        motion.addWidget(self.preview_button)
        self.preview_stamp = HarvestStamp("", "", -8)
        self.preview_stamp.setFixedSize(82, 68)
        self.preview_stamp.setFocusPolicy(Qt.NoFocus)
        self.preview_stamp.setAttribute(Qt.WA_TransparentForMouseEvents)
        self.preview_stamp.set_state("done")
        motion.addWidget(self.preview_stamp)
        layout.addLayout(motion)
        self.motion_check.toggled.connect(self._sync_motion)
        self.set_current(key)

    def _sync_motion(self):
        enabled = self.motion_check.isChecked()
        available = enabled and motion_enabled()
        self.preview_button.setEnabled(available)
        self.ambient_check.setEnabled(available)
        if not enabled:
            self.motion_hint.setText("已关闭全部动效。开启后恢复原来的侧栏偏好。")
        elif not available:
            self.motion_hint.setText("系统已启用减少动态效果，当前使用静态反馈。")
        else:
            self.motion_hint.setText("界面动效包括卡片悬停、步骤进度和盖章。侧栏动效在任务运行时暂停。")

    def _preview_imprint(self):
        self.preview_stamp.set_state("pending")
        self.preview_stamp.set_state("done")

    def set_current(self, key, error=""):
        theme = theme_for(key)
        self._sync_motion()
        self.cards[theme.key].setChecked(True)
        self.status.setText(error or f"当前使用「{theme.name}」。选择后立即生效并自动保存。")
        self.reset.setVisible(theme.key != DEFAULT_THEME)
        self.update()

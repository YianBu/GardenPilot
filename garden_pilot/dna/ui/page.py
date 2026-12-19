"""二重螺旋（DNA）· 每日 / 周常分段页。"""

from __future__ import annotations

from PySide6.QtCore import QSize, Qt, Signal
from PySide6.QtWidgets import (
    QButtonGroup,
    QFrame,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

from ...ui_icons import badge_icon
from ...ui_theme import page_qss
from .run import DnaDailyRunPage
from .task_pages import DnaWeeklyPage


class DnaPage(QWidget):
    """二重螺旋（DNA）· 每日/周常分段页与统一任务信号。"""

    run_requested = Signal(object)
    stop_requested = Signal(object)
    snapshot_requested = Signal(object)

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.setObjectName("dnaPage")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self.setStyleSheet(page_qss("dnaPage"))
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(10)

        tab_frame = QFrame()
        tab_frame.setObjectName("dnaTabs")
        bar = QHBoxLayout(tab_frame)
        bar.setContentsMargins(0, 0, 0, 0)
        bar.setSpacing(4)
        self.tabs = QButtonGroup(self)
        self.tabs.setExclusive(True)
        self.tab_buttons: list[QPushButton] = []
        for index, (label, glyph, tone) in enumerate(
            (("每日任务", "routine", "indigo"), ("周常任务", "arch", "teal"))
        ):
            button = QPushButton(label)
            button.setObjectName("segment")
            button.setIcon(badge_icon(glyph, tone))
            button.setIconSize(QSize(18, 18))
            button.setCheckable(True)
            button.setCursor(Qt.CursorShape.PointingHandCursor)
            self.tabs.addButton(button, index)
            self.tab_buttons.append(button)
            bar.addWidget(button)
        self.tab_buttons[0].setChecked(True)
        self.tabs.idClicked.connect(self.show_tab)
        bar.addSpacing(8)
        hint = QLabel("每日任务自动启动云游戏；周常任务自动完成迷津。")
        hint.setObjectName("hint")
        bar.addWidget(hint)
        bar.addStretch(1)
        layout.addWidget(tab_frame)

        self.stack = QStackedWidget()
        self.daily = DnaDailyRunPage()
        self.weekly = DnaWeeklyPage()
        for board in (self.daily, self.weekly):
            board.run_requested.connect(self.run_requested.emit)
            board.stop_requested.connect(self.stop_requested.emit)
            board.snapshot_requested.connect(self.snapshot_requested.emit)
            self.stack.addWidget(board)
        self.panels = [self.daily, self.weekly]
        self.current_board = self.daily
        layout.addWidget(self.stack, 1)

    def show_tab(self, index: int) -> None:
        self.stack.setCurrentIndex(index)
        if 0 <= index < len(self.tab_buttons):
            self.tab_buttons[index].setChecked(True)
        if 0 <= index < len(self.panels):
            self.current_board = self.panels[index]

    def current_index(self) -> int:
        return self.stack.currentIndex()

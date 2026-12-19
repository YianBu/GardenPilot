"""异环（NTE）· 每日 / 周常 / 羁遇赠礼 / 角色中心分段页。"""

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
from .daily import NteDailyPage
from .gift import NteGiftPanel
from .weekly import NteWeeklyPage


class NtePage(QWidget):
    """异环（NTE）· 四个配置分段与统一任务信号。"""

    run_requested = Signal(object)
    stop_requested = Signal(object)
    snapshot_requested = Signal(object)

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.setObjectName("ntePage")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self.setStyleSheet(page_qss("ntePage"))
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(10)

        tab_frame = QFrame()
        tab_frame.setObjectName("nteTabs")
        bar = QHBoxLayout(tab_frame)
        bar.setContentsMargins(0, 0, 0, 0)
        bar.setSpacing(4)
        self.tabs = QButtonGroup(self)
        self.tabs.setExclusive(True)
        self.tab_buttons: list[QPushButton] = []
        for index, (label, glyph, tone) in enumerate(
            (
                ("每日任务", "routine", "indigo"),
                ("周常任务", "arch", "teal"),
                ("羁遇赠礼", "gift", "pink"),
                ("角色中心", "user", "indigo"),
            )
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
        hint = QLabel("每日任务按勾选执行；周常任务点选后在右侧调整设置；羁遇赠礼和角色中心用于配置。")
        hint.setObjectName("hint")
        bar.addWidget(hint)
        bar.addStretch(1)
        layout.addWidget(tab_frame)

        self.stack = QStackedWidget()
        self.daily = NteDailyPage()
        self.weekly = NteWeeklyPage()
        self.gift = NteGiftPanel()
        self._character_center = None
        self._character_center_placeholder = QWidget()
        for board in (self.daily, self.weekly, self.gift):
            board.run_requested.connect(self.run_requested.emit)
            board.stop_requested.connect(self.stop_requested.emit)
            board.snapshot_requested.connect(self.snapshot_requested.emit)
            self.stack.addWidget(board)
        self.stack.addWidget(self._character_center_placeholder)
        self.panels = [self.daily, self.weekly, self.gift]
        self.current_board = self.daily
        layout.addWidget(self.stack, 1)

    @property
    def character_center(self):
        """Build the character center only when its tab is first opened."""
        if self._character_center is None:
            from .character_center import NteCharacterCenterPanel

            panel = NteCharacterCenterPanel()
            index = self.stack.indexOf(self._character_center_placeholder)
            self.stack.insertWidget(index, panel)
            self.stack.removeWidget(self._character_center_placeholder)
            self._character_center_placeholder.deleteLater()
            self._character_center = panel
        return self._character_center

    def show_tab(self, index: int) -> None:
        self.stack.setCurrentIndex(index)
        if 0 <= index < len(self.tab_buttons):
            self.tab_buttons[index].setChecked(True)
        if 0 <= index < len(self.panels):
            self.current_board = self.panels[index]
            if index == 2:
                self.panels[2].profiles_widget.refresh()
        elif index == 3:
            self.character_center.refresh()

    def current_index(self) -> int:
        return self.stack.currentIndex()

"""鸣潮（WW）· 每日任务与周常任务页面。"""

from __future__ import annotations

from PySide6.QtCore import QSize, Qt
from PySide6.QtWidgets import (
    QButtonGroup,
    QCheckBox,
    QFrame,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

from ..ui_common import WeeklyTasksPage
from ..ui_icons import badge_icon
from ..ui_theme import page_qss
from .daily_page import WwDailyPage

__all__ = ["WwDailyPage", "WwPage", "WwWeeklyPage"]


class WwWeeklyPage(WeeklyTasksPage):
    """鸣潮（WW）· 周常任务页，沿用 NTE 的任务列表与设置布局。"""

    game_key = "wuthering"
    TASKS = (
        ("garden", "鸣潮-周常乐园", "自动完成周常乐园并领取每周积分奖励。"),
    )

    def __init__(self, parent=None) -> None:
        # These controls are visible in the weekly task settings page and are
        # read by the shared start() contract.
        self.ocr_check = QCheckBox()
        self.ocr_check.setChecked(True)
        self.foreground_check = QCheckBox()
        self.foreground_check.setChecked(False)
        self._garden_exit = QCheckBox()
        self._garden_exit.setChecked(False)
        super().__init__(parent)

    def _build_settings_page(self, key: str) -> QWidget:
        page = QWidget()
        layout = QVBoxLayout(page)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(10)
        layout.addWidget(
            self._setting_row(
                "进度判断",
                "默认开启 OCR 识别进度；关闭后按固定流程执行。",
                self.ocr_check,
            )
        )
        layout.addWidget(
            self._setting_row(
                "点击方式",
                "默认后台点击；开启后需要鸣潮窗口保持前台。",
                self.foreground_check,
            )
        )
        layout.addWidget(
            self._setting_row(
                "完成后退出",
                "任务结束后关闭鸣潮游戏。",
                self._garden_exit,
            )
        )
        note = QLabel(
            "周常乐园会从大世界进入乐园页面，完成每周挑战并领取积分奖励。"
            "任务行会显示今天的运行结果，运行日志在页面底部。"
        )
        note.setObjectName("hint")
        note.setWordWrap(True)
        layout.addWidget(note)
        layout.addStretch(1)
        return page

    def _reset_task(self, key: str) -> None:
        self.ocr_check.setChecked(True)
        self.foreground_check.setChecked(False)
        self._garden_exit.setChecked(False)

    @property
    def exit_after_check(self):
        return self._garden_exit


class WwPage(QWidget):
    """鸣潮（WW）· 每日任务 / 周常任务分段页。"""

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.setObjectName("wwPage")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self.setStyleSheet(page_qss("wwPage"))
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(10)

        tab_frame = QFrame()
        tab_frame.setObjectName("wwTabs")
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
        hint = QLabel("每日任务按完整流程执行；周常任务点选后在右侧调整设置。")
        hint.setObjectName("hint")
        bar.addWidget(hint)
        bar.addStretch(1)
        layout.addWidget(tab_frame)

        self.stack = QStackedWidget()
        self.daily = WwDailyPage()
        self.stack.addWidget(self.daily)
        self.weekly = WwWeeklyPage()
        self.stack.addWidget(self.weekly)
        layout.addWidget(self.stack, 1)

    def show_tab(self, index: int) -> None:
        self.stack.setCurrentIndex(index)
        if 0 <= index < len(self.tab_buttons):
            self.tab_buttons[index].setChecked(True)

    def current_index(self) -> int:
        return self.stack.currentIndex()

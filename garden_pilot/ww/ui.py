"""鸣潮（WW）· 每日任务、周常任务与杂项页面。"""

from __future__ import annotations

from PySide6.QtWidgets import (
    QCheckBox,
    QLabel,
    QVBoxLayout,
    QWidget,
)

from ..ui_common import SegmentedGamePage, WeeklyTasksPage
from .daily_page import WwDailyPage
from .misc_page import WwMiscPage

__all__ = ["WwDailyPage", "WwMiscPage", "WwPage", "WwWeeklyPage"]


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


class WwPage(SegmentedGamePage):
    """鸣潮（WW）· 日常任务 / 周常任务 / 杂项分段页。

    鸣潮每日走独立引擎线程、周常走通用 Worker，因此页面本身不跟踪当前任务板，
    主任务板固定为周常页；每日页的信号由模块 ``build_page`` 单独接线。
    """

    tracks_current_board = False

    def __init__(self, parent=None) -> None:
        super().__init__("wwPage", "wwTabs", parent)
        self.daily = WwDailyPage()
        self.weekly = WwWeeklyPage()
        self.misc = WwMiscPage()
        self.add_tab("日常任务", self.daily)
        self.add_tab("周常任务", self.weekly)
        self.add_tab("杂项", self.misc, board=False)
        self.primary_board = self.weekly
        self.finish_tabs()

"""白银之城（SP）· 周常任务页（咖啡工坊，每周一执行）。"""

from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QScrollArea, QVBoxLayout, QWidget

from ...ui_common import WeeklyTasksPage
from .coffee import SpCoffeeSettings


class SpWeeklyPage(WeeklyTasksPage):
    """白银之城（SP）· 周常任务页。"""

    game_key = "sp"
    TASKS = (
        (
            "sp_coffee",
            "白银之城-咖啡工坊",
            "从周一起随每日检查，领取至剩余行程不足 20。本周未完成的项目次日再查。",
        ),
    )
    TASK_PAGE = {"sp_coffee": 0}
    SECTION_TITLE = "周常任务"
    SECTION_HINT = "本周完成后自动跳过。点击任务调整设置，点右侧 ▶ 直接运行。"

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.reset_button.setVisible(False)

    def _build_settings_page(self, key: str) -> QWidget:
        content = QWidget()
        layout = QVBoxLayout(content)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(10)
        self.coffee_settings = SpCoffeeSettings()
        layout.addWidget(self.coffee_settings)
        layout.addStretch(1)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        scroll.setWidget(content)
        return scroll

    def _reset_task(self, key: str) -> None:
        return None

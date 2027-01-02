"""白银之城（SP）· 周常任务页（咖啡工坊 / 希尔伯特旅馆）。"""

from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QScrollArea, QVBoxLayout, QWidget

from ...ui_common import WeeklyTasksPage
from .coffee import SpCoffeeSettings
from .hotel import SpHotelSettings


class SpWeeklyPage(WeeklyTasksPage):
    """白银之城（SP）· 周常任务页。

    重案回顾（每周最多 3 次）已移到每日主任务（每日任务页），不在周常页重复列出。
    """

    game_key = "sp"
    TASKS = (
        (
            "sp_coffee",
            "白银之城-咖啡工坊",
            "从周一起随每日检查，按当前关实际标价领取至剩余空闲行程不足单笔消耗。本周未完成的项目次日再查。",
        ),
        (
            "sp_hotel",
            "白银之城-旅馆",
            "希尔伯特旅馆支持手动、周常和周常+日常模式。登记前可按配置自选两个通关奖励，"
            "入场前确认精力不足 60 时跳过，宝箱按实时精力自动领奖。",
        ),
    )
    TASK_PAGE = {"sp_coffee": 0, "sp_hotel": 1}
    SECTION_TITLE = "周常任务"
    SECTION_HINT = "本周完成后自动跳过。点击任务调整设置，点右侧 ▶ 直接运行。"

    def __init__(self, parent=None) -> None:
        self.pages: dict[str, QWidget] = {}
        super().__init__(parent)
        self.reset_button.setVisible(False)

    def _build_settings_page(self, key: str) -> QWidget:
        content = QWidget()
        layout = QVBoxLayout(content)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(10)
        if key == "sp_hotel":
            self.hotel_settings = SpHotelSettings()
            layout.addWidget(self.hotel_settings)
            self.pages[key] = self.hotel_settings
        else:
            self.coffee_settings = SpCoffeeSettings()
            layout.addWidget(self.coffee_settings)
            self.pages[key] = self.coffee_settings
        layout.addStretch(1)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        scroll.setWidget(content)
        return scroll

    def _reset_task(self, key: str) -> None:
        return None

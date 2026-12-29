"""蓝色星原（AP）· 每日 / 周常 / 家园 分段页。"""

from __future__ import annotations

from ...ui_common import SegmentedGamePage
from .daily import ApDailyRunPage
from .home import ApHomePage
from .weekly import ApWeeklyPage


class ApPage(SegmentedGamePage):
    """蓝色星原（AP）· 每日任务 / 周常任务 / 家园（大模块）分段页。"""

    def __init__(self, parent=None) -> None:
        super().__init__("apPage", "apTabs", parent)
        self.daily = ApDailyRunPage()
        self.weekly = ApWeeklyPage()
        self.home = ApHomePage()
        self.add_tab("日常任务", self.daily)
        self.add_tab("周常任务", self.weekly)
        self.add_tab("家园", self.home)
        self.weekly.daily_requested.connect(lambda: self.show_tab(self.stack.indexOf(self.daily)))
        self.weekly.home_requested.connect(lambda: self.show_tab(self.stack.indexOf(self.home)))
        self.primary_board = self.daily
        self.finish_tabs()

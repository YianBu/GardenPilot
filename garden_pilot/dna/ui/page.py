"""二重螺旋（DNA）· 每日 / 周常分段页。"""

from __future__ import annotations

from ...ui_common import SegmentedGamePage
from .run import DnaDailyRunPage
from .task_pages import DnaWeeklyPage


class DnaPage(SegmentedGamePage):
    """二重螺旋（DNA）· 每日/周常分段页与统一任务信号。"""

    def __init__(self, parent=None) -> None:
        super().__init__("dnaPage", "dnaTabs", parent)
        self.daily = DnaDailyRunPage()
        self.weekly = DnaWeeklyPage()
        self.add_tab("每日任务", self.daily)
        self.add_tab("周常任务", self.weekly)
        self.primary_board = self.daily
        self.finish_tabs()

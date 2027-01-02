"""蓝色星原（AP）· 每日 / 周常 / 家园 / 杂项 分段页。"""

from __future__ import annotations

from ...ui_common import SegmentedGamePage
from .daily import ApDailyRunPage
from .home import ApHomePage
from .misc import ApMiscPage
from .weekly import ApWeeklyPage


class ApPage(SegmentedGamePage):
    """蓝色星原（AP）· 每日任务 / 周常任务 / 家园 / 杂项（战斗配置）分段页。

    往厄残影与危机讨伐的详细配置在「周常任务」页；每日任务页只提供同名勾选项，
    勾选后随每日流程执行（往厄残影从每周开始日起优先，危机讨伐排在附加任务最后）。
    """

    def __init__(self, parent=None) -> None:
        super().__init__("apPage", "apTabs", parent)
        self.daily = ApDailyRunPage()
        self.weekly = ApWeeklyPage()
        self.home = ApHomePage()
        self.misc = ApMiscPage()
        self.add_tab("日常任务", self.daily)
        self.add_tab("周常任务", self.weekly)
        self.add_tab("家园", self.home)
        self.add_tab("杂项", self.misc, board=False)
        self.primary_board = self.daily
        self.finish_tabs()

    def show_tab(self, index: int) -> None:
        super().show_tab(index)
        # 杂项页只放战斗模块配置，不参与任务板；停在该页时不沿用上一页的默认运行目标。
        if 0 <= index < len(self.tab_buttons) and index >= len(self.panels):
            self.current_board = None

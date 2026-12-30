"""白银之城（SP）· 每日 / 周常 分段页。"""

from __future__ import annotations

from ...ui_common import SegmentedGamePage
from .daily import SpDailyRunPage
from .weekly import SpWeeklyPage


class SpPage(SegmentedGamePage):
    """白银之城（SP）· 每日任务 / 周常任务分段页。"""

    def __init__(self, parent=None) -> None:
        super().__init__("spPage", "spTabs", parent)
        self.daily = SpDailyRunPage()
        self.weekly = SpWeeklyPage()
        self.weekly.hotel_settings.on_changed = self._hotel_changed
        self.add_tab("日常任务", self.daily)
        self.add_tab("周常任务", self.weekly)
        self.primary_board = self.daily
        self.finish_tabs()

    def _hotel_changed(self) -> None:
        self.daily.options.settings = self.weekly.hotel_settings.settings
        self.daily._refresh_config_summary()

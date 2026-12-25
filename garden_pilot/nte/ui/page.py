"""异环（NTE）· 每日 / 周常 / 羁遇赠礼 / 角色中心分段页。"""

from __future__ import annotations

from PySide6.QtWidgets import QWidget

from ...ui_common import SegmentedGamePage
from .daily import NteDailyPage
from .gift import NteGiftPanel
from .weekly import NteWeeklyPage


class NtePage(SegmentedGamePage):
    """异环（NTE）· 四个配置分段与统一任务信号。"""

    def __init__(self, parent=None) -> None:
        super().__init__("ntePage", "nteTabs", parent)
        self.daily = NteDailyPage()
        self.weekly = NteWeeklyPage()
        self.gift = NteGiftPanel()
        self._character_center = None
        self._character_center_placeholder = QWidget()
        self.add_tab("每日任务", self.daily)
        self.add_tab("周常任务", self.weekly)
        self.add_tab("羁遇赠礼", self.gift)
        self.add_tab("角色中心", self._character_center_placeholder, board=False)
        self.primary_board = self.weekly
        self.finish_tabs()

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
        if not (0 <= index < self.stack.count()):
            return
        super().show_tab(index)
        if 0 <= index < len(self.panels):
            if index == 2:
                self.panels[2].profiles_widget.refresh()
        elif index == 3:
            self.character_center.refresh()

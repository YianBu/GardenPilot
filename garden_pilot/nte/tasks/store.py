"""异环（NTE）· 商店购买：由原版任务买满异构单元。"""

from __future__ import annotations

from ..base import NteDailyStep


class NteStoreTask(NteDailyStep):
    key = "nte_store"
    name = "商店购买"
    group = "每日任务"
    requires_ocr = False
    requires_foreground = False

    def run_step(self) -> bool:
        from ..combat_runner import run_daily_nte_task

        return run_daily_nte_task(
            "store",
            self.settings,
            self.log_info,
            self.stopped,
        )

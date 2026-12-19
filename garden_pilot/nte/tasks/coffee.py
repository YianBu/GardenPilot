"""异环（NTE）· 一咖舍：只领取累计收益。"""

from __future__ import annotations

from ..base import NteDailyStep


class NteCoffeeTask(NteDailyStep):
    key = "nte_coffee"
    name = "一咖舍"
    group = "每日任务"
    requires_ocr = False
    requires_foreground = False

    def run_step(self) -> bool:
        from ..combat_runner import run_daily_nte_task

        ok = run_daily_nte_task(
            "coffee",
            self.settings,
            self.log_info,
            self.stopped,
        )
        if ok:
            # Closing the shop panel leaves the client on the world screen
            # even when this task runs on its own.
            self.next_frame()
            if (
                self.find("f5_coffee_panel", threshold=0.7) is not None
                or self.find("f5_panel", threshold=0.7) is not None
            ):
                self.press("esc")
                self.sleep(1.0)
        return ok

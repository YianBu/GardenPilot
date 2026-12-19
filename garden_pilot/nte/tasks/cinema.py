"""异环（NTE）· 影院约会：由原版任务执行传送、前台邀请与目标选择。"""

from __future__ import annotations

from ..base import NteDailyStep


class NteCinemaTask(NteDailyStep):
    key = "nte_cinema"
    name = "影院约会"
    group = "每日任务"
    requires_ocr = False
    requires_foreground = False

    def run_step(self) -> bool:
        from ..combat_runner import run_daily_nte_task

        return run_daily_nte_task(
            "cinema",
            self.settings,
            self.log_info,
            self.stopped,
        )

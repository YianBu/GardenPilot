"""异环（NTE）· 战斗日常：异象界域、巡礼与追猎。"""

from __future__ import annotations

from ..base import NteDailyStep

PILGRIMAGE_WEEKDAYS = ("周一", "周二", "周三", "周四", "周五", "周六", "周日")


def pilgrimage_runs_today(start_day: str, weekday: int | None = None) -> bool:
    """Return whether pilgrimage should run today (start day through Sunday)."""
    if start_day not in PILGRIMAGE_WEEKDAYS:
        return True
    if weekday is None:
        from ...weekly import logical_date

        weekday = logical_date().weekday()
    return weekday >= PILGRIMAGE_WEEKDAYS.index(start_day)


class NteAnomalyDomainTask(NteDailyStep):
    key = "nte_anomaly_domain"
    name = "异象界域"
    group = "每日任务"
    requires_ocr = False
    requires_foreground = False

    def run_step(self) -> bool:
        from ..combat_runner import run_anomaly_task

        return run_anomaly_task(
            "domain",
            self.settings,
            self.log_info,
            self.stopped,
        )


class NtePilgrimageTask(NteDailyStep):
    key = "nte_pilgrimage"
    name = "异象巡礼"
    group = "每日任务"
    requires_ocr = False
    requires_foreground = False

    def run_step(self) -> bool:
        from ..settings import pilgrimage_target_label
        from ..combat_runner import run_anomaly_task

        start_day = self.settings.pilgrimage_start_day
        if not pilgrimage_runs_today(start_day):
            self.log_info(f"今天不在巡礼运行日（{start_day} 起），跳过")
            return True
        self.log_info(
            f"巡礼目标：{pilgrimage_target_label(self.settings.pilgrimage_target)}"
        )
        return run_anomaly_task(
            "pilgrimage",
            self.settings,
            self.log_info,
            self.stopped,
        )


class NteHunterTask(NteDailyStep):
    key = "nte_hunter"
    name = "异象追猎"
    group = "每日任务"
    requires_ocr = False
    requires_foreground = False

    def run_step(self) -> bool:
        from ..combat_runner import run_anomaly_task

        return run_anomaly_task(
            "hunter",
            self.settings,
            self.log_info,
            self.stopped,
        )

"""异环（NTE）· 运通全城：在都市闲趣的同城派送中结算并自动派单。"""

from __future__ import annotations

from ..base import NteDailyStep


class NteCityDeliveryTask(NteDailyStep):
    key = "nte_city_delivery"
    name = "运通全城"
    group = "每日任务"
    requires_ocr = False
    requires_foreground = False

    def run_step(self) -> bool:
        from ..combat_runner import run_city_delivery_task

        return run_city_delivery_task(
            self.settings,
            self.log_info,
            self.stopped,
        )

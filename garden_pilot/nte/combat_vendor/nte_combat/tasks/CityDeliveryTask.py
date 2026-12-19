"""异环（NTE）· 运通全城：同城派送自动派遣。

完整流程移植自社区插件 v2.0.6：结算昨日派遣，按星级挑选订单并派单。
"""

from __future__ import annotations

from gpcore import TaskDisabledException

from nte_combat.tasks.BaseNTETask import BaseNTETask
from nte_combat.tasks.NTEOneTimeTask import NTEOneTimeTask
from nte_combat.tasks.city_delivery.flow import CityDeliveryMixin


class CityDeliveryTask(CityDeliveryMixin, NTEOneTimeTask, BaseNTETask):
    TASK_NAME = "运通全城"
    CONF_DAILY_LIMIT = "同时派遣数量"
    DAILY_LIMIT_RANGE = (1, 20)

    @classmethod
    def setup_config(cls, instance, daily=False):
        lo, hi = cls.DAILY_LIMIT_RANGE
        instance.default_config.update({cls.CONF_DAILY_LIMIT: 3})
        instance.config_type.update({cls.CONF_DAILY_LIMIT: {"min": lo, "max": hi}})
        instance.config_description.update(
            {
                cls.CONF_DAILY_LIMIT: (
                    "每天最多派几单（默认 3）。游戏里解锁更多同时派遣位后调大，上限 20。"
                    "实际派出量仍受当天订单数与刷新结果限制。"
                )
            }
        )

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.name = self.TASK_NAME
        self.description = "同城派送: 先结算昨日派遣, 再按星级派单"
        self.group_name = "都市闲趣"
        self.setup_config(self)

    def run(self):
        super().run()
        try:
            self.do_run()
        except TaskDisabledException:
            pass
        except Exception as error:  # noqa: BLE001 - record for the headless runner
            self.log_error("CityDeliveryTask error", error)

    def do_run(self) -> bool:
        lo, hi = self.DAILY_LIMIT_RANGE
        try:
            limit = int(self.config.get(self.CONF_DAILY_LIMIT, 3))
        except (TypeError, ValueError):
            limit = 3
        limit = max(lo, min(hi, limit))
        ok = bool(self.run_city_delivery(daily_limit=limit))
        self.info_set("CityDeliveryCompleted", ok)
        if not ok and not (self.info or {}).get("Error"):
            self._cd_fail("cd_incomplete", "未能派出任何订单")
        return ok

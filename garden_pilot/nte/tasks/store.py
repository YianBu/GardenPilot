"""Nine-hundred-ninety-nine-nights shop purchase."""

from __future__ import annotations

from ..base import NteDailyStep

ITEM_LIST_BOX = (0.1750, 0.1287, 0.3286, 0.4583)
BUY_BUTTON = (0.660, 0.740)
CONFIRM_BOX = (0.649, 0.608, 0.707, 0.711)
REWARD_BOX = (0.453, 0.248, 0.548, 0.424)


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

    def _legacy_run_step(self) -> bool:
        if not self.open_panel("f4", "f4_panel"):
            self.log_warning("没有打开 F4 面板")
            return False
        for label, name in (
            ("f4_permanent_events_button", "常驻活动"),
            ("event_999nights", "九百九十九夜"),
            ("event_999nights_store", "九百九十九夜商店"),
        ):
            entry = self.wait_for(label, time_out=5.0, threshold=0.7)
            if entry is None:
                self.log_warning(f"没有找到{name}入口")
                return False
            self.click(box=entry, after_sleep=1.0)

        self.next_frame()
        item = self.find(
            "event_999nights_item_heterogeneous_unit",
            threshold=0.7,
            box=ITEM_LIST_BOX,
        )
        if item is None:
            self.log_info("异构单元不在售卖区，按售罄处理")
            self.press("esc")
            self.sleep(0.8)
            return True

        self.click(box=item, after_sleep=1.0)
        max_button = self.wait_for("buy_max", time_out=5.0, threshold=0.7)
        if max_button is None:
            self.log_warning("没有打开商品详情页")
            return False
        self.click(box=max_button, after_sleep=0.5)
        self.click_ratio(*BUY_BUTTON, after_sleep=1.0)
        confirm = self.find_confirm(box=CONFIRM_BOX)
        if confirm is not None:
            self.click(box=confirm, after_sleep=1.0)
        reward = self.wait_for("reward_popup", time_out=5.0, box=REWARD_BOX, threshold=0.7)
        if reward is None:
            self.log_warning("购买后没有出现获得物品弹窗")
            return False
        self.press("esc")
        self.sleep(1.0)
        self.log_info("九百九十九夜商店购买完成")
        return True

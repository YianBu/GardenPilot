"""Claim daily mail, activity rewards and battle-pass rewards."""

from __future__ import annotations

import cv2
import numpy as np

from ...vision import Box
from ..base import NteDailyStep

MAIL_BUTTON = (0.870313, 0.871528)
MAIL_CLAIM_ALL = (0.1289, 0.9299)
ACTIVITY_ENTRY = (0.055469, 0.30625)
ACTIVITY_MISSION = (0.2348, 0.7653)
MISSION_ENTRY = (0.057031, 0.345139)
BATTLE_PASS_CLICKS = ((0.8777, 0.8187), (0.0570, 0.2333), (0.6934, 0.8229))


def _white_rectangles(image: np.ndarray, min_width: int = 10, min_height: int = 10) -> list[Box]:
    """Find bright rectangles (claimable reward pills) in a crop."""
    if image is None or image.size == 0:
        return []
    gray = cv2.cvtColor(image, cv2.COLOR_BGR2GRAY)
    _, mask = cv2.threshold(gray, 245, 255, cv2.THRESH_BINARY)
    kernel = np.ones((7, 7), dtype=np.uint8)
    mask = cv2.morphologyEx(mask, cv2.MORPH_CLOSE, kernel)
    contours, _ = cv2.findContours(mask, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    found = []
    for contour in contours:
        x, y, width, height = cv2.boundingRect(contour)
        if width >= min_width and height >= min_height:
            found.append(Box(x, y, width, height, 1.0, "claim"))
    return found


class NteDailyTask(NteDailyStep):
    key = "nte_daily"
    name = "每日领取"
    group = "每日任务"
    requires_ocr = False
    requires_foreground = False

    def _open_esc(self) -> bool:
        if self.is_in_team():
            self.press("esc")
            self.sleep(1.0)
        return (
            self.wait_for("esc_option", time_out=5.0, box=None, threshold=0.3) is not None
        )

    def _open_panel(self, key: str, panel: str, wait: float = 6.0) -> bool:
        self.ensure_main()
        self.press(key)
        self.sleep(1.0)
        return self.wait_for(panel, time_out=wait) is not None

    # ------------------------------------------------------------------ mail
    def claim_mail(self) -> bool:
        self.status("领取邮件")
        if not self._open_esc():
            self.log_warning("没有打开菜单面板")
            return False
        self.click_ratio(*MAIL_BUTTON, after_sleep=1.0)
        if self.wait_for("mail_panel", time_out=5.0) is None:
            self.log_warning("没有找到邮件面板")
            return False
        self.click_ratio(*MAIL_CLAIM_ALL, after_sleep=1.2)
        self.log_info("邮件奖励已点击领取")
        self.press("esc")
        self.sleep(0.8)
        return True

    # -------------------------------------------------------------- activity
    def _reward_rect(self) -> tuple[Box, tuple[float, float, float, float]] | None:
        area = self.template_ratios("box_f1_activity_reward")
        if area is None:
            return None
        crop = self.frame_crop(area)
        if crop is None:
            return None
        rects = _white_rectangles(crop)
        if not rects:
            return None
        best = max(rects, key=lambda item: item.x)
        return best, area

    def claim_activity(self) -> bool:
        self.status("领取活跃度奖励")
        if not self._open_panel("f1", "f1_panel"):
            self.log_warning("没有打开 F1 面板")
            return False
        self.click_ratio(*ACTIVITY_ENTRY, after_sleep=1.2)
        if self.wait_for("f1_activity_panel", time_out=6.0) is None:
            self.log_warning("没有打开活跃度面板")
            return False
        if self.find("f1_activity_mission") is not None:
            self.click_ratio(*ACTIVITY_MISSION, after_sleep=1.5)

        for _ in range(6):
            self.check_stop()
            self.next_frame()
            reward = self._reward_rect()
            if reward is None:
                break
            rect, area = reward
            height, width = self.frame.shape[:2]
            x1, y1 = round(area[0] * width), round(area[1] * height)
            abs_x = x1 + rect.x + rect.width // 2
            abs_y = y1 + rect.y + rect.height // 2
            self.click_norm(abs_x / width, abs_y / height, after_sleep=1.0)
        else:
            self.log_warning("活跃度奖励框多次点击后仍存在")

        self.press("esc")
        self.sleep(0.8)
        return True

    # ------------------------------------------------------------ battle pass
    def claim_battle_pass(self) -> bool:
        self.status("领取环期任务奖励")
        if not self._open_panel("f2", "f2_panel"):
            self.log_warning("没有打开 F2 面板")
            return False
        self.click_ratio(*MISSION_ENTRY, after_sleep=1.0)
        if self.wait_for("f2_mission_panel", time_out=6.0) is None:
            self.log_warning("没有打开任务面板")
            return False
        for x, y in BATTLE_PASS_CLICKS:
            self.check_stop()
            self.click_ratio(x, y, after_sleep=1.0)
        self.press("esc")
        self.sleep(0.8)
        return True

    # ------------------------------------------------------------------- run
    def run_step(self) -> bool:
        from ..combat_runner import run_daily_nte_task

        return run_daily_nte_task(
            "daily",
            self.settings,
            self.log_info,
            self.stopped,
        )

    def _legacy_run_step(self) -> bool:
        self.next_frame()
        results: dict[str, bool] = {}
        for name, action in (
            ("邮件", self.claim_mail),
            ("活跃度奖励", self.claim_activity),
            ("环期任务奖励", self.claim_battle_pass),
        ):
            self.check_stop()
            try:
                results[name] = action()
            except Exception as exc:  # noqa: BLE001 - one panel must not stop the rest
                self.log_warning(f"{name}领取失败：{exc}")
                results[name] = False
        self.ensure_main()
        summary = "、".join(f"{name}{'成功' if ok else '失败'}" for name, ok in results.items())
        self.log_info("每日领取结束：" + summary)
        return all(results.values())

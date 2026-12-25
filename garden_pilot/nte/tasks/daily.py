"""异环（NTE）· 每日领取：邮件、活跃度与环期任务奖励。"""

from __future__ import annotations

import cv2
import numpy as np

from ...vision import Box
from ..base import NteDailyStep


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

    def run_step(self) -> bool:
        from ..combat_runner import run_daily_nte_task

        from ...results import result

        claims = {}
        completed = run_daily_nte_task(
            "daily",
            self.settings,
            self.log_info,
            self.stopped,
            claim_results=claims,
        )
        self.step_results = [
            result(f"{self.key}.{name}", name, "success" if done else "uncertain",
                   "领取流程已完成" if done else "未确认领取", game="nte")
            for name, done in claims.items()
        ]
        return completed

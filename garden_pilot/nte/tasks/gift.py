"""Companion gifting: match captured characters and send their configured gifts."""

from __future__ import annotations

import re
import time

import cv2
import numpy as np

from .. import gifts
from ..base import NteDailyStep

ESC_GIFT = (0.808984, 0.709722)
CHARACTER_SLOT_X = 0.946
CHARACTER_SLOT_YS = (0.177, 0.326, 0.472, 0.624, 0.772)
NAME_BOX = (0.524, 0.148, 0.750, 0.222)
COUNTER_BOX = (0.589, 0.763, 0.720, 0.813)
FULL_FAVOR_BOX = (0.789, 0.188, 0.832, 0.252)
SEND_BUTTON = (0.656, 0.787)
COUNTER_RE = re.compile(r"(\d+)\s*/\s*3")
MAX_TOTAL_GIFTS = 10
NAME_MATCH_THRESHOLD = 0.82
GIFT_MATCH_THRESHOLD = 0.80
SIDEBAR_BOX = (0.936, 0.146, 0.971, 0.205)
SIDEBAR_SCROLLS_PER_CHARACTER = 5
MAX_SIDEBAR_PAGES = 30
MAX_SIDEBAR_SCROLLS = MAX_SIDEBAR_PAGES * SIDEBAR_SCROLLS_PER_CHARACTER
UNLIMIT_X_OFFSET = 0.10
UNLIMIT_Y_OFFSET = 0.74
UNLIMIT_WIDTH_REDUCTION = 0.45
FULL_FAVOR_RE = re.compile(r"(?<!\d)10(?!\d)")


class NteGiftTask(NteDailyStep):
    key = "nte_gift"
    name = "羁遇赠礼"
    group = "赠礼"
    requires_ocr = True
    requires_foreground = True

    def __init__(self, *args, **kwargs) -> None:
        super().__init__(*args, **kwargs)
        self._sent = 0

    def run_step(self) -> bool:
        self.require_ocr()
        profiles = {
            key: item
            for key, item in gifts.load_profiles().items()
            if item.get("enabled") and item.get("selected_slots")
        }
        if not profiles:
            self.log_info("没有已启用且配置了礼物的赠礼档案，跳过羁遇赠礼")
            return True
        self.status("打开羁遇赠礼")
        if not self._open_gift_panel():
            return False
        self.click_ratio(0.802, 0.124, after_sleep=1.0)

        remaining = dict(profiles)
        self._scroll_sidebar(reset=True)
        for y in CHARACTER_SLOT_YS:
            if not remaining or self._sent >= MAX_TOTAL_GIFTS:
                break
            self._visit(y, remaining)
        scrolls = 0
        while remaining and self._sent < MAX_TOTAL_GIFTS and scrolls < MAX_SIDEBAR_SCROLLS:
            self.check_stop()
            if self._scroll_and_is_end(0.947, 0.5, -5):
                self.log_info("已到达角色列表末尾")
                break
            self._visit(CHARACTER_SLOT_YS[-1], remaining)
            scrolls += 1
        self.ensure_main()
        self.log_info(f"羁遇赠礼结束，共赠送 {self._sent} 次")
        return True

    def _open_gift_panel(self) -> bool:
        for attempt in range(2):
            if not self.open_esc_panel():
                self.log_warning("没有打开菜单")
                return False
            self.click_ratio(*ESC_GIFT, after_sleep=1.0)
            if self.wait_for("bond_panel", time_out=6.0) is not None:
                self.log_info("已打开羁遇赠礼面板")
                return True
            if self.has_text("赠礼", region=(0.0, 0.0, 1.0, 0.3)):
                self.log_info("模板未命中，按文字识别到羁遇赠礼面板")
                return True
            self.log_warning(f"第 {attempt + 1} 次没有找到羁遇赠礼面板")
            self.press("esc")
            self.sleep(0.8)
            self.ensure_main()
        self.screenshot("gift_panel_missing")
        self.log_warning("没有找到羁遇赠礼面板（已保存截图）")
        return False

    def _scroll_sidebar(self, reset: bool = False) -> None:
        if reset:
            for _ in range(3):
                self.scroll_at(0.947, 0.5, 40)
                self.sleep(0.25)

    def _scroll_and_is_end(self, x: float, y: float, notches: int) -> bool:
        """Scroll once and report whether the sidebar stopped moving."""
        self.next_frame()
        before = self.frame_crop(SIDEBAR_BOX)
        self.scroll_at(x, y, notches)
        self.sleep(0.4)
        self.next_frame()
        after = self.frame_crop(SIDEBAR_BOX)
        if before is None or after is None:
            return False
        if before.shape != after.shape:
            return False
        return float(cv2.absdiff(before, after).mean()) < 0.5

    # --------------------------------------------------------------- matching
    @staticmethod
    def _crop_ratio(frame, box):
        height, width = frame.shape[:2]
        x1, y1, x2, y2 = box
        left = max(0, min(width - 1, round(x1 * width)))
        top = max(0, min(height - 1, round(y1 * height)))
        right = max(left + 1, min(width, round(x2 * width)))
        bottom = max(top + 1, min(height, round(y2 * height)))
        return frame[top:bottom, left:right]

    @staticmethod
    def _crop_pixels(frame, box):
        height, width = frame.shape[:2]
        x1, y1, x2, y2 = box
        left = max(0, min(width - 1, int(x1)))
        top = max(0, min(height - 1, int(y1)))
        right = max(left + 1, min(width, int(x2)))
        bottom = max(top + 1, min(height, int(y2)))
        return frame[top:bottom, left:right]

    @staticmethod
    def _match_score(current, saved) -> float:
        if current is None or saved is None or current.size == 0 or saved.size == 0:
            return 0.0
        if current.shape != saved.shape:
            saved = cv2.resize(saved, (current.shape[1], current.shape[0]))
        if float(saved.std()) < 4.0 or float(current.std()) < 4.0:
            return 0.0
        try:
            result = cv2.matchTemplate(current, saved, cv2.TM_CCOEFF_NORMED)
            score = float(result[0, 0])
            return score if np.isfinite(score) else 0.0
        except cv2.error:
            return 0.0

    @staticmethod
    def _resize_frame(saved, current):
        if saved.shape[:2] == current.shape[:2]:
            return saved
        return cv2.resize(saved, (current.shape[1], current.shape[0]), interpolation=cv2.INTER_AREA)

    def _read_name(self) -> str:
        boxes = self.texts(NAME_BOX)
        return "".join(box.name for box in boxes).strip()

    def _read_remaining(self) -> int | None:
        self.next_frame()
        for box in self.texts(COUNTER_BOX):
            match = COUNTER_RE.search(box.name)
            if match:
                return min(3, max(0, int(match.group(1))))
        return None

    def _wait_count_decrease(self, before: int, time_out: float = 4.0) -> int | None:
        deadline = time.time() + time_out
        while time.time() < deadline:
            remaining = self._read_remaining()
            if remaining is not None and remaining < before:
                return remaining
            self.sleep(0.2)
        return None

    def _match_current_profile(self, profiles: dict[str, dict]) -> str | None:
        current = self.frame
        if current is None:
            current = self.next_frame()
        current_name = self._crop_ratio(current, NAME_BOX)
        for profile_id, profile in profiles.items():
            saved = gifts.load_frame(profile)
            if saved is None:
                continue
            saved = self._resize_frame(saved, current)
            saved_name = self._crop_ratio(saved, NAME_BOX)
            if self._match_score(current_name, saved_name) >= NAME_MATCH_THRESHOLD:
                return profile_id
        name = self._read_name()
        if name:
            found = gifts.find_profile(name, profiles)
            if found is not None:
                return found[0]
        return None

    def _gift_boxes(self, frame) -> list[tuple[int, int, int, int]]:
        height, width = frame.shape[:2]
        first_x, first_y, first_to_x, first_to_y = gifts.GIFT_FIRST
        box_width = first_to_x - first_x
        box_height = first_to_y - first_y
        boxes = []
        for row in range(gifts.GIFT_ROWS):
            for column in range(gifts.GIFT_COLUMNS):
                x1 = (first_x + column * gifts.GIFT_COLUMN_STEP) * width
                y1 = (first_y + row * gifts.GIFT_ROW_STEP) * height
                boxes.append(
                    (
                        round(x1),
                        round(y1),
                        round(x1 + box_width * width),
                        round(y1 + box_height * height),
                    )
                )
        return boxes

    def _has_unlimit_badge(self, frame, box) -> bool:
        height, width = frame.shape[:2]
        x1, y1, x2, y2 = box
        box_width = max(1, x2 - x1)
        box_height = max(1, y2 - y1)
        left = max(0, x1 - round(box_width * UNLIMIT_X_OFFSET))
        top = max(0, y1 - round(box_height * UNLIMIT_Y_OFFSET))
        right = max(left + 1, x2 - round(box_width * UNLIMIT_WIDTH_REDUCTION))
        bottom = max(top + 1, y2 - round(box_height * UNLIMIT_Y_OFFSET))
        region = (left / width, top / height, right / width, bottom / height)
        return self.find("unlimit_gift", box=region, threshold=0.8) is not None

    def _find_gift_box(self, profile: dict):
        current = self.frame
        if current is None:
            current = self.next_frame()
        saved = gifts.load_frame(profile)
        if saved is None:
            return None
        saved = self._resize_frame(saved, current)
        current_boxes = self._gift_boxes(current)
        saved_boxes = self._gift_boxes(saved)
        blocked = set(profile.get("blocked_slots", []))
        for saved_index in profile.get("selected_slots", []):
            if saved_index in blocked or saved_index >= len(saved_boxes):
                continue
            saved_crop = self._crop_pixels(saved, saved_boxes[saved_index])
            for current_box in current_boxes:
                current_crop = self._crop_pixels(current, current_box)
                if self._match_score(current_crop, saved_crop) < GIFT_MATCH_THRESHOLD:
                    continue
                if self._has_unlimit_badge(current, current_box):
                    self.log_warning("检测到无限礼物，跳过该格")
                    continue
                return current_box
        self.log_warning("没有找到已配置的礼物")
        self.screenshot("gift_not_found")
        return None

    def _visit(self, y: float, remaining: dict) -> None:
        self.click_ratio(CHARACTER_SLOT_X, y, after_sleep=1.0)
        self.next_frame()
        profile_id = self._match_current_profile(remaining)
        if not profile_id:
            return
        profile = remaining.pop(profile_id)
        self.log_info(f"匹配角色：{profile['display_name']}")
        self._give(profile)

    def _give(self, profile: dict) -> bool:
        self.next_frame()
        if any(
            FULL_FAVOR_RE.search(box.name.replace(" ", ""))
            for box in self.texts(FULL_FAVOR_BOX)
        ):
            self.log_info(f"{profile['display_name']} 好感度已满，跳过赠送")
            return True
        remaining = self._read_remaining()
        if remaining is None:
            self.log_warning(f"{profile['display_name']}：无法读取赠送次数")
            self.screenshot("gift_count_unreadable")
            return False
        requested = min(3, max(1, int(profile.get("target_count", 3))))
        sent = 3 - remaining
        if sent >= requested:
            self.log_info(f"{profile['display_name']} 已达赠送目标 {sent}/{requested}")
            return True
        while sent < requested and remaining > 0 and self._sent < MAX_TOTAL_GIFTS:
            self.check_stop()
            box = self._find_gift_box(profile)
            if box is None:
                return False
            before = remaining
            height, width = self.frame.shape[:2]
            x1, y1, x2, y2 = box
            self.click_ratio((x1 + x2) / 2 / width, (y1 + y2) / 2 / height, after_sleep=0.3)
            self.click_ratio(*SEND_BUTTON, after_sleep=3.0)
            new_remaining = self._wait_count_decrease(before)
            if new_remaining is None:
                self.log_warning(f"{profile['display_name']}：点击后剩余赠送次数未减少")
                self.screenshot("gift_count_unchanged")
                return False
            remaining = new_remaining
            sent += 1
            self._sent += 1
            self.log_info(f"{profile['display_name']} 已赠送 {sent}/{requested}")
        return True

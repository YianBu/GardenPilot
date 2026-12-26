"""鸣潮（WW）· 周常乐园状态机。"""

from __future__ import annotations

import logging
import time
from pathlib import Path

import cv2
import numpy as np

from ..capture import WindowCapture
from ..errors import StopRequested
from ..features import TemplateSet
from ..input import GameInput
from ..vision import Box, Matcher
from .garden_logic import (
    DEFAULT_INACTIVITY_TIMEOUT,
    DEFAULT_MAX_RUNTIME_SECONDS,
    GARDEN_BACK_PAGE_CLICKS,
    GARDEN_BLESSING_CLICKS,
    GARDEN_ENTER_CLICK,
    GARDEN_MILESTONE_REGION,
    GARDEN_PROGRESS_REGION,
    GARDEN_SETTLEMENT_REGION,
    GARDEN_WEEKLY_PAGE_CLICKS,
    PRIORITY_FEATURES,
    SKIPPED_FEATURES,
    choose_best_garden_match,
    garden_feature_names,
    is_garden_settlement_done,
    garden_progress_needs_milestone,
    garden_weekly_progress,
    POINTS_PATTERN,
    POINTS_TOTAL,
)

LOGGER = logging.getLogger("gardenpilot.runner")


def _sort_boxes(boxes: list[Box]) -> list[Box]:
    return sorted(boxes, key=lambda box: (box.y, box.x))


class GardenRunner:
    def __init__(
        self,
        templates: TemplateSet,
        capture: WindowCapture,
        game_input: GameInput,
        ocr=None,
        screen: tuple[int, int] = (1920, 1080),
        debug_dir: str | Path | None = None,
        on_log=None,
        on_frame=None,
        on_status=None,
        preview_interval: float = 0.3,
        max_runtime_seconds: float = DEFAULT_MAX_RUNTIME_SECONDS,
        inactivity_timeout: float = DEFAULT_INACTIVITY_TIMEOUT,
    ) -> None:
        self.templates = templates
        self.capture = capture
        self.input = game_input
        self.ocr = ocr
        self.screen_width, self.screen_height = screen
        self.matcher = Matcher(templates)
        self.debug_dir = Path(debug_dir) if debug_dir else None
        self.frame: np.ndarray | None = None
        self.last_boxes: list[Box] = []
        self.stop_requested = False
        self.on_log = on_log
        self.on_frame = on_frame
        self.on_status = on_status
        self.preview_interval = preview_interval
        self._last_preview = 0.0
        self._last_black_warning = 0.0
        self.current_status = ""
        self.book_open = False
        self.garden_features = garden_feature_names(templates.names())
        self.max_runtime_seconds = max_runtime_seconds
        self.inactivity_timeout = inactivity_timeout
        self.started_at = 0.0
        self.last_progress_at = 0.0

    def _mark_progress(self) -> None:
        self.last_progress_at = time.time()

    def _check_watchdog(self) -> None:
        now = time.time()
        if self.max_runtime_seconds > 0 and now - self.started_at > self.max_runtime_seconds:
            message = f"周常乐园运行超过 {self.max_runtime_seconds:.0f} 秒上限，已停止"
            self.log("错误：" + message)
            raise RuntimeError(message)
        if self.inactivity_timeout > 0 and now - self.last_progress_at > self.inactivity_timeout:
            message = f"周常乐园超过 {self.inactivity_timeout:.0f} 秒没有进度，已停止"
            self.log("错误：" + message)
            raise RuntimeError(message)

    # ---------------------------------------------------------------- helpers
    def log(self, message: str) -> None:
        LOGGER.info(message)
        if self.on_log is not None:
            self.on_log(message)
        else:
            print(message, flush=True)

    def status(self, message: str) -> None:
        if message == self.current_status:
            return
        self.current_status = message
        if self.on_status is not None:
            self.on_status(message)
        else:
            LOGGER.debug("status: %s", message)

    def check_stop(self) -> None:
        if self.stop_requested:
            raise StopRequested()

    def sleep(self, seconds: float) -> None:
        deadline = time.time() + seconds
        while True:
            self.check_stop()
            remaining = deadline - time.time()
            if remaining <= 0:
                return
            time.sleep(min(0.05, remaining))

    def refresh(self) -> bool:
        frame = self.capture.grab()
        if frame is None:
            self.log("截图失败：游戏窗口可能已关闭或最小化")
            return False
        self.frame = frame
        if self.capture.last_black_frame and time.time() - self._last_black_warning > 10:
            self._last_black_warning = time.time()
            self.log("警告：截图接近全黑，请确认游戏窗口没有被最小化")
        self.emit_preview()
        return True

    preview_max_width = 960

    def emit_preview(self, force: bool = False) -> None:
        if self.on_frame is None or self.frame is None:
            return
        now = time.time()
        if not force and now - self._last_preview < self.preview_interval:
            return
        self._last_preview = now
        frame = self.frame
        height, width = frame.shape[:2]
        scale = 1.0
        if width > self.preview_max_width > 0:
            scale = self.preview_max_width / float(width)
            frame = cv2.resize(
                frame,
                (self.preview_max_width, max(1, round(height * scale))),
                interpolation=cv2.INTER_AREA,
            )
        else:
            frame = frame.copy()
        for box in self.last_boxes[:15]:
            cv2.rectangle(
                frame,
                (round(box.x * scale), round(box.y * scale)),
                (round((box.x + box.width) * scale), round((box.y + box.height) * scale)),
                (0, 200, 255),
                2,
            )
        self.on_frame(frame)

    def frame_or_refresh(self) -> np.ndarray | None:
        if self.frame is None:
            self.refresh()
        return self.frame

    def find_one(self, name: str, **kwargs) -> Box | None:
        frame = self.frame_or_refresh()
        result = self.matcher.find(name, frame, limit=1, **kwargs)
        box = result if isinstance(result, Box) else None
        if box is not None:
            self.last_boxes = [box]
        return box

    def find_feature(self, name: str, **kwargs) -> list[Box]:
        frame = self.frame_or_refresh()
        result = self.matcher.find(name, frame, limit=0, **kwargs)
        if isinstance(result, Box):
            boxes = [result]
        else:
            boxes = _sort_boxes(result or [])
        if boxes:
            self.last_boxes = boxes
        return boxes

    def box_by_name(self, name: str) -> Box:
        meta = self.templates.meta(name)
        return Box(meta.x, meta.y, meta.width, meta.height, 1.0, name)

    def click_box(self, box: Box | None, after_sleep: float = 0.0) -> None:
        if box is None:
            return
        x, y = box.center
        self.input.click_px(x, y, down_time=0.2, after_sleep=after_sleep)

    def click_norm(self, x_ratio: float, y_ratio: float, after_sleep: float = 0.0) -> None:
        self.input.click_norm(x_ratio, y_ratio, down_time=0.2, after_sleep=after_sleep)

    def wait_until(self, predicate, timeout: float, interval: float = 0.3) -> bool:
        deadline = time.time() + timeout
        while time.time() < deadline:
            self.check_stop()
            if predicate():
                return True
            self.sleep(interval)
        return False

    def wait_feature(self, name: str, time_out: float = 3.0, settle_time: float = 0.0, **kwargs) -> Box | None:
        found: Box | None = None

        def check() -> bool:
            nonlocal found
            self.refresh()
            found = self.find_one(name, **kwargs)
            return found is not None

        if self.wait_until(check, time_out, interval=max(0.2, min(1.0, settle_time or 0.3))):
            return found
        return None

    def ocr_texts(
        self,
        region: tuple[float, float, float, float] | None = None,
        frame: np.ndarray | None = None,
    ) -> list[str] | None:
        if self.ocr is None:
            return None
        if frame is None:
            self.refresh()
            frame = self.frame
        if frame is None:
            return None
        if region is not None:
            height, width = frame.shape[:2]
            frame = frame[
                round(region[1] * height) : round(region[3] * height),
                round(region[0] * width) : round(region[2] * width),
            ]
        try:
            return self.ocr.texts(frame)
        except Exception as exc:
            self.log(f"OCR 失败：{exc}")
            return None

    def ocr_detections(
        self,
        region: tuple[float, float, float, float] | None = None,
        frame: np.ndarray | None = None,
    ):
        '''Return (text, x, y, width, height) in full-frame pixels.'''
        if self.ocr is None:
            return []
        if frame is None:
            self.refresh()
            frame = self.frame
        if frame is None:
            return []
        offset_x = offset_y = 0
        if region is not None:
            height, width = frame.shape[:2]
            offset_x = round(region[0] * width)
            offset_y = round(region[1] * height)
            frame = frame[
                offset_y : round(region[3] * height),
                offset_x : round(region[2] * width),
            ]
        try:
            found = self.ocr.detections(frame)
        except Exception as exc:
            self.log(f"OCR 失败：{exc}")
            return []
        return [
            (text, offset_x + x, offset_y + y, width, height)
            for text, x, y, width, height in found
        ]

    def click_text(
        self,
        needle: str,
        region: tuple[float, float, float, float] | None = None,
        after_sleep: float = 1.0,
    ) -> bool:
        for text, x, y, width, height in self.ocr_detections(region, frame=self.frame):
            if needle in text:
                self.log(f"点击「{text}」")
                self.input.click_px(
                    x + width // 2, y + height // 2, down_time=0.2, after_sleep=after_sleep
                )
                return True
        return False

    # ------------------------------------------------------------- game state
    def in_team(self, threshold: float = 0.8, horizontal_variance: float = 0.002,
                vertical_variance: float = 0.002) -> bool:
        exists = 0
        for name in ("char_1_text", "char_2_text", "char_3_text"):
            if name not in self.templates:
                continue
            box = self.find_one(
                name,
                threshold=threshold,
                horizontal_variance=horizontal_variance,
                vertical_variance=vertical_variance,
            )
            if box is not None:
                exists += 1
        return exists in (1, 2, 3)

    def in_team_relaxed(self) -> bool:
        if self.in_team():
            return True
        return self.in_team(threshold=0.72, horizontal_variance=0.15, vertical_variance=0.05)

    def best_team_score(self) -> float:
        best = 0.0
        frame = self.frame
        if frame is None:
            return best
        for name in ("char_1_text", "char_2_text", "char_3_text"):
            if name not in self.templates:
                continue
            box = self.matcher.find(
                name,
                frame,
                limit=1,
                threshold=0.0,
                horizontal_variance=0.15,
                vertical_variance=0.05,
            )
            if box is not None:
                best = max(best, box.confidence)
        return max(0.0, min(1.0, best))

    def book_visible(self) -> bool:
        """指南用独立的页签和标题核验。"""
        if self.frame is None or "box_gray_book" not in self.templates:
            return self.find_one("gray_book_quest") is not None
        meta = self.templates.meta("box_gray_book")
        region = (
            meta.x / self.screen_width,
            meta.y / self.screen_height,
            (meta.x + meta.width) / self.screen_width,
            (meta.y + meta.height) / self.screen_height,
        )
        tab = self.matcher.find("gray_book_quest", self.frame, limit=1, threshold=0.52, region=region)
        if tab is None:
            return False
        # 指南左栏图标独立于左上标题，避免启动页的浅色图案误放行。
        titles = self.ocr_texts((0.0, 0.0, 0.45, 0.18), frame=self.frame) or []
        return any("指南" in title or "索拉" in title for title in titles) or tab.confidence >= 0.80

    def detect_world(self) -> bool:
        self.book_open = False
        if not self.refresh() or self.capture.last_black_frame:
            return False
        if self.in_team():
            return True
        self.book_open = self.book_visible()
        return self.book_open

    def ensure_main(self, time_out: float = 60.0) -> None:
        self.status("等待进入游戏大世界")
        self.log("等待进入游戏大世界…（需要已进入大世界且队伍栏可见）")
        deadline = time.time() + time_out
        last_log = 0.0
        probe_at = time.time() + 3.0
        while time.time() < deadline:
            self.check_stop()
            if self.detect_world():
                was_book = self.book_open
                self.sleep(0.5)
                if self.detect_world() and self.book_open == was_book:
                    return
            now = time.time()
            if now >= probe_at:
                self.log("未识别到队伍栏，按 F2 打开索拉指南确认界面")
                self.input.send_key("f2")
                self.sleep(1.5)
                probe_at = time.time() + 6.0
                continue
            if now - last_log > 5:
                last_log = now
                score = self.best_team_score()
                self.status(f"等待大世界（队伍栏匹配 {score:.2f}）")
                self.log(f"仍在等待大世界，队伍栏最佳匹配 {score:.2f}")
            self.sleep(0.5)
        self.check_stop()
        raise RuntimeError("等待超时：请确认已进入大世界且队伍栏可见，或先在游戏内按 F2 打开索拉指南")

    def wait_book(self, feature: str = "gray_book_all_monsters", time_out: float = 3.0) -> Box | None:
        '''Match upstream: search the left tab column with a low threshold.'''
        if "box_gray_book" not in self.templates:
            return self.wait_feature(feature, time_out=time_out)
        meta = self.templates.meta("box_gray_book")
        region = (
            meta.x / self.screen_width,
            meta.y / self.screen_height,
            (meta.x + meta.width) / self.screen_width,
            (meta.y + meta.height) / self.screen_height,
        )
        return self.wait_feature(feature, time_out=time_out, threshold=0.3, region=region)

    def open_book(self, feature: str = "gray_book_all_monsters") -> Box:
        self.ensure_main()
        self.status("打开索拉指南")
        if self.book_open:
            self.book_open = False
            self.log("索拉指南已经打开，直接使用当前界面")
        else:
            self.log("按 F2 打开索拉指南")
            self.input.send_key("f2")
            # 轮询等待指南界面出现，通常不到 1 秒，最多等到原来的 4 秒。
            deadline = time.time() + 4.0
            while time.time() < deadline:
                self.sleep(0.15)
                if self.refresh() and not self.in_team_relaxed():
                    break
            if self.in_team_relaxed():
                self.log("F2 未生效，改用 Alt+点击 打开指南")
                self.input.alt_click_norm(0.77, 0.05)
                self.sleep(4)
        gray_book = self.wait_book(feature, time_out=6)
        if gray_book is None:
            raise RuntimeError("找不到索拉指南入口，请确认 F2 是打开指南的快捷键")
        self.sleep(0.5)
        self.click_box(gray_book, after_sleep=1.0)
        return gray_book

    # ---------------------------------------------------------------- garden
    def open_garden_weekly_page(self) -> None:
        self.status("进入周常乐园页面")
        self.open_book("gray_book_quest")
        self.click_norm(*GARDEN_WEEKLY_PAGE_CLICKS[0], after_sleep=1)
        self.click_norm(*GARDEN_WEEKLY_PAGE_CLICKS[1], after_sleep=3)
        self.click_norm(*GARDEN_WEEKLY_PAGE_CLICKS[2], after_sleep=2)

    def is_weekly_completed(self, frame: np.ndarray | None = None) -> bool:
        if self.ocr is None:
            return False  # 仅命令行显式关闭 OCR 时允许单局，不记周常完成。
        # 同一帧内读取两个区域，连续两帧独立截图一致才采信。
        previous = None
        for attempt in range(3):
            if attempt:
                self.sleep(0.5)
            if attempt == 0 and frame is not None:
                current = frame
            else:
                if self.refresh() is False or self.frame is None:
                    previous = None
                    continue
                current = self.frame
            texts = self.ocr_texts(GARDEN_PROGRESS_REGION, frame=current)
            self.log(f"乐园进度文本：{texts!r}")
            if garden_progress_needs_milestone(texts):
                milestone = self.ocr_texts(GARDEN_MILESTONE_REGION, frame=current)
                progress = garden_weekly_progress(texts, milestone)
            else:
                progress = garden_weekly_progress(texts)
            if progress is not None and progress == previous:
                self.last_points = progress
                return progress == POINTS_TOTAL
            previous = progress
        self.failure_state = "uncertain"
        raise RuntimeError("乐园周积分读数待核验，已停止开局")

    def is_garden_done(self, texts: list[str]) -> bool:
        return is_garden_settlement_done(texts)

    def find_best_garden_feature(self) -> Box | None:
        self.refresh()
        matches: list[Box] = []
        for name in self.garden_features:
            if name in SKIPPED_FEATURES:
                continue
            if name == "garden_not_interested":
                matches.extend(self.find_feature(name, vertical_variance=0.4))
            else:
                matches.extend(self.find_feature(name))
        self.last_boxes = matches
        return choose_best_garden_match(matches)

    def choose_first_blessing(self) -> None:
        self.status("选择祝福")
        for x, y in GARDEN_BLESSING_CLICKS:
            self.click_norm(x, y, after_sleep=2)

    def ensure_window_size(self) -> None:
        """把鸣潮窗口客户区调整为模板基准分辨率 1920x1080。"""
        window = getattr(self.capture, "window", None)
        if window is None:
            return
        target_width, target_height = self.screen_width, self.screen_height
        try:
            current = window.client_rect()
            if current == (target_width, target_height):
                return
            self.log(
                f"鸣潮窗口当前 {current[0]}x{current[1]}，"
                f"正在调整为 {target_width}x{target_height}…"
            )
            if window.resize_client(target_width, target_height):
                self.log(f"鸣潮窗口已调整为 {target_width}x{target_height}")
            else:
                self.log(
                    f"警告：鸣潮窗口未能调整到 {target_width}x{target_height}，"
                    "如果游戏是全屏模式，请先在游戏内改成窗口化。"
                )
        except Exception:
            pass

    def run(self) -> None:
        self.started_at = time.time()
        self.last_progress_at = self.started_at
        self.ensure_window_size()
        self.ensure_main()
        self.open_garden_weekly_page()
        if self.is_weekly_completed():
            self.evidence = "周积分 6000/6000"
            self.result_state = "already"
            self.status("本周已完成")
            self.log("周常乐园已达上限，无需执行")
            return
        self.status("点击进入乐园")
        self.click_norm(*GARDEN_ENTER_CLICK, after_sleep=1)
        while True:
            self.check_stop()
            self._check_watchdog()
            self.sleep(0.02)
            target = self.find_best_garden_feature()
            self.sleep(0.05)
            if target is not None:
                self._mark_progress()
                self.status(f"识别到 {target.name}")
                self.log(f"识别到 {target.name} ({target.confidence:.3f})")
                if target.name == "garden_get_skip":
                    self.sleep(1)
                    gold = self.find_one("garden_get_gold", horizontal_variance=0.9)
                    if gold is not None:
                        self.click_box(gold, after_sleep=1)
                    else:
                        purple = self.find_one("garden_get_purple", horizontal_variance=0.9)
                        if purple is not None:
                            self.click_box(purple, after_sleep=1)
                        else:
                            self.click_norm(0.5, 0.2, after_sleep=1)
                    self.click_box(self.box_by_name("garden_get_confirm_gray"), after_sleep=1)
                    continue
                if target.name == "garden_not_interested":
                    not_interested = self.find_feature("garden_not_interested", vertical_variance=0.4)
                    if not_interested:
                        self.click_box(not_interested[-1], after_sleep=1)
                    self.click_box(self.box_by_name("garden_not_interested_confirm"), after_sleep=1)
                    continue
                if target.name == "garden_start_game":
                    self.choose_first_blessing()
                self.click_box(target, after_sleep=1)
                continue

            restart = self.find_one("a_garden_restart")
            back = self.find_one("a_garden_back")
            if restart is not None and back is not None:
                self._mark_progress()
                self.status("结算页面")
                self.sleep(2)
                self.refresh()
                texts = self.ocr_texts(GARDEN_SETTLEMENT_REGION, frame=self.frame)
                self.log(f"结算界面文本：{texts}")
                if texts is None or self.is_garden_done(texts):
                    self.click_box(back, after_sleep=1)
                    if self.wait_feature("garden_start_game", time_out=5, settle_time=1):
                        self.input.back()
                        self.sleep(1)
                    if self.ocr is not None and not self.wait_book("gray_book_quest", time_out=30):
                        self.failure_state = "uncertain"
                        raise RuntimeError("未返回乐园进度页，周积分待核验")
                    if self.ocr is not None:
                        self.click_norm(*GARDEN_BACK_PAGE_CLICKS[0], after_sleep=2)
                        self.click_norm(*GARDEN_BACK_PAGE_CLICKS[1], after_sleep=1)
                    break
                self.click_box(restart, after_sleep=1)
            self.sleep(0.2)
        if not self.is_weekly_completed():
            self.failure_state = "uncertain"
            if self.ocr is None:
                raise RuntimeError("未启用 OCR，本次单局结束，周进度待核验")
            raise RuntimeError(f"本周乐园进度 {self.last_points}/6000，尚未完成")
        self.evidence = "周积分 6000/6000"
        self.status("已完成")
        self.log("乐园任务结束")

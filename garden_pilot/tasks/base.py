"""Shared plumbing for GardenPilot tasks.

The helpers mirror the small task API the ported activity logic expects:
normalised OCR regions, click helpers and stop-aware waiting.
"""

from __future__ import annotations

import re
import time
from dataclasses import dataclass

import cv2
import numpy as np

from ..errors import StopRequested
from ..paths import LOG_DIR


@dataclass(frozen=True)
class TextBox:
    """One OCR hit in full-frame pixel coordinates."""

    name: str
    x: int
    y: int
    width: int
    height: int
    confidence: float = 1.0

    def center(self) -> tuple[int, int]:
        return self.x + self.width // 2, self.y + self.height // 2


def _text_matches(text: str, match) -> bool:
    patterns = match if isinstance(match, (list, tuple)) else [match]
    for pattern in patterns:
        if isinstance(pattern, re.Pattern):
            if pattern.search(text):
                return True
        elif isinstance(pattern, str) and text.strip() == pattern.strip():
            return True
    return False


class PilotTask:
    """Base class for a single automation task."""

    key = "task"
    name = "任务"
    description = ""
    group = "每日任务"
    requires_ocr = True
    requires_foreground = False

    def __init__(
        self,
        capture,
        game_input,
        ocr=None,
        on_log=None,
        on_status=None,
        on_frame=None,
        preview_interval: float = 0.3,
        stop_check=None,
    ) -> None:
        self.capture = capture
        self.input = game_input
        self.recognizer = ocr
        self.on_log = on_log
        self.on_status = on_status
        self.on_frame = on_frame
        self.preview_interval = preview_interval
        self.frame: np.ndarray | None = None
        self.width = 1920
        self.height = 1080
        self.stop_requested = False
        self._stop_check = stop_check
        self.current_status = ""
        self._last_preview = 0.0

    # ------------------------------------------------------------- reporting
    def log_info(self, message: str, notify: bool = False) -> None:
        del notify
        if self.on_log is not None:
            try:
                self.on_log(message)
            except RuntimeError:
                # The owning QObject may be gone while a vendor stop thread is
                # still finishing; diagnostics must not crash that thread.
                pass
        else:
            print(message, flush=True)
        if getattr(self, "game", "") == "nte":
            try:
                LOG_DIR.mkdir(parents=True, exist_ok=True)
                with (LOG_DIR / "nte_tasks.log").open("a", encoding="utf-8") as handle:
                    handle.write(time.strftime("%Y-%m-%d %H:%M:%S ") + str(message) + "\n")
            except Exception:
                pass

    def log_warning(self, message: str, notify: bool = False) -> None:
        self.log_info("警告：" + message, notify)

    def status(self, message: str) -> None:
        if message == self.current_status:
            return
        self.current_status = message
        if self.on_status is not None:
            try:
                self.on_status(message)
            except RuntimeError:
                pass

    def stopped(self) -> bool:
        """Return True when the owning run (or this task) was stopped."""
        if self.stop_requested:
            return True
        if self._stop_check is None:
            return False
        try:
            return bool(self._stop_check())
        except Exception:
            return True

    def check_stop(self) -> None:
        if self.stopped():
            raise StopRequested()

    def sleep(self, seconds: float) -> None:
        deadline = time.time() + seconds
        while True:
            self.check_stop()
            remaining = deadline - time.time()
            if remaining <= 0:
                return
            time.sleep(min(0.05, remaining))

    # ---------------------------------------------------------------- frames
    def refresh(self) -> bool:
        frame = self.capture.grab()
        if frame is None:
            self.log_warning("截图失败：游戏窗口可能已关闭或最小化")
            return False
        self.frame = frame
        self.height, self.width = frame.shape[:2]
        self.emit_preview()
        return True

    def next_frame(self):
        if not self.refresh():
            raise RuntimeError("截图失败：游戏窗口可能已关闭或最小化")
        return self.frame

    preview_max_width = 960

    def _build_preview_frame(self) -> np.ndarray | None:
        """Return a new array for preview callbacks, downscaled to the panel size."""
        frame = self.frame
        if frame is None:
            return None
        height, width = frame.shape[:2]
        if width > self.preview_max_width > 0:
            target_height = max(1, round(height * self.preview_max_width / width))
            return cv2.resize(
                frame,
                (self.preview_max_width, target_height),
                interpolation=cv2.INTER_AREA,
            )
        return frame.copy()

    def emit_preview(self, force: bool = False) -> None:
        if self.on_frame is None or self.frame is None:
            return
        now = time.time()
        if not force and now - self._last_preview < self.preview_interval:
            return
        self._last_preview = now
        try:
            preview = self._build_preview_frame()
            if preview is not None:
                self.on_frame(preview)
        except RuntimeError:
            pass

    def screenshot(self, name: str) -> None:
        if self.frame is None:
            return
        folder = LOG_DIR / "screenshots"
        output = folder / f"{name}_{time.strftime('%Y%m%d_%H%M%S')}_{time.time_ns() % 1000000000:09d}.png"
        try:
            folder.mkdir(parents=True, exist_ok=True)
            ok, encoded = cv2.imencode(".png", self.frame)
            if not ok:
                raise OSError("PNG 编码失败")
            output.write_bytes(encoded.tobytes())
            self.log_info(f"已保存截图：{output}")
        except Exception as exc:  # noqa: BLE001 - diagnostics only
            self.log_warning(f"保存截图失败：{exc}")

    # ------------------------------------------------------------------- OCR
    def ocr_region(
        self,
        x: float = 0.0,
        y: float = 0.0,
        to_x: float = 1.0,
        to_y: float = 1.0,
        match=None,
        frame=None,
    ) -> list[TextBox]:
        image = self.frame if frame is None else frame
        if image is None or self.recognizer is None:
            return []
        height, width = image.shape[:2]
        x1 = max(0, min(width, round(x * width)))
        y1 = max(0, min(height, round(y * height)))
        x2 = max(x1, min(width, round(to_x * width)))
        y2 = max(y1, min(height, round(to_y * height)))
        crop = image[y1:y2, x1:x2]
        if crop.size == 0:
            return []
        try:
            detections = self.recognizer.detections(crop)
        except Exception as exc:  # noqa: BLE001 - keep the loop alive
            self.log_warning(f"OCR 失败：{exc}")
            return []
        boxes = [
            TextBox(str(text).strip(), x1 + int(bx), y1 + int(by), int(bw), int(bh))
            for text, bx, by, bw, bh in detections
            if str(text).strip()
        ]
        if match is not None:
            boxes = [box for box in boxes if _text_matches(box.name, match)]
        return sorted(boxes, key=lambda box: (box.y, box.x))

    # keep the short name used by the ported activity code
    def ocr(self, x=0.0, y=0.0, to_x=1.0, to_y=1.0, match=None, frame=None):
        return self.ocr_region(x=x, y=y, to_x=to_x, to_y=to_y, match=match, frame=frame)

    # ---------------------------------------------------------------- input
    def click(self, x=None, y=None, box=None, after_sleep: float = 0.0, down_time: float = 0.2) -> None:
        # The ported activity code calls click(box) positionally, matching the
        # upstream task API.
        if box is None and x is not None and hasattr(x, "center"):
            box = x
            x = None
        if box is not None:
            center = box.center
            x, y = center() if callable(center) else center
            x_ratio = x / self.width
            y_ratio = y / self.height
        else:
            x_ratio = float(x if x is not None else 0.5)
            y_ratio = float(y if y is not None else 0.5)
        self.input.click_norm(x_ratio, y_ratio, down_time=down_time, after_sleep=after_sleep)

    def click_box(self, box: TextBox | None, after_sleep: float = 0.0) -> None:
        if box is not None:
            self.click(box=box, after_sleep=after_sleep)

    def click_norm(self, x_ratio: float, y_ratio: float, after_sleep: float = 0.0) -> None:
        self.input.click_norm(x_ratio, y_ratio, after_sleep=after_sleep)

    def wait_until(self, predicate, time_out: float = 0.0, interval: float = 0.2):
        deadline = time.time() + max(0.0, time_out)
        result = None
        while True:
            self.check_stop()
            result = predicate()
            if result:
                return result
            remaining = deadline - time.time()
            if remaining <= 0:
                return result
            self.sleep(min(interval, remaining))

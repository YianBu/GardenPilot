"""Image redaction for screenshots and preview overlays."""
from threading import Condition, Thread
from time import monotonic
import logging

import cv2
import numpy as np


BLUR_ALGORITHM = "Blur"
INPAINT_ALGORITHM = "Inpaint"
DEFAULT_BLUR_ALGORITHM = INPAINT_ALGORITHM
_log = logging.getLogger(__name__)


def get_blur_rects(blur_area, width, height):
    if not callable(blur_area) or min(width, height) <= 0:
        return []
    try:
        items = blur_area(width, height)
    except Exception:
        _log.warning("获取画面遮挡区域失败", exc_info=True)
        return []
    regions = []
    for item in items if isinstance(items, (tuple, list)) else (items,):
        if item is None:
            continue
        try:
            x, y = max(0, int(item.x)), max(0, int(item.y))
            right = min(width, int(item.x + item.width))
            bottom = min(height, int(item.y + item.height))
            if right > x and bottom > y:
                regions.append((x, y, right - x, bottom - y))
        except (AttributeError, TypeError, ValueError, OverflowError):
            _log.warning("忽略无效的画面遮挡区域")
    return regions


def _blur(image):
    h, w = image.shape[:2]
    small = cv2.resize(image, (max(1, min(6, w // 8)), max(1, min(6, h // 8))), interpolation=cv2.INTER_AREA)
    return cv2.resize(small, (w, h), interpolation=cv2.INTER_CUBIC)


def _replace(frame, x, y, w, h, algorithm):
    roi = frame[y:y + h, x:x + w]
    if algorithm != INPAINT_ALGORITHM:
        return _blur(roi)
    left, top = max(0, x - 12), max(0, y - 12)
    source = frame[top:y + h + 12, left:x + w + 12]
    mask = np.zeros(source.shape[:2], np.uint8)
    region = (slice(y - top, y - top + h), slice(x - left, x - left + w))
    mask[region] = 255
    if np.all(mask) or source.dtype != np.uint8:
        return np.zeros_like(roi)
    if source.ndim == 3 and source.shape[2] == 4:
        result = roi.copy()
        result[..., :3] = cv2.inpaint(source[..., :3], mask, 5, cv2.INPAINT_TELEA)[region]
        return result
    return cv2.inpaint(source, mask, 5, cv2.INPAINT_TELEA)[region]


def make_blur_patches(frame, blur_area, algorithm=DEFAULT_BLUR_ALGORITHM):
    if frame is None:
        return []
    return [(*rect, _replace(frame, *rect, algorithm))
            for rect in get_blur_rects(blur_area, frame.shape[1], frame.shape[0])]


def apply_blur_areas(frame, blur_area, algorithm=DEFAULT_BLUR_ALGORITHM):
    patches = make_blur_patches(frame, blur_area, algorithm)
    if not patches:
        return frame
    result = frame.copy()
    for x, y, w, h, replacement in patches:
        result[y:y + h, x:x + w] = replacement
    return result


def get_blur_algorithm(global_config):
    try:
        config = global_config.get_config("Basic Options") if global_config is not None else None
        return (config or {}).get("Blur Algorithm", DEFAULT_BLUR_ALGORITHM)
    except RuntimeError:
        return DEFAULT_BLUR_ALGORITHM


def patches_changed(previous, current):
    if previous is None or len(previous) != len(current):
        return True
    for before, after in zip(previous, current):
        if before[:4] != after[:4] or before[4].shape != after[4].shape or before[4].dtype != after[4].dtype:
            return True
        delta = cv2.absdiff(before[4], after[4])
        if delta.mean() > 3 or ((delta.mean(axis=2) if delta.ndim == 3 else delta) > 8).mean() > .1:
            return True
    return False


class BlurOverlayProcessor:
    def __init__(self, blur_area, enabled, emit_patches, clear_patches, exit_event, algorithm=None, interval=None):
        self.blur_area, self.enabled = blur_area, enabled
        self.emit_patches, self.clear_patches = emit_patches, clear_patches
        self.exit_event = exit_event
        self.algorithm = algorithm or (lambda: DEFAULT_BLUR_ALGORITHM)
        self.interval = interval or (lambda: 1)
        self.visible = False
        self._wait = Condition()
        self._epoch = 0
        self._pending = self._current = None
        self._submitted = float("-inf")
        self._closed = False
        if hasattr(exit_event, "bind_condition"):
            exit_event.bind_condition(self._wait)
        self.thread = Thread(target=self._run, name="BlurOverlay", daemon=True)
        self.thread.start()

    def _discard(self):
        self._epoch += 1
        self._pending = None
        self._submitted = float("-inf")
        if self._current is not None:
            self._current = None
            self.clear_patches()

    def set_visible(self, visible, *_):
        with self._wait:
            if self.visible != bool(visible):
                self.visible = bool(visible)
                self._discard()

    def next_frame(self, frame):
        with self._wait:
            if self._closed or not self.visible or not self.enabled():
                self._discard()
                return
            now = monotonic()
            if now - self._submitted >= max(0., float(self.interval())):
                self._submitted = now
                self._pending = self._epoch, frame.copy()
                self._wait.notify()

    def close(self):
        with self._wait:
            self._closed = True
            self._discard()
            self._wait.notify_all()
        self.thread.join(timeout=1)

    def _run(self):
        while True:
            with self._wait:
                self._wait.wait_for(lambda: self._closed or self.exit_event.is_set() or self._pending, timeout=.2)
                if self._closed or self.exit_event.is_set():
                    self._discard()
                    return
                if self._pending is None:
                    continue
                epoch, frame = self._pending
                self._pending = None
            try:
                patches = make_blur_patches(frame, self.blur_area, self.algorithm())
                with self._wait:
                    if self._closed or self.exit_event.is_set() or epoch != self._epoch:
                        continue
                    if not patches or not self.enabled():
                        self._discard()
                    elif patches_changed(self._current, patches):
                        self.emit_patches(patches)
                        self._current = patches
            except Exception:
                _log.warning("无法生成画面遮挡区域", exc_info=True)

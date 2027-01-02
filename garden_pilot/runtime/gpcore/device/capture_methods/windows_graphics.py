"""WGC adapter for the independently maintained windows-capture package."""

from threading import Lock, RLock, local
from time import monotonic

import win32gui

from garden_pilot.runtime.engine.capture_api import BaseWindowsCaptureMethod
from garden_pilot.runtime.engine.gdi import composite_hwnds
from garden_pilot.runtime.engine.win32 import capture_bounds
from garden_pilot.runtime.engine.window_frames import WindowFrameStream, window_owner, window_ready


class WindowsGraphicsCaptureMethod(BaseWindowsCaptureMethod):
    name = "Windows Graphics Capture"

    def __init__(self, hwnd_window):
        super().__init__(hwnd_window)
        self._state_lock = RLock()
        self._reader = Lock()
        self._stream = None
        self._route = None
        self._timestamps = local()
        self.last_start_failure_key = None
        self.last_start_failure_time = 0.0

    def get_capture_hwnd(self):
        hwnd = self.hwnd_window.hwnd
        return hwnd if window_ready(hwnd) else 0

    @property
    def capture_target_signature(self):
        return self._route[2] if self._route else None

    def _target(self):
        hwnd = self.get_capture_hwnd()
        return (hwnd, window_owner(hwnd), getattr(self.hwnd_window, "capture_target_signature", (hwnd,)))

    def start_or_stop(self, capture_cursor=False):
        with self._state_lock:
            hwnd, owner, signature = self._target()
            route = (hwnd, owner, signature, capture_cursor)
            if not hwnd or self._stopping():
                self.close()
                return False
            if self._stream is not None and route == self._route and self._stream.frames.open:
                return True
            self.close()
            try:
                self._stream = WindowFrameStream(hwnd, cursor=capture_cursor)
            except (OSError, ValueError, RuntimeError):
                return False
            self._route = route
            return True

    def connected(self):
        return super().connected() and bool(self.get_capture_hwnd())

    @property
    def frame_timestamp(self):
        stamp, route = getattr(self._timestamps, "sample", (None, None))
        return stamp if route == self._route and not self._stopping() else None

    def do_get_frame_wait(self, timeout):
        self._timestamps.sample = None, None
        timeout = max(0.0, float(timeout)) or 1.5
        deadline = monotonic() + timeout
        if not self._reader.acquire(timeout=timeout):
            return None
        try:
            if not self.start_or_stop():
                return None
            with self._state_lock:
                stream = self._stream
                route = self._route
            if stream is None:
                return None
            sample = stream.grab(deadline - monotonic(), self._stopping)
            if sample is None:
                return None
            frame, timestamp = sample
            with self._state_lock:
                if self._stopping() or stream is not self._stream or self._target() != route[:3]:
                    return None
                result = composite_hwnds(self.crop_image(frame), self.hwnd_window, {}, True)
                if result is not None:
                    self._timestamps.sample = timestamp, route
                return result
        finally:
            self._reader.release()

    def do_get_frame(self):
        return self.do_get_frame_wait(0)

    def get_frame_for_probe(self, timeout):
        return self.get_frame(busy_wait=timeout)

    def crop_image(self, frame):
        window = self.hwnd_window
        origin = getattr(window, "get_capture_origin", None)
        if origin is None:
            x, y = win32gui.ClientToScreen(window.hwnd, (0, 0))
        else:
            x, y = origin()
        left, top, right, bottom = capture_bounds(window.hwnd, frame.shape[1], frame.shape[0])
        # WGC bounds and screenshot pixels must agree before the frame can guide input.
        if abs((right - left) - frame.shape[1]) > 2 or abs((bottom - top) - frame.shape[0]) > 2:
            return None
        x, y = x - left, y - top
        w, h = window.real_width or window.width, window.real_height or window.height
        if not (0 <= x < x + w <= frame.shape[1] and 0 <= y < y + h <= frame.shape[0]):
            return None
        return frame[y:y + h, x:x + w].copy()

    def close(self):
        with self._state_lock:
            stream, self._stream = self._stream, None
            self._route = None
        if stream is not None:
            try:
                stream.close()
            except (OSError, RuntimeError):
                pass

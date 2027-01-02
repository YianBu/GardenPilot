"""Optional foreground desktop duplication using the existing capture dependency."""

from threading import Lock

import win32api
import win32con

from garden_pilot.runtime.engine.capture_api import BaseWindowsCaptureMethod


class DesktopDuplicationCaptureMethod(BaseWindowsCaptureMethod):
    name = "Direct3D Desktop Duplication"

    def __init__(self, hwnd_window):
        super().__init__(hwnd_window)
        from windows_capture import DxgiDuplicationSession
        self._open = DxgiDuplicationSession
        self._display = None
        self._session = None
        self._lock = Lock()

    def do_get_frame_wait(self, timeout):
        window = self.hwnd_window
        if not self.connected() or not window.is_foreground():
            return None
        monitor = win32api.MonitorFromWindow(window.hwnd, win32con.MONITOR_DEFAULTTONEAREST)
        monitors = win32api.EnumDisplayMonitors()
        number = next((i for i, row in enumerate(monitors, 1) if row[0] == monitor), None)
        if number is None:
            return None
        left, top, right, bottom = win32api.GetMonitorInfo(monitor)["Monitor"]
        x, y = window.get_capture_origin()
        w, h = window.real_width or window.width, window.real_height or window.height
        if not (left <= x < x + w <= right and top <= y < y + h <= bottom):
            return None
        with self._lock:
            if self._session is None or self._display != monitor:
                self._session = self._open(number)
                self._display = monitor
            try:
                frame = self._session.acquire_frame(max(1, min(500, round(timeout * 1000))) if timeout else 16)
            except RuntimeError:
                self._session = None
                return None
            if frame is None or not window.is_foreground():
                return None
            image = frame.to_bgr()
            if image.shape[:2] != (bottom - top, right - left):
                return None
            return image[y-top:y-top+h, x-left:x-left+w].copy()

    def do_get_frame(self):
        return self.do_get_frame_wait(0)

    def close(self):
        with self._lock:
            self._session = None
            self._display = None

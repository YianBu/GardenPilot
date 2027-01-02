"""Capture a game client or its unobscured display position with GDI."""

from threading import Lock

import win32gui

from garden_pilot.runtime.engine.capture_api import BaseWindowsCaptureMethod
from garden_pilot.runtime.engine.gdi import capture_by_bitblt, capture_desktop_by_bitblt, composite_hwnds, get_crop_point
from garden_pilot.runtime.engine.window_frames import window_owner

render_full = False


class BitBltCaptureMethod(BaseWindowsCaptureMethod):
    name = "BitBlt"
    description = "Windows 窗口截图"

    def __init__(self, hwnd_window):
        super().__init__(hwnd_window)
        self._lock = Lock()
        self.print_window = None
        self.allow_plain_fallback = False

    def get_name(self):
        return "PrintWindow" if self._render_full() else self.name

    def _render_full(self):
        return render_full if self.print_window is None else self.print_window

    def do_get_frame(self):
        if not self.connected():
            return None
        with self._lock:
            win = self.hwnd_window
            handle = win.hwnd
            owner = window_owner(handle)
            if owner is None or owner != getattr(win, "_identity", owner):
                return None
            left, top, _, _ = win32gui.GetWindowRect(handle)
            origin_x, origin_y = win.get_capture_origin()
            full = self._render_full()
            width = win.real_width or win.width
            height = win.real_height or win.height
            region = (self, handle, width, height, origin_x - left, origin_y - top)
            frame = capture_by_bitblt(*region, full)
            if frame is None and full and self.allow_plain_fallback and not self._stopping():
                full = False
                frame = capture_by_bitblt(*region, full)
            if win.hwnd != handle or window_owner(handle) != owner:
                return None
            return composite_hwnds(frame, win, {}, full)

    def test_exclusive_full_screen(self):
        return self.do_get_frame() is not None

    def test_is_not_pure_color(self):
        image = self.do_get_frame()
        return image is not None and image.std() > 1.0


class ForegroundBitBltCaptureMethod(BaseWindowsCaptureMethod):
    name = "ForegroundBitBlt"

    def do_get_frame(self):
        window = self.hwnd_window
        if not self.connected() or not window.is_foreground():
            return None
        x, y = window.get_capture_origin()
        frame = capture_desktop_by_bitblt(self, window.real_width or window.width,
                                          window.real_height or window.height, x, y)
        return frame if window.is_foreground() else None

"""Fresh client-area frames from the operating system's WGC session."""

import sys
from threading import Condition, Lock
from time import monotonic

import numpy as np
import pywintypes
import win32gui
import win32process


def window_owner(hwnd):
    try:
        if hwnd and win32gui.IsWindow(hwnd):
            thread, process = win32process.GetWindowThreadProcessId(hwnd)
            if thread and process:
                return thread, process
    except (OSError, pywintypes.error):
        pass
    return None


def window_ready(hwnd):
    try:
        return bool(hwnd and win32gui.IsWindow(hwnd) and win32gui.IsWindowVisible(hwnd) and not win32gui.IsIconic(hwnd))
    except (OSError, pywintypes.error):
        return False


class FreshFrames:
    """One consumer at a time. A late frame cannot satisfy an expired request."""

    def __init__(self):
        self._condition = Condition()
        self._reader = Lock()
        self._open = True
        self._request = None
        self._frame = None

    def publish(self, buffer, timestamp=None):
        with self._condition:
            token = self._request
        if token is None:
            return
        if not isinstance(buffer, np.ndarray) or buffer.ndim != 3 or buffer.shape[2] < 3 or not buffer.size:
            return
        image = np.ascontiguousarray(buffer[..., :3]).copy()
        with self._condition:
            if self._request is token:
                self._request = None
                self._frame = image, timestamp
                self._condition.notify_all()

    def grab(self, timeout, cancelled=lambda: False):
        deadline = monotonic() + timeout
        if timeout <= 0 or not self._reader.acquire(timeout=timeout):
            return None
        try:
            with self._condition:
                if not self._open or cancelled():
                    return None
                token = object()
                self._request, self._frame = token, None
                while self._open and not cancelled() and self._frame is None:
                    remaining = deadline - monotonic()
                    if remaining <= 0:
                        break
                    self._condition.wait(min(remaining, .05))
                frame = self._frame if self._open and not cancelled() and monotonic() < deadline else None
                self._request, self._frame = None, None
                return frame
        finally:
            self._reader.release()

    @property
    def open(self):
        with self._condition:
            return self._open

    def close(self):
        with self._condition:
            self._open = False
            self._request, self._frame = None, None
            self._condition.notify_all()


class WindowFrameStream:
    def __init__(self, hwnd, *, cursor=False, native_factory=None):
        if native_factory is None:
            from windows_capture import WindowsCapture
            native_factory = WindowsCapture
        self._close_lock = Lock()
        self.frames = FreshFrames()
        self.target = hwnd
        self.owner = window_owner(hwnd)
        if self.owner is None or not window_ready(hwnd):
            raise ValueError("目标窗口已失效或最小化")
        try:
            capture = native_factory(window_hwnd=hwnd, cursor_capture=cursor, draw_border=False if sys.getwindowsversion().build >= 20348 else None)
            @capture.event
            def on_frame_arrived(frame, control):
                # WGC supplies QPC time in 100 ns units, in the perf_counter clock domain.
                ticks = getattr(frame, "timespan", None)
                self.frames.publish(frame.frame_buffer, ticks / 10_000_000 if ticks and ticks > 0 else None)
            @capture.event
            def on_closed():
                self.frames.close()
            self._native = capture
            self._control = capture.start_free_threaded()
        except BaseException:
            self.frames.close()
            raise

    def grab(self, timeout, cancelled=lambda: False):
        if not window_ready(self.target) or window_owner(self.target) != self.owner:
            return None
        frame = self.frames.grab(timeout, cancelled)
        if frame is None or not window_ready(self.target) or window_owner(self.target) != self.owner:
            return None
        return frame

    def close(self):
        with self._close_lock:
            control, self._control = self._control, None
        self.frames.close()
        if control is not None:
            control.stop()

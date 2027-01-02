"""Capture contracts used by game tasks and capture simulators."""

import numpy as np

from garden_pilot.runtime.engine.errors import CaptureException


class BaseCaptureMethod:
    name = "未连接"
    description = ""

    def __init__(self):
        self._size = (0, 0)
        self.exit_event = None

    @property
    def width(self):
        self.measure_if_0()
        return self._size[0]

    @property
    def height(self):
        self.measure_if_0()
        return self._size[1]

    def measure_if_0(self):
        if self._size == (0, 0):
            self.get_frame()

    def get_name(self):
        return self.name

    def _stopping(self):
        return self.exit_event is not None and self.exit_event.is_set()

    def get_frame(self, busy_wait=0):
        if self._stopping():
            return None
        try:
            image = self.do_get_frame_wait(busy_wait)
        except CaptureException:
            raise
        except Exception as exc:
            raise CaptureException(str(exc)) from exc
        if self._stopping() or image is None:
            return None
        if not isinstance(image, np.ndarray) or image.ndim != 3 or image.shape[-1] not in (3, 4):
            raise CaptureException("截图像素格式无效")
        if min(image.shape[:2]) <= 10:
            return None
        self._size = (image.shape[1], image.shape[0])
        return image[:, :, :3]

    def do_get_frame_wait(self, timeout):
        return self.do_get_frame()

    def do_get_frame(self):
        return None

    def connected(self):
        return False

    def clickable(self):
        return self.connected()

    def close(self):
        pass

    def draw_rectangle(self):
        pass

    def __str__(self):
        width, height = self._size
        return f"{self.get_name()}_{width}x{height}"


class BaseWindowsCaptureMethod(BaseCaptureMethod):
    def __init__(self, hwnd_window):
        super().__init__()
        self.hwnd_window = hwnd_window
        self.exit_event = getattr(hwnd_window, "app_exit_event", None)

    def connected(self):
        return not self._stopping() and bool(self.hwnd_window and self.hwnd_window.exists and self.hwnd_window.hwnd)

    def get_abs_cords(self, x, y):
        return self.hwnd_window.get_abs_cords(x, y)

    def clickable(self):
        return self.connected() and bool(self.hwnd_window.visible)

"""Local image replay for a game engine's read-only diagnostics."""

from pathlib import Path
from threading import RLock

import cv2
import numpy as np

from garden_pilot.runtime.engine.capture_api import BaseCaptureMethod
from garden_pilot.runtime.engine.errors import CaptureException


class ImageCaptureMethod(BaseCaptureMethod):
    name = "截图回放"
    description = "从本机图片读取画面，不连接游戏窗口。"

    def __init__(self, exit_event, images):
        super().__init__()
        self.exit_event = exit_event
        self._reader = RLock()
        self.set_images(images)

    def set_images(self, images):
        with self._reader:
            self.images = tuple(reversed(list(images)))
            self.index = 0
            self._size = (0, 0)

    def connected(self):
        with self._reader:
            return bool(self.images) and not self._stopping()

    def measure_if_0(self):
        # A width/height lookup must not consume the next replay frame.
        with self._reader:
            if self._size == (0, 0) and self.connected():
                frame = self._decode(self.images[self.index])
                self._size = frame.shape[1], frame.shape[0]

    @staticmethod
    def get_abs_cords(x, y):
        return x, y

    @staticmethod
    def _decode(item):
        path = Path(item)
        try:
            frame = cv2.imdecode(np.frombuffer(path.read_bytes(), dtype=np.uint8), cv2.IMREAD_COLOR)
        except (cv2.error, OSError) as exc:
            raise CaptureException(f"无法读取回放图片：{path.name}") from exc
        if frame is None:
            raise CaptureException(f"无法解码回放图片：{path.name}")
        return frame

    def do_get_frame(self):
        with self._reader:
            if not self.connected():
                return None
            frame = self._decode(self.images[self.index])
            self.index = min(self.index + 1, len(self.images) - 1)
            return frame

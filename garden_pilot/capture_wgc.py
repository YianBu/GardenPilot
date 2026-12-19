"""Windows Graphics Capture backend (needed when the game runs elevated)."""

from __future__ import annotations

import threading
import time

import cv2
import numpy as np

from .window import GameWindow


class WGCCapture:
    name = "WGC"

    def __init__(self, window: GameWindow, screen: tuple[int, int] = (1920, 1080)) -> None:
        from windows_capture import WindowsCapture

        self.window = window
        self.screen_width, self.screen_height = screen
        self.last_black_frame = False
        self.last_error: str | None = None
        self._frame: np.ndarray | None = None
        self._lock = threading.Lock()
        self._closed = threading.Event()
        self._want_frame = False
        capture = WindowsCapture(
            window_hwnd=window.hwnd,
            cursor_capture=False,
            draw_border=False,
            minimum_update_interval=16,
        )

        @capture.event
        def on_frame_arrived(frame, control) -> None:
            # Only copy when a consumer asked for a frame; copying every
            # 60 fps frame at 1080p wastes a lot of CPU.
            with self._lock:
                if not self._want_frame:
                    return
                self._frame = frame.frame_buffer[:, :, :3].copy()
                self._want_frame = False

        @capture.event
        def on_closed() -> None:
            self._closed.set()

        self._capture = capture
        self._control = capture.start_free_threaded()

    def grab(self) -> np.ndarray | None:
        if not self.window.valid:
            return None
        deadline = time.time() + 2.0
        image = None
        with self._lock:
            self._want_frame = True
        while time.time() < deadline:
            with self._lock:
                if self._frame is not None:
                    image = self._frame
                    self._frame = None
                    break
            if self._closed.is_set():
                break
            time.sleep(0.01)
        if image is None:
            return None
        image = self._crop_to_client(image)
        self.last_black_frame = bool(image.size) and float(image.mean()) < 2.0 and float(image.std()) < 2.0
        if (image.shape[1], image.shape[0]) != (self.screen_width, self.screen_height):
            image = cv2.resize(
                image, (self.screen_width, self.screen_height), interpolation=cv2.INTER_AREA
            )
        return image

    def _crop_to_client(self, image: np.ndarray) -> np.ndarray:
        """Drop the window chrome (title bar and borders) that WGC includes.

        WGC captures the whole window rect, while clicks are mapped to the
        client area and templates/saved frames are authored on the client
        area.  A decorated game window therefore shifts every UI element down
        by the title-bar height unless the frame is cropped back to the client.
        """
        frame_height, frame_width = image.shape[:2]
        try:
            _, _, window_width, window_height = self.window.window_rect()
            client_width, client_height = self.window.client_rect()
            offset_x, offset_y = self.window.client_offset()
        except Exception:
            return image
        if window_width <= 0 or window_height <= 0 or client_width <= 0 or client_height <= 0:
            return image
        scale_x = frame_width / window_width
        scale_y = frame_height / window_height
        left = max(0, min(frame_width - 1, round(offset_x * scale_x)))
        top = max(0, min(frame_height - 1, round(offset_y * scale_y)))
        right = max(left + 1, min(frame_width, round((offset_x + client_width) * scale_x)))
        bottom = max(top + 1, min(frame_height, round((offset_y + client_height) * scale_y)))
        if (right - left) < 32 or (bottom - top) < 32:
            return image
        if (left, top, right, bottom) == (0, 0, frame_width, frame_height):
            return image
        return image[top:bottom, left:right]

    def close(self) -> None:
        try:
            self._control.stop()
            self._control.wait()
        except Exception:
            pass

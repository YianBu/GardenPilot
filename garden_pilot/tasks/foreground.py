"""Foreground mouse and keyboard helpers for drag based activities."""

from __future__ import annotations

import ctypes
import time

import win32api
import win32con
import win32gui


class WindowRef:
    """Small window handle wrapper used by activities."""

    def __init__(self, hwnd: int) -> None:
        self.hwnd = int(hwnd)

    @property
    def exists(self) -> bool:
        return bool(self.hwnd) and bool(win32gui.IsWindow(self.hwnd))

    def bring_to_front(self) -> bool:
        if not self.exists:
            return False
        try:
            if win32gui.IsIconic(self.hwnd):
                win32gui.ShowWindow(self.hwnd, win32con.SW_RESTORE)
        except Exception:
            pass
        try:
            win32gui.SetForegroundWindow(self.hwnd)
            return True
        except Exception:
            pass
        # Windows refuses SetForegroundWindow for background processes unless the
        # calling thread shares input state with the foreground window.
        user32 = ctypes.windll.user32
        kernel32 = ctypes.windll.kernel32
        foreground = user32.GetForegroundWindow()
        target_thread = user32.GetWindowThreadProcessId(self.hwnd, None)
        foreground_thread = user32.GetWindowThreadProcessId(foreground, None) if foreground else 0
        current_thread = kernel32.GetCurrentThreadId()
        attached_foreground = False
        attached_target = False
        try:
            if foreground_thread and foreground_thread != current_thread:
                attached_foreground = bool(user32.AttachThreadInput(foreground_thread, current_thread, True))
            if target_thread and target_thread != current_thread:
                attached_target = bool(user32.AttachThreadInput(target_thread, current_thread, True))
            user32.SetForegroundWindow(self.hwnd)
        except Exception:
            return False
        finally:
            if attached_target:
                user32.AttachThreadInput(target_thread, current_thread, False)
            if attached_foreground:
                user32.AttachThreadInput(foreground_thread, current_thread, False)
        return True


class ForegroundInteraction:
    """Real cursor and keyboard input, scaled from capture pixels to the client."""

    def __init__(self, hwnd: int) -> None:
        self.hwnd = int(hwnd)
        self.frame_width = 1920
        self.frame_height = 1080

    def set_frame_size(self, width: int, height: int) -> None:
        if width > 0 and height > 0:
            self.frame_width, self.frame_height = int(width), int(height)

    def clickable(self) -> bool:
        if not self.hwnd or not win32gui.IsWindow(self.hwnd):
            return False
        try:
            foreground = win32gui.GetForegroundWindow()
            if not foreground:
                return False
            return win32gui.GetAncestor(foreground, win32con.GA_ROOT) == self.hwnd
        except Exception:
            return False

    def _client_point(self, x: float, y: float) -> tuple[int, int]:
        width, height = win32gui.GetClientRect(self.hwnd)[2:]
        return (
            round(float(x) * width / max(1, self.frame_width)),
            round(float(y) * height / max(1, self.frame_height)),
        )

    def _screen_point(self, x: float, y: float) -> tuple[int, int]:
        return win32gui.ClientToScreen(self.hwnd, self._client_point(x, y))

    def move(self, x: float, y: float) -> None:
        win32api.SetCursorPos(self._screen_point(x, y))

    def mouse_down(self, x: float, y: float) -> None:
        self.move(x, y)
        time.sleep(0.02)
        win32api.mouse_event(win32con.MOUSEEVENTF_LEFTDOWN, 0, 0, 0, 0)

    def mouse_up(self) -> None:
        win32api.mouse_event(win32con.MOUSEEVENTF_LEFTUP, 0, 0, 0, 0)

    def release(self) -> None:
        try:
            win32api.mouse_event(win32con.MOUSEEVENTF_LEFTUP, 0, 0, 0, 0)
        except Exception:
            pass

    def send_key(self, name: str, down_time: float = 0.08) -> None:
        key = str(name).lower()
        vk = win32api.VkKeyScan(key) & 0xFF if len(key) == 1 else 0
        if not vk:
            return
        win32api.keybd_event(vk, 0, 0, 0)
        time.sleep(down_time)
        win32api.keybd_event(vk, 0, win32con.KEYEVENTF_KEYUP, 0)

    def swipe(self, x1: float, y1: float, x2: float, y2: float, duration_ms: int = 600) -> None:
        steps = max(4, int(duration_ms / 25))
        self.mouse_down(x1, y1)
        try:
            for index in range(1, steps + 1):
                ratio = index / steps
                self.move(x1 + (x2 - x1) * ratio, y1 + (y2 - y1) * ratio)
                time.sleep(25 / 1000)
        finally:
            self.mouse_up()

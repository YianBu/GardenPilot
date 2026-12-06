"""Keyboard and mouse input for the game window.
"""

from __future__ import annotations

import time
from typing import Callable

import win32api
import win32con
import win32gui

VK_CODES = {
    "esc": 0x1B,
    "escape": 0x1B,
    "alt": 0x12,
    "shift": 0x10,
    "ctrl": 0x11,
    "space": 0x20,
    "enter": 0x0D,
    "tab": 0x09,
    "backspace": 0x08,
    "up": 0x26,
    "down": 0x28,
    "left": 0x25,
    "right": 0x27,
    "f1": 0x70,
    "f2": 0x71,
    "f3": 0x72,
    "f4": 0x73,
    "f5": 0x74,
    "f6": 0x75,
    "f7": 0x76,
    "f8": 0x77,
    "f9": 0x78,
    "f10": 0x79,
    "f11": 0x7A,
    "f12": 0x7B,
}

KEYEVENTF_KEYUP = 0x0002


def _vk(name: str) -> int:
    key = str(name).lower()
    if key in VK_CODES:
        return VK_CODES[key]
    if len(key) == 1:
        return win32api.VkKeyScan(key) & 0xFF
    raise KeyError(f"unknown key: {name}")


class GameInput:
    """Sends input through window messages or real foreground input.

    Background messages are the gentle default for games that accept them;
    the foreground mode drives the real cursor and keyboard, which is what
    clients with an input guard expect.
    """

    def __init__(self, hwnd: int, client_size, use_foreground: bool = False) -> None:
        self.hwnd = hwnd
        self.client_size = client_size
        self.use_foreground = use_foreground
        self._local = (0, 0)

    # ------------------------------------------------------------ plumbing
    def activate(self) -> None:
        try:
            win32gui.PostMessage(self.hwnd, win32con.WM_ACTIVATE, win32con.WA_ACTIVE, 0)
        except Exception:
            pass

    def focus(self) -> None:
        """Bring the window to the front for real-input mode."""
        try:
            if win32gui.GetForegroundWindow() == self.hwnd:
                return
            win32gui.SetForegroundWindow(self.hwnd)
        except Exception:
            try:
                import ctypes

                ctypes.windll.user32.SetForegroundWindow(self.hwnd)
            except Exception:
                pass
        time.sleep(0.05)

    def _target_and_local(self, x: int, y: int) -> tuple[int, int, int]:
        screen_x, screen_y = win32gui.ClientToScreen(self.hwnd, (int(x), int(y)))
        target = self.hwnd
        try:
            hit = win32gui.WindowFromPoint((screen_x, screen_y))
            if hit and hit != self.hwnd and win32gui.GetAncestor(hit, win32con.GA_ROOT) == self.hwnd:
                target = hit
        except Exception:
            pass
        local_x, local_y = win32gui.ScreenToClient(target, (screen_x, screen_y))
        return target, int(local_x), int(local_y)

    def _screen_point(self, x: int, y: int) -> tuple[int, int]:
        width, height = self.client_size()
        ratio_x = 1.0 if width <= 0 else x / width
        ratio_y = 1.0 if height <= 0 else y / height
        # Map the normalised point back through the live client size so the
        # click stays correct when the game is not at the capture resolution.
        return win32gui.ClientToScreen(self.hwnd, (int(x), int(y)))

    # --------------------------------------------------------------- mouse
    def click_norm(self, x_ratio: float, y_ratio: float, down_time: float = 0.2, after_sleep: float = 0.0) -> None:
        width, height = self.client_size()
        self.click_px(round(x_ratio * width), round(y_ratio * height), down_time, after_sleep)

    def click_px(self, x: int, y: int, down_time: float = 0.2, after_sleep: float = 0.0) -> None:
        self._mouse_px(x, y, down_time, "left")
        if after_sleep > 0:
            time.sleep(after_sleep)

    def right_click_norm(self, x_ratio: float, y_ratio: float, down_time: float = 0.08, after_sleep: float = 0.0) -> None:
        width, height = self.client_size()
        self.right_click_px(round(x_ratio * width), round(y_ratio * height), down_time, after_sleep)

    def right_click_px(self, x: int, y: int, down_time: float = 0.08, after_sleep: float = 0.0) -> None:
        self._mouse_px(x, y, down_time, "right")
        if after_sleep > 0:
            time.sleep(after_sleep)

    def middle_click_norm(self, x_ratio: float, y_ratio: float, down_time: float = 0.08, after_sleep: float = 0.0) -> None:
        width, height = self.client_size()
        self._mouse_px(round(x_ratio * width), round(y_ratio * height), down_time, "middle")
        if after_sleep > 0:
            time.sleep(after_sleep)

    def _mouse_px(self, x: int, y: int, down_time: float, button: str) -> None:
        if self.use_foreground:
            self.focus()
            screen_x, screen_y = win32gui.ClientToScreen(self.hwnd, (int(x), int(y)))
            win32api.SetCursorPos((screen_x, screen_y))
            time.sleep(0.03)
            if button == "right":
                down, up = win32con.MOUSEEVENTF_RIGHTDOWN, win32con.MOUSEEVENTF_RIGHTUP
            elif button == "middle":
                down, up = win32con.MOUSEEVENTF_MIDDLEDOWN, win32con.MOUSEEVENTF_MIDDLEUP
            else:
                down, up = win32con.MOUSEEVENTF_LEFTDOWN, win32con.MOUSEEVENTF_LEFTUP
            win32api.mouse_event(down, 0, 0, 0, 0)
            time.sleep(down_time)
            win32api.mouse_event(up, 0, 0, 0, 0)
            return

        self.activate()
        target, local_x, local_y = self._target_and_local(x, y)
        position = win32api.MAKELONG(local_x, local_y)
        if button == "right":
            down_flag, down_msg, up_msg = win32con.MK_RBUTTON, win32con.WM_RBUTTONDOWN, win32con.WM_RBUTTONUP
        elif button == "middle":
            down_flag, down_msg, up_msg = win32con.MK_MBUTTON, win32con.WM_MBUTTONDOWN, win32con.WM_MBUTTONUP
        else:
            down_flag, down_msg, up_msg = win32con.MK_LBUTTON, win32con.WM_LBUTTONDOWN, win32con.WM_LBUTTONUP
        win32gui.PostMessage(target, win32con.WM_MOUSEMOVE, 0, position)
        time.sleep(0.02)
        win32gui.PostMessage(target, down_msg, down_flag, position)
        time.sleep(down_time)
        win32gui.PostMessage(target, up_msg, 0, position)

    def move_px(self, x: int, y: int) -> None:
        if self.use_foreground:
            self.focus()
            win32api.SetCursorPos(win32gui.ClientToScreen(self.hwnd, (int(x), int(y))))
            return
        self.activate()
        target, local_x, local_y = self._target_and_local(x, y)
        win32gui.PostMessage(target, win32con.WM_MOUSEMOVE, 0, win32api.MAKELONG(local_x, local_y))

    def scroll_px(self, x: int, y: int, notches: int) -> None:
        """Scroll the wheel at a client point; positive scrolls up."""
        delta = 120 * int(notches)
        if self.use_foreground:
            self.focus()
            win32api.SetCursorPos(win32gui.ClientToScreen(self.hwnd, (int(x), int(y))))
            time.sleep(0.02)
            win32api.mouse_event(win32con.MOUSEEVENTF_WHEEL, 0, 0, delta, 0)
            return
        self.activate()
        target, local_x, local_y = self._target_and_local(x, y)
        win32gui.PostMessage(target, win32con.WM_MOUSEWHEEL, (delta & 0xFFFF) << 16, win32api.MAKELONG(local_x, local_y))

    def scroll_norm(self, x_ratio: float, y_ratio: float, notches: int) -> None:
        width, height = self.client_size()
        self.scroll_px(round(x_ratio * width), round(y_ratio * height), notches)

    # ------------------------------------------------------------ keyboard
    def key_down(self, name: str) -> None:
        vk = _vk(name)
        if self.use_foreground:
            self.focus()
            win32api.keybd_event(vk, win32api.MapVirtualKey(vk, 0), 0, 0)
            return
        scan = win32api.MapVirtualKey(vk, 0)
        win32gui.PostMessage(self.hwnd, win32con.WM_KEYDOWN, vk, (scan << 16) | 1)

    def key_up(self, name: str) -> None:
        vk = _vk(name)
        if self.use_foreground:
            win32api.keybd_event(vk, win32api.MapVirtualKey(vk, 0), KEYEVENTF_KEYUP, 0)
            return
        scan = win32api.MapVirtualKey(vk, 0)
        win32gui.PostMessage(self.hwnd, win32con.WM_KEYUP, vk, (scan << 16) | 1 | (1 << 30) | (1 << 31))

    def send_key(self, name: str, down_time: float = 0.05) -> None:
        if self.use_foreground:
            self.focus()
        else:
            self.activate()
        self.key_down(name)
        time.sleep(down_time)
        self.key_up(name)

    def press(self, name: str, times: int = 1, interval: float = 0.12, down_time: float = 0.05) -> None:
        for index in range(max(1, int(times))):
            self.send_key(name, down_time=down_time)
            if index + 1 < times:
                time.sleep(interval)

    def hold(self, name: str, seconds: float, stop: Callable[[], bool] | None = None) -> None:
        """Hold a key for *seconds*, releasing it even when stopped."""
        self.key_down(name)
        try:
            deadline = time.time() + max(0.0, seconds)
            while True:
                if stop is not None and stop():
                    return
                remaining = deadline - time.time()
                if remaining <= 0:
                    return
                time.sleep(min(0.05, remaining))
        finally:
            self.key_up(name)

    def back(self) -> None:
        self.send_key("esc")

    def alt_click_norm(self, x_ratio: float, y_ratio: float, after_sleep: float = 0.0) -> None:
        self.activate()
        self.key_down("alt")
        time.sleep(0.05)
        self.click_norm(x_ratio, y_ratio, down_time=0.05)
        time.sleep(0.02)
        self.key_up("alt")
        if after_sleep > 0:
            time.sleep(after_sleep)

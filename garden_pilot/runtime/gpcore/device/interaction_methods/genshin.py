"""Window-message input with optional foreground pointer movement."""
import ctypes
from ctypes import wintypes
import time

import win32api
import win32con

from .post_message import PostMessageInteraction


class MOUSEINPUT(ctypes.Structure):
    _fields_ = [(name, kind) for name, kind in zip(
        ("dx", "dy", "mouseData", "dwFlags", "time", "dwExtraInfo"),
        (wintypes.LONG, wintypes.LONG, wintypes.DWORD, wintypes.DWORD,
         wintypes.DWORD, ctypes.POINTER(wintypes.ULONG)))]


class INPUT(ctypes.Structure):
    _fields_ = [("type", wintypes.DWORD), ("mi", MOUSEINPUT)]


def SendInput(count, inputs, size):
    send = ctypes.windll.user32.SendInput
    send.argtypes = [wintypes.UINT, ctypes.c_void_p, ctypes.c_int]
    send.restype = wintypes.UINT
    return send(count, ctypes.cast(inputs, ctypes.c_void_p), size)


class GenshinInteraction(PostMessageInteraction):
    @property
    def post_interaction(self):
        return self

    def activate(self, hwnd=None):
        if self._valid_target(self.hwnd if hwnd is None else hwnd):
            self.hwnd_window.to_handle_mute = False
        return super().activate(hwnd)

    def deactivate(self, hwnd=None):
        try:
            return super().deactivate(hwnd)
        finally:
            self.hwnd_window.to_handle_mute = True

    def send_key(self, key, down_time=.02):
        if down_time > .1 or len(str(key)) != 1:
            return super().send_key(key, down_time)
        if self.send_key_down(key) is False:
            return False
        try:
            self.input_text(str(key).upper(), activate=False)
            time.sleep(max(0., down_time))
        finally:
            self.send_key_up(key)
        return True

    def move(self, x, y, down_btn=0):
        if min(x, y) >= 0 and self._valid_target(self.hwnd) and self.hwnd_window.is_foreground():
            win32api.SetCursorPos(tuple(map(int, self.capture.get_abs_cords(x, y))))
        return super().move(x, y, down_btn)

    def scroll(self, x, y, scroll_amount):
        if self._valid_target(self.hwnd) and self.hwnd_window.is_foreground():
            if min(x, y) >= 0:
                win32api.SetCursorPos(tuple(map(int, self.capture.get_abs_cords(x, y))))
            win32api.mouse_event(win32con.MOUSEEVENTF_WHEEL, 0, 0, round(120 * scroll_amount), 0)
            return True
        return super().scroll(x, y, scroll_amount)

    def can_move_mouse_relative(self):
        return self._valid_target(self.hwnd) and self.hwnd_window.is_foreground()

    def move_mouse_relative(self, dx, dy):
        if not self.can_move_mouse_relative():
            return False
        packet = INPUT(0, MOUSEINPUT(int(dx), int(dy), 0, win32con.MOUSEEVENTF_MOVE, 0, None))
        return SendInput(1, ctypes.byref(packet), ctypes.sizeof(packet)) == 1

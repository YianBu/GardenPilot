"""Background Win32 input restricted to the bound game window and its children."""

import time
from threading import RLock

import pywintypes
import win32api
import win32con
import win32gui

from garden_pilot.runtime.engine.window_frames import window_owner, window_ready
from .base import BaseInteraction
from .keys import get_mouse_button, vk_key_dict


_MOUSE = {
    "left": (win32con.WM_LBUTTONDOWN, win32con.WM_LBUTTONUP, win32con.MK_LBUTTON),
    "right": (win32con.WM_RBUTTONDOWN, win32con.WM_RBUTTONUP, win32con.MK_RBUTTON),
    "middle": (win32con.WM_MBUTTONDOWN, win32con.WM_MBUTTONUP, win32con.MK_MBUTTON),
}


class PostMessageInteraction(BaseInteraction):
    def __init__(self, capture, hwnd_window):
        super().__init__(capture)
        self.hwnd_window = hwnd_window
        self.mouse_pos = self.bg_mouse_pos = (0, 0)
        self._dynamic_target_hwnd = 0
        self._dispatch_lock = RLock()
        self._keyboard_targets = {}
        self._button_targets = {}

    @property
    def hwnd(self):
        dynamic = self._dynamic_target_hwnd
        if dynamic and self._valid_target(dynamic, ready=False):
            return dynamic
        return self.hwnd_window.top_hwnd or self.hwnd_window.hwnd

    def _valid_target(self, target, *, ready=True):
        window = self.hwnd_window
        main = window.hwnd
        owner = window_owner(main)
        identity = window_owner(target)
        if owner is None or identity is None or (ready and not window_ready(main)):
            return False
        original = getattr(window, "_identity", owner)
        if original is not None and original != owner:
            return False
        allowed = {main, getattr(window, "top_hwnd", 0)}
        allowed.update(row[0] for row in (getattr(window, "hwnds", None) or ()))
        if target in allowed:
            # Companion windows are admitted by the game window selector.
            return not ready or window_ready(target)
        return identity[1] == owner[1] and bool(win32gui.IsChild(main, target))

    @staticmethod
    def _send(target, message, data, lparam):
        try:
            win32gui.PostMessage(target, message, data, lparam)
            return True
        except (OSError, pywintypes.error):
            return False

    def post(self, message, wParam=0, lParam=0, hwnd=None):
        target = self.hwnd if hwnd is None else hwnd
        if not self._valid_target(target):
            return False
        return self._send(target, message, wParam, lParam)

    def activate(self, hwnd=None):
        return self.post(win32con.WM_ACTIVATE, win32con.WA_ACTIVE, 0, hwnd)

    def deactivate(self, hwnd=None):
        return self.post(win32con.WM_ACTIVATE, win32con.WA_INACTIVE, 0, hwnd)

    def try_activate(self, force=False):
        target = self.hwnd
        if force or not self.hwnd_window.is_foreground():
            for handle in dict.fromkeys((self.hwnd_window.hwnd, target)):
                if handle:
                    self.activate(handle)

    def make_lparam(self, vk_code, is_up=False):
        scan = win32api.MapVirtualKey(vk_code, 0)
        extended = vk_code in (0x21, 0x22, 0x23, 0x24, 0x25, 0x26, 0x27, 0x28, 0x2d, 0x2e, 0xa3, 0xa5)
        return 1 | ((scan & 0xff) << 16) | (int(extended) << 24) | (0xc0000000 if is_up else 0)

    def get_key_by_str(self, key):
        normalized = str(key).upper()
        if normalized in vk_key_dict:
            return vk_key_dict[normalized]
        if len(normalized) == 1:
            mapped = win32api.VkKeyScan(normalized)
            if mapped != -1:
                return mapped & 0xff
        raise ValueError(f"无法识别游戏键 {key}")

    def send_key_down(self, key, activate=True):
        with self._dispatch_lock:
            if activate:
                self.try_activate()
            code = self.get_key_by_str(key)
            target = self.hwnd
            owner = window_owner(target)
            pressed = self.post(win32con.WM_KEYDOWN, code, self.make_lparam(code), target)
            if pressed is not False:
                self._keyboard_targets[code] = target, owner
            return pressed

    def _release_key(self, code, held):
        target, owner = held
        return (owner is not None and window_owner(target) == owner
                and self._send(target, win32con.WM_KEYUP, code, self.make_lparam(code, True)))

    def send_key_up(self, key):
        with self._dispatch_lock:
            code = self.get_key_by_str(key)
            held = self._keyboard_targets.pop(code, None)
            if held:
                return self._release_key(code, held)
            return self.post(win32con.WM_KEYUP, code, self.make_lparam(code, True))

    def send_key(self, key, down_time=.01):
        super().send_key(key, down_time)
        down = self.send_key_down(key)
        if down is False:
            return False
        try:
            time.sleep(max(0., down_time))
        finally:
            self.send_key_up(key)
        return True

    def input_text(self, text, activate=True):
        if activate:
            self.try_activate()
        target = self.hwnd
        encoded = text.encode("utf-16-le")
        for offset in range(0, len(encoded), 2):
            if not self.post(win32con.WM_CHAR, int.from_bytes(encoded[offset:offset + 2], "little"), 1, target):
                return False
        return True

    def update_mouse_pos(self, x, y, activate=True):
        if activate:
            self.try_activate()
        base = self.hwnd_window.top_hwnd or self.hwnd_window.hwnd
        if x < 0 or y < 0:
            x, y = self.bg_mouse_pos
        else:
            x, y = self.hwnd_window.get_top_window_cords(x, y)
            self.bg_mouse_pos = (x, y)
        if not self._valid_target(base, ready=False):
            raise ValueError("游戏窗口已失效")
        absolute = win32gui.ClientToScreen(base, (int(x), int(y)))
        target = base
        for row in self.hwnd_window.hwnds:
            hwnd, _, width, height, left, top = row[:6]
            if left <= absolute[0] < left + width and top <= absolute[1] < top + height and self._valid_target(hwnd):
                target = hwnd
                break
        self._dynamic_target_hwnd = target
        self.mouse_pos = win32gui.ScreenToClient(target, absolute)
        return win32api.MAKELONG(*self.mouse_pos)

    def move(self, x, y, down_btn=0):
        return self.post(win32con.WM_MOUSEMOVE, down_btn, self.update_mouse_pos(x, y, activate=False))

    @staticmethod
    def _button(key):
        key = str(key).lower()
        if key in _MOUSE:
            return _MOUSE[key]
        side = get_mouse_button(key)
        if side:
            high = side << 16
            flag = win32con.MK_XBUTTON1 if side == 1 else win32con.MK_XBUTTON2
            return win32con.WM_XBUTTONDOWN, win32con.WM_XBUTTONUP, high | flag
        raise ValueError(f"无法识别鼠标键 {key}")

    def mouse_down(self, x=-1, y=-1, name=None, key="left"):
        with self._dispatch_lock:
            pos = self.update_mouse_pos(x, y)
            target = self.hwnd
            owner = window_owner(target)
            down, up, flags = self._button(key)
            sent = self.post(down, flags, pos, target)
            if sent is not False:
                self._button_targets[key] = target, owner, up, flags & 0xffff0000, pos
            return sent

    def _release_button(self, held):
        target, owner, up, high, pos = held
        return (owner is not None and window_owner(target) == owner
                and self._send(target, up, high, pos))

    def mouse_up(self, key="left"):
        with self._dispatch_lock:
            held = self._button_targets.pop(key, None)
            if held:
                return self._release_button(held)
            _, up, flags = self._button(key)
            return self.post(up, flags & 0xffff0000, win32api.MAKELONG(*self.mouse_pos))

    def click(self, x=-1, y=-1, move_back=False, name=None, down_time=.01, move=True, key="left"):
        if move and x >= 0 and y >= 0:
            self.move(x, y)
        if self.mouse_down(x, y, name, key) is False:
            return False
        try:
            time.sleep(max(0., down_time))
        finally:
            self.mouse_up(key)
        return True

    def right_click(self, x=-1, y=-1, move_back=False, name=None):
        return self.click(x, y, move_back, name, key="right")

    def scroll(self, x, y, scroll_amount):
        self.update_mouse_pos(x, y)
        px, py = win32gui.ClientToScreen(self.hwnd, self.mouse_pos)
        return self.post(win32con.WM_MOUSEWHEEL, (round(scroll_amount * 120) & 0xffff) << 16,
                         win32api.MAKELONG(px, py))

    def swipe(self, x1, y1, x2, y2, duration=3, settle_time=0):
        if self.mouse_down(x1, y1) is False:
            return False
        try:
            steps = max(2, int(duration / 16))
            for step in range(1, steps + 1):
                fraction = step / steps
                if self.move(x1 + (x2 - x1) * fraction, y1 + (y2 - y1) * fraction, win32con.MK_LBUTTON) is False:
                    return False
                time.sleep(max(0., duration / 1000 / steps))
            time.sleep(max(0., settle_time))
        finally:
            self.mouse_up()
        return True

    def should_capture(self):
        return bool(self.hwnd_window.exists and window_ready(self.hwnd_window.hwnd))

    def on_destroy(self):
        with self._dispatch_lock:
            for code, held in self._keyboard_targets.items():
                self._release_key(code, held)
            for held in self._button_targets.values():
                self._release_button(held)
            self._keyboard_targets.clear()
            self._button_targets.clear()

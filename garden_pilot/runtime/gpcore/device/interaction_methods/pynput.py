"""Foreground keyboard and pointer control with release on shutdown."""
from threading import RLock
import time

from garden_pilot.runtime.engine.window_frames import window_ready
from .base import BaseInteraction
from .keys import get_mouse_button, vk_key_dict


class PynputInteraction(BaseInteraction):
    def __init__(self, capture, hwnd_window):
        super().__init__(capture)
        self.hwnd_window = hwnd_window
        self.check_clickable = True
        self._lock = RLock()
        self._keys = {}
        self._buttons = {}

    def clickable(self):
        handle = self.hwnd_window.hwnd
        return bool(handle and window_ready(handle) and
                    (not self.check_clickable or self.hwnd_window.is_foreground()))

    def should_capture(self):
        return self.clickable()

    def on_run(self):
        self.hwnd_window.bring_to_front()

    def _parse_key(self, key):
        from pynput.keyboard import Key, KeyCode

        name = str(key).lower()
        if len(name) == 1:
            return name
        code = vk_key_dict.get(name.upper())
        if code is not None:
            return KeyCode.from_vk(code)
        return getattr(Key, name)

    def get_mouse_button(self, key):
        from pynput.mouse import Button

        side = get_mouse_button(key)
        return getattr(Button, f"x{side}" if side else str(key).lower())

    def _key_target(self, key):
        from pynput import keyboard, mouse

        if get_mouse_button(key):
            return mouse.Controller(), self.get_mouse_button(key)
        return keyboard.Controller(), self._parse_key(key)

    def _press(self, registry, key, target):
        if key not in registry:
            device, button = target
            device.press(button)
            registry[key] = device, button
        return True

    def _release(self, registry, key):
        held = registry.get(key)
        if held:
            device, button = held
            device.release(button)
            registry.pop(key, None)
        return bool(held)

    def send_key_down(self, key):
        key = str(key).lower()
        with self._lock:
            return self.clickable() and self._press(self._keys, key, self._key_target(key))

    def send_key_up(self, key):
        with self._lock:
            return self._release(self._keys, str(key).lower())

    def send_key(self, key, down_time=.01):
        super().send_key(key, down_time)
        if not self.send_key_down(key):
            return False
        try:
            time.sleep(max(0., down_time))
        finally:
            self.send_key_up(key)
        return True

    def move(self, x, y):
        from pynput.mouse import Controller

        if not self.clickable():
            return False
        Controller().position = self.capture.get_abs_cords(x, y)
        return True

    def mouse_down(self, x=-1, y=-1, name=None, key="left"):
        from pynput.mouse import Controller

        with self._lock:
            if not self.clickable() or (min(x, y) >= 0 and not self.move(x, y)):
                return False
            return self._press(self._buttons, str(key).lower(), (Controller(), self.get_mouse_button(key)))

    def mouse_up(self, key="left"):
        with self._lock:
            return self._release(self._buttons, str(key).lower())

    def click(self, x=-1, y=-1, move_back=False, name=None, down_time=.01, move=False, key="left"):
        from pynput.mouse import Controller

        pointer = Controller()
        previous = pointer.position if move_back else None
        if not self.mouse_down(x, y, name, key):
            return False
        try:
            time.sleep(max(0., down_time))
        finally:
            try:
                self.mouse_up(key)
            finally:
                if previous is not None and self.clickable():
                    pointer.position = previous
        return True

    def scroll(self, x, y, scroll_amount):
        from pynput.mouse import Controller

        if not self.clickable() or (min(x, y) >= 0 and not self.move(x, y)):
            return False
        Controller().scroll(0, scroll_amount)
        return True

    def swipe(self, x1, y1, x2, y2, duration, settle_time=0):
        if not self.mouse_down(x1, y1):
            return False
        try:
            steps = max(1, int(duration / 16))
            interval = max(0., duration) / (1000 * steps)
            for part in range(1, steps + 1):
                time.sleep(interval)
                scale = part / steps
                if not self.move(x1 + (x2 - x1) * scale, y1 + (y2 - y1) * scale):
                    return False
            if settle_time:
                time.sleep(settle_time)
        finally:
            self.mouse_up()
        return True

    def input_text(self, text):
        from pynput.keyboard import Controller

        if not self.clickable():
            return False
        Controller().type(str(text))
        return True

    def on_destroy(self):
        import logging

        with self._lock:
            for registry in (self._buttons, self._keys):
                for key in tuple(registry):
                    try:
                        self._release(registry, key)
                    except OSError:
                        logging.getLogger(__name__).warning("无法释放输入 %s", key, exc_info=True)

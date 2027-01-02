"""游戏窗口前台输入。失焦时禁止开始动作，已按下的键仍须释放。"""
import time

from gpcore.device.interaction_methods.pynput import PynputInteraction as DesktopInput
from gpcore.device.interaction_methods.keys import is_mouse_button
from .drag import perform_drag


class PynputInteraction(DesktopInput):
    def __init__(self, capture, hwnd_window, keep_on_top=None):
        super().__init__(capture, hwnd_window)
        manager = getattr(hwnd_window, "device_manager", None)
        self.keep_on_top = (getattr(manager, "in_child_session", False)
                            if keep_on_top is None else keep_on_top)
        self.next_focus_attempt = 0

    def clickable(self):
        if super().clickable():
            return True
        if not self.keep_on_top or not self.hwnd_window.exists:
            return False
        now = time.monotonic()
        if now >= self.next_focus_attempt:
            self.next_focus_attempt = now + 0.5
            self.hwnd_window.bring_to_front()
        return self.hwnd_window.is_foreground()

    def _key_controller(self, key):
        from pynput import keyboard, mouse
        if is_mouse_button(key):
            return mouse.Controller(), self.get_mouse_button(key)
        return keyboard.Controller(), self._parse_key(key)

    def send_key(self, key, down_time=0.01):
        if self.clickable():
            device, button = self._key_controller(key)
            device.press(button)
            try:
                time.sleep(down_time)
            finally:
                device.release(button)

    def send_key_down(self, key):
        if self.clickable():
            device, button = self._key_controller(key)
            device.press(button)

    def send_key_up(self, key):
        device, button = self._key_controller(key)
        device.release(button)

    def mouse_up(self, key="left"):
        from pynput import mouse
        mouse.Controller().release(self.get_mouse_button(key))

    def swipe(self, x1, y1, x2, y2, duration, settle_time=0):
        if not self.clickable():
            return
        from pynput import mouse
        pointer = mouse.Controller()

        def move(x, y):
            if not self.clickable():
                raise RuntimeError("拖动期间窗口失去焦点")
            pointer.position = self.capture.get_abs_cords(x, y)

        def press(x, y):
            move(x, y)
            pointer.press(mouse.Button.left)

        def release(x, y):
            pointer.release(mouse.Button.left)

        perform_drag(x1, y1, x2, y2, duration / 1000, down=press, up=release,
                     move=move, move_held=move, settle_time=settle_time)

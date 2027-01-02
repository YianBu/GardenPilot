"""Game input sent only to the attached, authorized Playwright page."""

import asyncio
import math
import logging

from garden_pilot.runtime.engine.errors import CaptureException
from .base import BaseInteraction


_log = logging.getLogger("gpcore.browser_input")

_KEY_NAMES = {
    "esc": "Escape", "escape": "Escape", "enter": "Enter", "return": "Enter",
    "space": "Space", "backspace": "Backspace", "tab": "Tab",
    "left": "ArrowLeft", "right": "ArrowRight", "up": "ArrowUp", "down": "ArrowDown",
    "win": "Meta", "windows": "Meta", "command": "Meta", "cmd": "Meta", "meta": "Meta",
    "cmd_l": "MetaLeft", "cmd_r": "MetaRight",
    "control": "Control", "ctrl": "Control", "alt": "Alt", "shift": "Shift", "alt_gr": "AltRight",
    "pageup": "PageUp", "page_up": "PageUp", "pagedown": "PageDown", "page_down": "PageDown",
    "capslock": "CapsLock", "caps_lock": "CapsLock", "numlock": "NumLock", "num_lock": "NumLock",
    "scrolllock": "ScrollLock", "scroll_lock": "ScrollLock", "printscreen": "PrintScreen", "print_screen": "PrintScreen",
}
for family, canonical in (("ctrl", "Control"), ("shift", "Shift"), ("alt", "Alt")):
    for side, suffix in (("l", "Left"), ("r", "Right")):
        _KEY_NAMES[f"{side}{family}"] = canonical + suffix
        _KEY_NAMES[f"{family}_{side}"] = canonical + suffix
_KEY_NAMES.update(lcontrol="ControlLeft", rcontrol="ControlRight")


class BrowserInteraction(BaseInteraction):
    def __init__(self, capture):
        super().__init__(capture)
        self._held_keys = {}
        self._held_buttons = {}
        self._position = (0, 0)

    def _map_key(self, key):
        value = str(key).lower()
        return _KEY_NAMES.get(value, value if len(value) == 1 else value.title())

    def _require_page(self, page):
        if self.capture.exit_event.is_set() or not self.capture.connected() or not self.capture.page_ready(page):
            raise CaptureException("云游戏页面或窗口已变化，取消输入")

    def _send(self, action, cleanup=False):
        page = self.capture.page
        if not cleanup:
            self._require_page(page)
        if page is None:
            return False

        async def invoke():
            if not cleanup:
                self._require_page(page)
            if page.is_closed():
                return False
            await action(page)
            return True

        return self.capture.run_in_loop(invoke(), timeout=8, cleanup=cleanup)

    async def _move_to(self, page, x, y):
        self._require_page(page)
        width, height = self.capture._size
        if not (math.isfinite(x) and math.isfinite(y) and 0 <= x < width and 0 <= y < height):
            raise CaptureException("点击位置超出云游戏画面")
        await page.mouse.move(x, y)
        self._position = (x, y)

    def send_key(self, key, down_time=.02):
        mapped = self._map_key(key)

        async def tap(page):
            try:
                await page.keyboard.down(mapped)
                await asyncio.sleep(max(0., down_time))
            finally:
                await page.keyboard.up(mapped)

        return self._send(tap)

    def send_key_down(self, key):
        mapped = self._map_key(key)

        async def press(page):
            self._held_keys[mapped] = page
            await page.keyboard.down(mapped)

        return self._send(press)

    def send_key_up(self, key):
        mapped = self._map_key(key)

        async def release(page):
            original = self._held_keys.pop(mapped, page)
            if not original.is_closed():
                await original.keyboard.up(mapped)

        return self._send(release, cleanup=True)

    def release_modifiers(self):
        async def cleanup(page):
            keys = dict(self._held_keys)
            for key in ("Shift", "Control", "Alt", "Meta"):
                keys.setdefault(key, page)
            for key, original in keys.items():
                try:
                    if not original.is_closed():
                        await original.keyboard.up(key)
                    self._held_keys.pop(key, None)
                except Exception:
                    _log.warning("无法释放云游戏按键", exc_info=True)

        return self._send(cleanup, cleanup=True)

    def mouse_down(self, x=-1, y=-1, name=None, key="left"):
        async def press(page):
            if x != -1 and y != -1:
                await self._move_to(page, x, y)
            self._held_buttons[key] = page
            await page.mouse.down(button=key)

        return self._send(press)

    def mouse_up(self, key="left"):
        async def release(page):
            original = self._held_buttons.pop(key, page)
            if not original.is_closed():
                await original.mouse.up(button=key)

        return self._send(release, cleanup=True)

    def move(self, x, y):
        return self._send(lambda page: self._move_to(page, x, y))

    def move_mouse_relative(self, dx, dy):
        async def move_from_current_position(page):
            width, height = self.capture._size
            if width <= 0 or height <= 0:
                raise CaptureException("云游戏画面尺寸无效，取消移动")
            x, y = self._position
            x = min(max(0, x + dx), width - 1)
            y = min(max(0, y + dy), height - 1)
            await self._move_to(page, x, y)

        return self._send(move_from_current_position)

    def scroll(self, x, y, scroll_amount):
        async def scroll_at(page):
            if x != -1 and y != -1:
                await self._move_to(page, x, y)
            await page.mouse.wheel(0, -100 * scroll_amount)

        return self._send(scroll_at)

    def click(self, x=-1, y=-1, move_back=False, name=None, down_time=.01, move=True, key="left"):
        async def click_at(page):
            previous = self._position
            if x != -1 and y != -1:
                await self._move_to(page, x, y)
            try:
                await page.mouse.down(button=key)
                await asyncio.sleep(max(0., down_time))
            finally:
                await page.mouse.up(button=key)
            if move_back:
                await self._move_to(page, *previous)

        return self._send(click_at)

    def input_text(self, text):
        return self._send(lambda page: page.keyboard.type(text))

    def swipe(self, x1, y1, x2, y2, duration, settle_time=0):
        async def drag(page):
            await self._move_to(page, x1, y1)
            try:
                await page.mouse.down()
                steps = max(2, round(duration / 16))
                for number in range(1, steps + 1):
                    phase = number / steps
                    await self._move_to(page, x1 + phase * (x2 - x1), y1 + phase * (y2 - y1))
                    await asyncio.sleep(max(0., duration / steps / 1000))
                await asyncio.sleep(max(0., settle_time))
            finally:
                await page.mouse.up()

        return self._send(drag)

    def should_capture(self):
        return self.capture.connected()

    def on_destroy(self):
        for button in tuple(self._held_buttons):
            try:
                self.mouse_up(button)
            except Exception:
                _log.debug("浏览器已断开，无法发送鼠标松开事件", exc_info=True)
        try:
            self.release_modifiers()
        except Exception:
            _log.debug("浏览器已断开，无法发送按键松开事件", exc_info=True)

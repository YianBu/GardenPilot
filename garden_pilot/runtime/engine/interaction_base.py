"""Common contract for browser and Windows game input backends."""

from time import monotonic
import logging


_log = logging.getLogger("gpcore.input")


class BaseInteraction:
    KEY_LOG_INTERVAL = 1.0

    def __init__(self, capture):
        self.capture = capture
        self._key_log = {}

    def should_capture(self):
        return True

    def send_key(self, key, down_time=.02):
        now = monotonic()
        if now - self._key_log.get(key, -100.) >= self.KEY_LOG_INTERVAL:
            self._key_log[key] = now
            _log.debug("Sending key %s", key)

    def send_key_down(self, key):
        pass

    def send_key_up(self, key):
        pass

    def move(self, x, y):
        pass

    def swipe(self, from_x, from_y, to_x, to_y, duration, settle_time=0):
        pass

    def click(self, x=-1, y=-1, move_back=False, name=None, move=True, down_time=.05, key="left"):
        pass

    def on_run(self):
        pass

    def input_text(self, text):
        pass

    def back(self):
        self.send_key("esc")

    def scroll(self, x, y, scroll_amount):
        pass

    def on_destroy(self):
        pass

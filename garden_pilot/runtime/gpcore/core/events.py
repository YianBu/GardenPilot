"""Thread-safe synchronous engine notifications, scoped to a run."""
from dataclasses import dataclass
from threading import RLock
import logging


@dataclass
class EventMessage:
    name: str
    args: tuple = ()


class EventSignal:
    def __init__(self, *types):
        self._handlers = []
        self._lock = RLock()

    def connect(self, callback, *args, **kwargs):
        with self._lock:
            if callback not in self._handlers:
                self._handlers.append(callback)
        return callback

    def disconnect(self, callback=None):
        with self._lock:
            if callback is None:
                self._handlers.clear()
            elif callback in self._handlers:
                self._handlers.remove(callback)

    def emit(self, *args, **kwargs):
        with self._lock:
            listeners = tuple(self._handlers)
        for listener in listeners:
            try:
                listener(*args, **kwargs)
            except Exception:
                logging.getLogger(__name__).exception("事件监听失败")


class Events:
    def __getattr__(self, name):
        if name.startswith("_"):
            raise AttributeError(name)
        return vars(self).setdefault(name, EventSignal())

    def emit_draw_box(self, key=None, boxes=None, color=None, frame=None, debug=True):
        self.draw_box.emit(key, boxes, color, frame, debug)

communicate = Events()

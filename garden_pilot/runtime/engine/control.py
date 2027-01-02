"""Cooperative cancellation and time limits shared by engine adapters."""

from __future__ import annotations

import time
from enum import Enum
from threading import Lock


class StopReason(Enum):
    CANCELLED = "用户停止"
    DEADLINE = "达到设定运行时长"
    NO_PROGRESS = "长时间无进度中止"


class RunControl:
    """Latch the first stop reason so cleanup time cannot change a completed result."""

    def __init__(self, cancelled, *, max_seconds=0, idle_timeout=0, clock=time.monotonic):
        self.cancelled = cancelled
        self.max_seconds = max_seconds
        self.idle_timeout = idle_timeout
        self.clock = clock
        self._lock = Lock()
        self._started = None
        self._activity = None
        self._reason = None
        self._finished = False

    def begin(self):
        with self._lock:
            self._started = self._activity = self.clock()

    def activity(self):
        with self._lock:
            self._activity = self.clock()

    def _read_reason(self):
        if self._reason is not None or self._finished:
            return self._reason
        if self.cancelled():
            self._reason = StopReason.CANCELLED
        elif self._started is not None:
            now = self.clock()
            if self.max_seconds > 0 and now - self._started >= self.max_seconds:
                self._reason = StopReason.DEADLINE
            elif self.idle_timeout > 0 and now - self._activity >= self.idle_timeout:
                self._reason = StopReason.NO_PROGRESS
        return self._reason

    def reason(self):
        with self._lock:
            return self._read_reason()

    def finish(self):
        with self._lock:
            reason = self._read_reason()
            self._finished = True
            return reason

    def watch(self, done, request_stop, *, on_stop=None):
        while not done.is_set():
            reason = self.reason()
            if reason is not None:
                try:
                    if on_stop is not None:
                        on_stop(reason)
                finally:
                    request_stop()
                return
            done.wait(0.2)

"""Shutdown signalling and delayed callbacks for a game engine session."""

from collections import deque
from heapq import heapify, heappop, heappush
from itertools import count
import logging
from threading import Condition, Event, Lock, Thread, current_thread
from time import monotonic


_log = logging.getLogger(__name__)


class ExitEvent(Event):
    def __init__(self):
        super().__init__()
        self._resources = Lock()
        self.queues = set()
        self.to_stops = set()
        self.conditions = set()

    def _register(self, collection, resource, wake):
        with self._resources:
            if not self.is_set():
                collection.add(resource)
                return
        wake(resource)

    def bind_queue(self, queue):
        self._register(self.queues, queue, lambda item: item.put_nowait(None))

    def bind_stop(self, component):
        self._register(self.to_stops, component, lambda item: item.stop())

    def bind_condition(self, condition):
        self._register(self.conditions, condition, self._notify)

    def unbind_stop(self, component):
        with self._resources:
            self.to_stops.discard(component)

    @staticmethod
    def _notify(condition):
        with condition:
            condition.notify_all()

    def set(self):
        with self._resources:
            if self.is_set():
                return
            super().set()
            groups = (
                (tuple(self.conditions), self._notify),
                (tuple(self.queues), lambda item: item.put_nowait(None)),
                (tuple(self.to_stops), lambda item: item.stop()),
            )
        for resources, wake in groups:
            for resource in resources:
                try:
                    wake(resource)
                except Exception:
                    _log.exception("唤醒已停止的引擎组件失败")


class Handler:
    """One worker serializes refreshes and starts, in submission order when ready."""

    def __init__(self, event, name=None):
        self.name = name
        self.exit_event = event
        self.condition = Condition()
        self._ready = deque()
        self._delayed = []
        self._sequence = count()
        self._closed = False
        self.executing = None
        self.thread = Thread(name=name, target=self._work, daemon=True)
        self.exit_event.bind_stop(self)
        self.thread.start()

    def _take(self):
        with self.condition:
            while not self._closed and not self.exit_event.is_set():
                now = monotonic()
                while self._delayed and self._delayed[0][0] <= now:
                    self._ready.append(heappop(self._delayed)[2])
                if self._ready:
                    self.executing = self._ready.popleft()
                    return self.executing
                until = self._delayed[0][0] - now if self._delayed else None
                self.condition.wait(until)
            return None

    def _work(self):
        while (callback := self._take()) is not None:
            try:
                callback()
            except Exception:
                _log.exception("引擎回调执行失败")
            finally:
                with self.condition:
                    self.executing = None

    def post(self, task, delay=0, remove_existing=False, skip_if_running=False):
        with self.condition:
            if self._closed or self.exit_event.is_set():
                return False
            if remove_existing:
                self._ready = deque(item for item in self._ready if item != task)
                self._delayed = [item for item in self._delayed if item[2] != task]
                heapify(self._delayed)
            if skip_if_running and self.executing == task:
                return False
            if delay > 0:
                heappush(self._delayed, (monotonic() + delay, next(self._sequence), task))
            else:
                self._ready.append(task)
            self.condition.notify()
            return True

    def stop(self):
        with self.condition:
            self._closed = True
            self._ready.clear()
            self._delayed.clear()
            self.condition.notify_all()

    def join(self, timeout=None):
        if self.thread is not current_thread():
            self.thread.join(timeout)

"""单队列与历史并行轨道共用的串行执行状态。时钟、待办查询、运行锁由调用者提供。"""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum, auto
from typing import Callable

from ..plans import runs_last
from ..tasks import get_spec
from .plan import Step


class Phase(Enum):
    CONNECTING = auto()
    READY = auto()
    SWITCHING = auto()
    RUNNING = auto()
    DRAINING = auto()
    FINISHED = auto()


class Advance(Enum):
    WAIT = auto()
    LOG_WAIT = auto()
    TIMEOUT = auto()
    NEXT = auto()
    COMPLETE = auto()


@dataclass
class SerialRun:
    """单次计划的可变进度。每次派发和收尾都作废前一阶段的回调。"""

    keys: tuple[str, ...]
    pending: list[Step]
    started_at: str
    phase: Phase = field(default=Phase.READY, init=False)
    token: object = field(default_factory=object, init=False)
    current: Step | None = field(default=None, init=False)
    attempt: int = field(default=0, init=False)
    _deadline: float | None = field(default=None, init=False)
    _notify_at: float | None = field(default=None, init=False)

    def __post_init__(self):
        self.pending = [(kind, list(keys)) for kind, keys in self.pending]
        self._tail_checked = bool(self.pending and runs_last(self.pending[0][1][0]))

    def _enter(self, phase):
        self.phase = phase
        self.token = object()

    def accepts(self, token):
        return self.phase != Phase.FINISHED and token is self.token

    def begin_connection(self):
        if self.phase != Phase.READY or self.attempt or not self.pending:
            raise RuntimeError("不能在运行步骤中准备子会话")
        self._enter(Phase.CONNECTING)

    def connected(self):
        if self.phase == Phase.CONNECTING:
            self._enter(Phase.READY)

    def take(self) -> Step | None:
        if self.phase != Phase.READY or not self.pending:
            return None
        self.current = self.pending.pop(0)
        self.attempt += 1
        self._enter(Phase.SWITCHING)
        return self.current

    def retry(self):
        if self.phase != Phase.SWITCHING or self.current is None:
            return False
        self.pending.insert(0, self.current)
        self.current = None
        self._enter(Phase.READY)
        return True

    def launch(self):
        if self.phase != Phase.SWITCHING:
            return False
        self._enter(Phase.RUNNING)
        return True

    def drain(self, now: float, *, timeout: float = 120):
        if self.phase in (Phase.CONNECTING, Phase.DRAINING, Phase.FINISHED):
            return False
        self._deadline = now + timeout
        self._notify_at = now + 2
        self._enter(Phase.DRAINING)
        return True

    def advance(self, now: float, *, busy: bool, queued: bool, pending_group: Callable) -> Advance:
        if self.phase == Phase.CONNECTING:
            return Advance.WAIT
        if self.phase == Phase.FINISHED:
            return Advance.COMPLETE
        if busy:
            if self._deadline is None:
                self.drain(now)
            if now >= self._deadline:
                return Advance.TIMEOUT
            if self._notify_at is not None and now >= self._notify_at:
                self._notify_at = None
                return Advance.LOG_WAIT
            return Advance.WAIT
        self._deadline = None
        self.attempt = 0
        self.current = None
        self._enter(Phase.READY)
        if not self._tail_checked and (not self.pending or runs_last(self.pending[0][1][0])):
            self._tail_checked = True
            if not queued:
                self.pending[:0] = pending_group(list(self.keys))
        return Advance.NEXT if self.pending else Advance.COMPLETE

    def finish(self):
        if self.phase == Phase.FINISHED:
            return False
        self._enter(Phase.FINISHED)
        self.pending.clear()
        self.current = None
        return True


def bind_location(keys, current, internal: bool, resolve: Callable):
    """同一游戏的启动、任务与退出共用位置。新游戏开始时才读取运行位置。"""
    games = {get_spec(key).game for key in keys}
    if len(games) != 1:
        raise ValueError("一个执行步骤只能包含一个游戏，请使用计划依次执行。")
    game = next(iter(games))
    if internal and current is not None and current.game_key == game:
        return current
    return resolve(game)


class RunLease:
    """互斥锁只能在持有它的主线程上释放。停止请求后仍等待实际占用者退出。"""

    def __init__(self):
        self.lock = None
        self.releasing = False

    def acquire(self, lock) -> bool:
        if self.lock is not None:
            return False
        try:
            if lock.try_acquire():
                self.lock = lock
                return True
        except Exception:
            lock.release()
            raise
        lock.release()
        return False

    def release(self, *, busy: bool):
        if self.lock is None:
            return
        self.releasing = True
        self.settle(busy=busy)

    def settle(self, *, busy: bool):
        if self.releasing and not busy:
            self.lock.release()
            self.lock = None
            self.releasing = False

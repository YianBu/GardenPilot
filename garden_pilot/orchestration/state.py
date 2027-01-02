"""运行编排 · 宿主资源占用与跨游戏退出确认。"""

from __future__ import annotations

import time
from enum import Enum, auto
from typing import Callable


def execution_busy(host) -> bool:
    """未收到执行器 closed 或仍有异步关闭时，不能推进单队列或交还运行锁。

    执行器可以没有 worker。宿主在 closed 时才清除 _step，业务结果 finished
    和工作线程引用都不能代替这个信号。
    """
    return getattr(host, "_step", None) is not None or bool(getattr(host, "_pending_closes", 0))


def any_run_active(host) -> bool:
    """窗口与后台调度共用的启动检查。计划自身的等待状态也占用入口。"""
    return bool(
        execution_busy(host)
        or getattr(host, "_game_pack_busy", False) is True
        or getattr(host, "_auto_waiting", False)
        or getattr(host, "_auto_release_pending", False)
        or host._auto_sequence_active
        or host._background_run_active
        or getattr(host, "_test_thread", None) is not None
    )


class ReleaseDecision(Enum):
    RELEASED = auto()
    RETRY = auto()
    TIMEOUT = auto()


class GameReleaseWait:
    """同一次切换共用截止时间，每次关闭只接收自己的首次结果。"""

    def __init__(self, game_name: str) -> None:
        self.deadline = time.monotonic() + 120
        self.error = f"等待 2 分钟后仍无法确认{game_name}已退出，已停止后续任务。"
        self._attempt: object | None = None
        self._finished = False

    def begin(self, decide: Callable[[ReleaseDecision], None]) -> Callable[[bool], None] | None:
        """返回本次关闭的回调。重试到期时直接报告超时，不再派发关闭。"""
        if self._finished or self._attempt is not None:
            return None
        if time.monotonic() >= self.deadline:
            self._finished = True
            decide(ReleaseDecision.TIMEOUT)
            return None
        attempt = self._attempt = object()

        def complete(closed: bool) -> None:
            if self._attempt is not attempt:
                return
            self._attempt = None
            if closed:
                decision = ReleaseDecision.RELEASED
            elif time.monotonic() >= self.deadline:
                decision = ReleaseDecision.TIMEOUT
            else:
                decision = ReleaseDecision.RETRY
            self._finished = decision != ReleaseDecision.RETRY
            decide(decision)

        return complete

"""运行编排 · 宿主资源占用、跨游戏退出确认与历史并行计划状态。"""

from __future__ import annotations

import time
from datetime import datetime
from enum import Enum, auto
from typing import Callable

from .serial import Phase, SerialRun


def execution_busy(host) -> bool:
    """未收到执行器 closed 或仍有异步关闭时，不能推进单队列或交还运行锁。

    执行器可以没有 worker。宿主在 closed 时才清除 _step，业务结果 finished
    和工作线程引用都不能代替这个信号。
    """
    return getattr(host, "_step", None) is not None or bool(getattr(host, "_pending_closes", 0))


def any_run_active(host) -> bool:
    """窗口与两种后台入口共用的启动检查。计划自身的等待状态也占用入口。"""
    return bool(
        execution_busy(host)
        or getattr(host, "_auto_waiting", False)
        or getattr(host, "_auto_release_pending", False)
        or host._parallel_run is not None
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
        self.error = f"等待 2 分钟后仍无法确认{game_name}已退出，已停止本行后续任务。"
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


class AutoLaneState:
    """Mutable state for one lane inside a parallel plan run."""

    def __init__(
        self,
        lane_id: str,
        label: str,
        task_keys: list[str],
        groups: list[tuple[str, list[str]]],
    ) -> None:
        self.lane_id = lane_id
        self.label = label
        self.task_keys = list(task_keys)
        self.started_at = time.strftime("%Y-%m-%d %H:%M:%S")
        self.progress = SerialRun(tuple(task_keys), groups, self.started_at)
        self.active_label = ""
        self.active_game = ""
        self.location = None
        self.request = None
        self.release_wait: GameReleaseWait | None = None
        self.active_kind = ""  # starting/worker/engine/launcher
        self.executor = None  # 当前步骤的统一执行器（StepExecutor）
        self.pending_step: tuple[str, list[str], bool] | None = None
        self.thread = None
        self.worker = None
        self.callbacks = None
        self.target = None
        self.recorder = None
        self.run_exit_game = False
        self.summaries: list[dict] = []
        self.error = ""
        self.failed = False
        self.step_failed = False
        self.step_error = ""
        self.last_status = ""
        self.stopping = False

    @property
    def done(self) -> bool:
        return self.progress.phase == Phase.FINISHED

    @property
    def groups(self):
        return self.progress.pending

    @property
    def current_kind(self) -> str:
        step = self.progress.current
        return step[0] if step and self.progress.phase != Phase.DRAINING else ""

    @property
    def current_keys(self) -> list[str]:
        step = self.progress.current
        return list(step[1]) if step and self.progress.phase != Phase.DRAINING else []


class ParallelAutoRun:
    """Coordinator state for one cloud + client parallel plan."""

    def __init__(
        self,
        plan_name: str,
        marker: str,
        auto_keys: list[str],
        lanes: list[AutoLaneState],
    ) -> None:
        self.plan_name = plan_name
        self.marker = marker
        self.auto_keys = list(auto_keys)
        self.lanes = {lane.lane_id: lane for lane in lanes}
        self.started_at = time.strftime("%Y-%m-%d %H:%M:%S")
        self.started_dt = datetime.now()
        self.aborted = False
        self.finished = False
        self.finalized = False

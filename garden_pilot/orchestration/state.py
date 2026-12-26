"""运行编排 · 并行轨道与并行计划的运行状态容器。"""

from __future__ import annotations

import time
from datetime import datetime


class GameReleaseWait:
    """切换游戏时，所有关闭尝试共用同一个截止时间。"""

    def __init__(self, game_name: str) -> None:
        self.deadline = time.monotonic() + 120
        self.error = f"等待 2 分钟后仍无法确认{game_name}已退出，已停止本行后续任务。"

    def expired(self) -> bool:
        return time.monotonic() >= self.deadline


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
        self.groups = list(groups)
        self.current_kind = ""
        self.current_keys: list[str] = []
        self.active_label = ""
        self.active_game = ""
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
        self.tail_checked = False
        self.step_failed = False
        self.step_error = ""
        self.last_status = ""
        self.stopping = False
        self.done = False
        self.started_at = time.strftime("%Y-%m-%d %H:%M:%S")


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

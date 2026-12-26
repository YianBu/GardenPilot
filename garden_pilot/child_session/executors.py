"""Windows 子会话（GardenPilot）· 宿主机侧的远程步骤执行器。

把原本在宿主机执行的 Worker / 启动器步骤替换成转发给子会话运行器的代理，
宿主机的单选、计划、并行轨道与报告流程保持原样使用同一套执行器接口。
"""

from __future__ import annotations

from PySide6.QtCore import QObject, Qt, QThread, Signal, Slot

from ..games import get_game
from ..orchestration.steps import StepExecutor
from ..weekly import week_key
from ..results import resolve_completion


class ChildPilotWorker(QObject):
    """在子会话里执行 ``Worker`` 流程的宿主代理（接口与 ``Worker`` 一致）。"""

    log = Signal(str)
    status = Signal(str)
    preview = Signal(object)
    failed = Signal(str)
    finished = Signal()

    def __init__(self, task_keys, use_ocr: bool, foreground: bool, owner=None) -> None:
        super().__init__()
        self.owner = owner
        self.task_keys = list(task_keys)
        self.use_ocr = bool(use_ocr)
        self.foreground = bool(foreground)
        self.runner = None
        self.current_key = str(self.task_keys[0]) if self.task_keys else ""
        self.stop_requested = False
        self.results: list[dict] = []
        self.failures: list[str] = []
        self.following_client = False
        self.scheduled = False
        self.week = week_key()

    def stop(self) -> None:
        self.stop_requested = True

    @Slot()
    def run(self) -> None:
        from . import get_manager

        manager = get_manager()
        if manager is None:
            self.failed.emit("子会话管理器不可用")
            self.finished.emit()
            return
        failed_messages: list[str] = []
        params = {
            "keys": self.task_keys,
            "use_ocr": self.use_ocr,
            "foreground": self.foreground,
            "scheduled": self.scheduled,
            "following_client": self.following_client,
            "week": self.week,
        }
        payload = manager.run_step(
            "run_worker",
            params,
            on_log=self.log.emit,
            location=getattr(self, "location", None),
            on_status=self.status.emit,
            on_failed=failed_messages.append,
            on_frame=self.preview.emit,
            stop_requested=lambda: self.stop_requested,
        )
        for message in failed_messages:
            self.failed.emit(str(message))
        rows = payload.get("results")
        if isinstance(rows, list):
            self.results.extend(row for row in rows if isinstance(row, dict))
        failures = payload.get("failures")
        if isinstance(failures, list):
            self.failures.extend(str(item) for item in failures)
        final = resolve_completion(
            "stopped" if payload.get("stopped") or self.stop_requested else
            ("success" if payload.get("ok") else "failed"),
            self.results, required=self.task_keys, failures=self.failures,
            error=payload.get("error"),
        )
        if final.outcome == "stopped":
            self.stop_requested = True
        error = final.error or ("子会话未确认任务完成" if final.outcome == "failed" else "")
        if error:
            if not self.stop_requested:
                message = error
                if error not in self.failures:
                    self.failures.append(error)
                if not failed_messages:
                    self.log.emit("错误：" + message)
                    self.failed.emit(message)
            else:
                self.log.emit("子会话：" + error)
        self.finished.emit()


class ChildLaunchWorker(QObject):
    """在子会话里通过官方启动器/游戏启动入口拉起游戏。"""

    log = Signal(str)
    finished = Signal(bool)

    def __init__(self, game_key: str, task_keys=None) -> None:
        super().__init__()
        import threading

        self.game_key = str(game_key)
        self.task_keys = list(task_keys or ())
        self.stop_event = threading.Event()
        self.ok = False
        self.cancelled = False

    def stop(self) -> None:
        self.stop_event.set()

    @Slot()
    def run(self) -> None:
        from . import get_manager

        manager = get_manager()
        if manager is None:
            self.log.emit("子会话：子会话管理器不可用")
            self.finished.emit(False)
            return
        payload = manager.run_step(
            "launch",
            {"game_key": self.game_key},
            on_log=self.log.emit,
            location=getattr(self, "location", None),
            stop_requested=lambda: self.stop_event.is_set(),
        )
        self.cancelled = bool(
            payload.get("cancelled")
            or payload.get("stopped")
            or self.stop_event.is_set()
        )
        self.ok = bool(payload.get("ok")) and not self.cancelled
        error = str(payload.get("error") or "")
        if error and not self.cancelled:
            self.log.emit("子会话：" + error)
        self.finished.emit(self.ok)


class ChildLaunchExecutor(StepExecutor):
    """在子会话中启动游戏的启动器步骤执行器。"""

    kind = "launcher"

    def __init__(self, owner, game_key: str, keys) -> None:
        super().__init__(keys)
        self.owner = owner
        self.game_key = str(game_key)
        try:
            name = get_game(self.game_key).name
        except KeyError:
            name = self.game_key
        self.start_status = f"正在子会话中启动{name}…"
        self.launch_notices = [f"子会话：正在准备在 Windows 子会话中启动{name}…"]
        self.worker: ChildLaunchWorker | None = None
        self.thread: QThread | None = None

    @property
    def stop_requested(self) -> bool:
        if self._stop_requested:
            return True
        worker = self.worker
        return bool(worker is not None and worker.stop_event.is_set())

    def is_chatter(self, message: str) -> bool:
        return str(message or "").startswith("子会话：")

    def start(self) -> None:
        thread = QThread(self.owner)
        worker = ChildLaunchWorker(self.game_key, self.task_keys)
        worker.location = self.location
        self.thread = thread
        self.worker = worker
        worker.moveToThread(thread)
        thread.started.connect(worker.run)
        worker.log.connect(self._on_worker_log, Qt.ConnectionType.QueuedConnection)
        worker.finished.connect(self._on_worker_finished, Qt.ConnectionType.QueuedConnection)
        worker.finished.connect(thread.quit)
        thread.finished.connect(worker.deleteLater)
        thread.finished.connect(self._on_thread_finished)
        thread.finished.connect(thread.deleteLater)
        thread.start()

    @Slot(str)
    def _on_worker_log(self, message: str) -> None:
        self.log.emit(message)

    @Slot(bool)
    def _on_worker_finished(self, ok: bool) -> None:
        self.ok = bool(ok)
        worker = self.worker
        self.cancelled = bool(worker is not None and worker.cancelled)
        self.finished.emit()

    def _on_thread_finished(self) -> None:
        self.thread = None
        self.worker = None
        self.closed.emit(self)

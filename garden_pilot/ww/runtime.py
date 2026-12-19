"""鸣潮（WW）· 引擎后台线程与运行控制。"""

from __future__ import annotations

import threading
from typing import Callable, Iterable

from PySide6.QtCore import QObject, Qt, QThread, Signal, Slot

from .bridge import run_engine


class WwEngineWorker(QObject):
    """鸣潮（WW）· 每日引擎后台线程。"""

    log = Signal(str)
    finished = Signal(bool)

    def __init__(self, mode: str, settings: dict) -> None:
        super().__init__()
        self.mode = mode
        self.settings = dict(settings)
        self.stop_event = threading.Event()

    def stop(self) -> None:
        self.stop_event.set()

    @Slot()
    def run(self) -> None:
        ok = run_engine(self.mode, self.settings, self.log.emit, self.stop_event)
        self.finished.emit(ok)


def launch_ww_engine(
    owner,
    mode: str,
    settings: dict,
    *,
    log_targets: Iterable[Callable[[str], None]] = (),
    finished_targets: Iterable[Callable[[bool], None]] = (),
    thread_finished: Callable[[QThread], None] | None = None,
    bind: Callable[[QThread, WwEngineWorker], None] | None = None,
) -> tuple[QThread, WwEngineWorker]:
    """Create and start one engine thread, preserving the established signal order."""
    thread = QThread(owner)
    worker = WwEngineWorker(mode, settings)
    if bind is not None:
        bind(thread, worker)
    worker.moveToThread(thread)
    thread.started.connect(worker.run)
    for target in log_targets:
        worker.log.connect(target, Qt.QueuedConnection)
    for target in finished_targets:
        worker.finished.connect(target, Qt.QueuedConnection)
    worker.finished.connect(thread.quit)
    thread.finished.connect(worker.deleteLater)
    if thread_finished is not None:
        thread.finished.connect(lambda: thread_finished(thread))
    thread.finished.connect(thread.deleteLater)
    thread.start()
    return thread, worker


class WwEngineController(QObject):
    """Own the QThread/worker pair for the main daily engine run."""

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.thread: QThread | None = None
        self.worker: WwEngineWorker | None = None

    def start(
        self,
        mode: str,
        settings: dict,
        *,
        on_log: Callable[[str], None],
        on_finished: Callable[[bool], None],
    ) -> bool:
        if self.thread is not None and self.thread.isRunning():
            return False
        launch_ww_engine(
            self.parent(),
            mode,
            settings,
            log_targets=(on_log,),
            finished_targets=(on_finished,),
            thread_finished=self._clear,
            bind=self._bind,
        )
        return True

    def _bind(self, thread: QThread, worker: WwEngineWorker) -> None:
        self.thread = thread
        self.worker = worker

    def _clear(self, thread: QThread) -> None:
        if self.thread is thread:
            self.thread = None
            self.worker = None

    def stop(self) -> bool:
        if self.worker is None:
            return False
        self.worker.stop()
        return True

    def shutdown(self, timeout_ms: int = 15000) -> bool:
        self.stop()
        thread = self.thread
        if thread is None:
            return True
        thread.quit()
        return bool(thread.wait(timeout_ms))

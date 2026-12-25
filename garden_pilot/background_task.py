"""后台线程辅助：在守护线程里执行阻塞操作，日志、结果与异常排队回到 GUI 线程再分发。"""

from __future__ import annotations

import threading

from PySide6.QtCore import QObject, Qt, Signal, Slot


class BackgroundTask(QObject):
    """在后台线程执行阻塞操作；日志、结果与异常排队回到 GUI 线程再分发。"""

    log = Signal(str)
    result = Signal(object)
    error = Signal(str)

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self._on_log = None
        self._on_result = None
        self._on_error = None
        self._finished = False
        self.log.connect(self._deliver_log, Qt.QueuedConnection)
        self.result.connect(self._deliver_result, Qt.QueuedConnection)
        self.error.connect(self._deliver_error, Qt.QueuedConnection)

    def start(self, work, on_log=None, on_result=None, on_error=None) -> "BackgroundTask":
        """Run ``work(log_cb)`` in a daemon thread and report back on the GUI thread."""
        self._on_log = on_log
        self._on_result = on_result
        self._on_error = on_error

        def runner() -> None:
            try:
                value = work(self.log.emit)
            except Exception as exc:  # noqa: BLE001 - surfaced on the GUI thread
                self.error.emit(str(exc))
                return
            self.result.emit(value)

        threading.Thread(target=runner, name="garden-background", daemon=True).start()
        return self

    @Slot(str)
    def _deliver_log(self, message: str) -> None:
        if self._on_log is not None:
            self._on_log(message)

    @Slot(object)
    def _deliver_result(self, value) -> None:
        if self._finished:
            return
        self._finished = True
        try:
            if self._on_result is not None:
                self._on_result(value)
        finally:
            self.deleteLater()

    @Slot(str)
    def _deliver_error(self, message: str) -> None:
        if self._finished:
            return
        self._finished = True
        try:
            if self._on_error is not None:
                self._on_error(message)
        finally:
            self.deleteLater()

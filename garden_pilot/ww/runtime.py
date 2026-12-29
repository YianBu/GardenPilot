"""鸣潮（WW）· 引擎后台线程与运行控制。"""

from __future__ import annotations

import threading
from typing import Callable, Iterable

from PySide6.QtCore import QObject, Qt, QThread, Signal, Slot

from ..orchestration.steps import LauncherStepExecutor, StepExecutor
from ..runtime_log import append_runtime_log
from ..ui_common import append_log_line, repolish as _repolish
from .bridge import run_engine


class WwLaunchWorker(QObject):
    log = Signal(str)
    finished = Signal(bool)

    def __init__(self):
        super().__init__()
        self.stop_event = threading.Event()

    def stop(self):
        self.stop_event.set()

    @Slot()
    def run(self):
        from .launcher_start import launch_ww_via_launcher

        try:
            ready = launch_ww_via_launcher(self.log.emit, self.stop_event)
        except Exception as exc:
            self.log.emit(f"鸣潮启动失败：{exc}")
            ready = False
        self.finished.emit(bool(ready))


class WwLaunchExecutor(LauncherStepExecutor):
    worker_type = WwLaunchWorker

    def __init__(self, owner, keys):
        super().__init__(keys)
        self.owner = owner
        self.game_key = "wuthering"
        self.start_status = "正在通过官方启动器启动鸣潮…"


class WwEngineWorker(QObject):
    """鸣潮（WW）· 每日引擎后台线程。"""

    log = Signal(str)
    finished = Signal(bool)

    preview = Signal(object)

    def __init__(self, mode: str, settings: dict) -> None:
        super().__init__()
        self.mode = mode
        self.settings = dict(settings)
        self.stop_event = threading.Event()
        self.results: list[dict] = []
        self.error = ""

    def stop(self) -> None:
        self.stop_event.set()

    @Slot()
    def run(self) -> None:
        from .. import child_session

        try:
            location = getattr(self, "location", None) or child_session.resolve_location("wuthering")
            if location.remote:
                ok = child_session.run_engine_remote(
                    self.mode, self.settings, self.log.emit, self.results, self.stop_event.is_set,
                    location=location, on_frame=self.preview.emit,
                    on_error=self._set_error,
                )
            else:
                with child_session.use_location(location):
                    ok = run_engine(
                        self.mode, self.settings, self.log.emit, self.stop_event, results=self.results
                    )
        except Exception as exc:
            self.error = f"每日任务启动失败：{exc}"
            self.log.emit(self.error)
            ok = False
        self.finished.emit(ok)

    def _set_error(self, message):
        self.error = message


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


def append_ww_engine_log(owner, log_view, message: str) -> None:
    """Write one daily-engine log line to the page log view and central logs."""
    if log_view is not None:
        append_log_line(log_view, message)
    if hasattr(owner, "logs_page") and not message.startswith("每日任务："):
        owner.logs_page.append("鸣潮每日", message)
    owner._write_auto_log(message)
    if message.startswith("每日任务：") and "剩余约" not in message:
        owner._append_schedule_log(message)


def set_ww_daily_ui_running(owner, daily_page, running: bool) -> None:
    """Sync the 鸣潮每日 page controls and board buttons with the engine state."""
    running = bool(running)
    if daily_page is not None:
        run_button = getattr(daily_page, "run_button", None)
        if run_button is not None:
            run_button.setEnabled(not running)
            run_button.setText("运行中…" if running else "运行任务")
            run_button.setProperty("running", running)
            _repolish(run_button)
        stop_button = getattr(daily_page, "stop_button", None)
        if stop_button is not None:
            stop_button.setEnabled(running)
        try:
            daily_page.set_running(running)
        except Exception as exc:  # noqa: BLE001 - the flow view must never stall a run
            append_runtime_log(f"ww daily flow view: {exc}")
    for board in getattr(owner, "boards", {}).values():
        button = getattr(board, "start_button", None)
        if button is None:
            button = getattr(board, "run_button", None)
        if button is not None:
            button.setEnabled(not running)
    try:
        owner._refresh_run_indicators()
    except Exception:
        pass


class WwEngineExecutor(StepExecutor):
    """鸣潮（WW）· 每日引擎 / 角色循环步骤执行器。

    负责读取并保存每日页设置（由 WwModule.engine_executor 在构造前完成）、启动
    WwEngineWorker 线程、把引擎日志写回每日页与中央日志，并同步每日页按钮状态。
    """

    kind = "engine"

    def __init__(
        self,
        owner,
        mode: str,
        settings: dict,
        *,
        daily_page=None,
        launching: bool = False,
        admin: bool = False,
    ) -> None:
        report_label = {"daily": "鸣潮每日", "ww_fusion": "鸣潮-手动标准融合", "character": "角色循环"}[mode]
        report_keys = [mode]
        super().__init__(report_keys)
        self.owner = owner
        self.mode = mode
        self.settings = dict(settings)
        self.report_label = report_label
        self.report_keys = list(report_keys)
        self.game_key = "wuthering"
        self.daily_page = daily_page
        self.log_view = getattr(daily_page, "log_view", None)
        self.status_label = getattr(daily_page, "status_label", None)
        self.launching = bool(launching)
        self.launch_notices: list[str] = []
        if launching:
            self.launch_notices.append("未找到鸣潮窗口，正在启动游戏…")
            if not admin:
                self.launch_notices.append(
                    "提示：自动启动游戏需要管理员权限，请以管理员身份运行 GardenPilot。"
                )
        self.start_status = "正在启动游戏…" if launching else "启动鸣潮每日流程…"
        if mode == "ww_fusion":
            self.launch_notices.clear()
            self.start_status = "正在核对标准融合页面…"
        self.worker: WwEngineWorker | None = None

    @property
    def stop_requested(self) -> bool:
        if self._stop_requested:
            return True
        worker = self.worker
        return bool(worker is not None and worker.stop_event.is_set())

    def log_message(self, message: str) -> None:
        append_ww_engine_log(self.owner, self.log_view, message)

    def write_notice(self, message: str) -> None:
        self.log_message(message)

    def start(self) -> None:
        if self.status_label is not None:
            self.status_label.setText(self.start_status or "启动鸣潮每日流程…")
        thread = QThread(self.owner)
        worker = WwEngineWorker(self.mode, self.settings)
        worker.location = self.location
        worker.preview.connect(self._relay_preview, Qt.QueuedConnection)
        worker.results = self.results
        self.thread = thread
        self.worker = worker
        worker.moveToThread(thread)
        thread.started.connect(worker.run)
        worker.log.connect(self._on_worker_log, Qt.QueuedConnection)
        worker.finished.connect(self._on_worker_finished, Qt.QueuedConnection)
        worker.finished.connect(thread.quit)
        thread.finished.connect(worker.deleteLater)
        thread.finished.connect(self._on_thread_finished)
        thread.start()
        self.set_ui_running(True)

    @Slot(object)
    def _relay_preview(self, frame) -> None:
        # 工作线程正在同步等待子会话，预览必须排到执行器所属的 UI 线程。
        self.preview.emit(frame)

    @Slot(str)
    def _on_worker_log(self, message: str) -> None:
        self.log_message(message)
        self.log.emit(message)

    @Slot(bool)
    def _on_worker_finished(self, ok: bool) -> None:
        if self.ok is not None:
            return
        self.ok = bool(ok)
        self.launch_error = getattr(self.worker, "error", "")
        self.finished.emit()

    def stop(self) -> None:
        self._stop_requested = True
        stop_button = getattr(self.daily_page, "stop_button", None)
        if stop_button is not None:
            stop_button.setEnabled(False)
        worker = self.worker
        if worker is not None:
            worker.stop()

    def mark_stopping(self, target=None) -> None:
        stop_button = getattr(self.daily_page, "stop_button", None)
        if stop_button is not None:
            stop_button.setEnabled(False)
        super().mark_stopping(target)

    def set_ui_running(self, running: bool) -> None:
        if self.daily_page is not None:
            self.daily_page._manual_fusion = self.mode == "ww_fusion"
        set_ww_daily_ui_running(self.owner, self.daily_page, running)
        if not running and self.daily_page is not None:
            self.daily_page._manual_fusion = False

    def set_status_text(self, text: str) -> None:
        if self.status_label is not None:
            self.status_label.setText(text)

"""统一执行器：把任务线程、完整引擎与游戏启动器包装成同一种步骤执行者。

对窗口与编排控制器（单次运行 / 自动序列）而言，一个步骤的执行者只有
一种接口：

- ``start()`` / ``stop()`` 控制后台线程或引擎，``shutdown()`` 在退出时等待线程结束；
- ``log`` / ``status`` / ``preview`` / ``failed`` / ``finished`` / ``closed`` 信号
  （都在 GUI 线程发射；``closed`` 表示后台线程真正退出，可用于清理与串联下一步）；
- ``task_keys`` / ``current_key`` / ``stop_requested`` / ``ok`` / ``cancelled`` 供 HUD、
  停止判断和结果收尾使用；
- 模块自己提供引擎与启动器执行器（``BaseGameModule.engine_executor`` /
  ``launch_executor``），共享层不再按游戏分支。
"""

from __future__ import annotations

from datetime import datetime
from threading import Event

from PySide6.QtCore import QObject, Qt, QThread, QTimer, Signal, Slot

from ..paths import LOG_DIR
from . import plan as orch_plan
from .dispatch import WorkerRequest
from .executor import Worker

LAUNCHER_KIND = "launcher"


def capture_request(target, keys, location, *, scheduled, original, pending):
    """只在首次派发时读取页面。报告入口与实际操作列表分别保存。"""
    exit_check = getattr(target, "exit_after_check", None)
    exit_game = bool(exit_check is not None and exit_check.isChecked())
    entry = getattr(target, "daily_entry_key", None)
    entries = tuple(original) + ((entry,) if entry else ())
    return WorkerRequest(
        keys=tuple(keys), location=location, scheduled=scheduled,
        use_ocr=bool(target.ocr_check.isChecked()) if target is not None else True,
        foreground=bool(target.foreground_check.isChecked()) if target is not None else False,
        exit_game=exit_game and not (scheduled and orch_plan.continues_same_game(keys, pending)),
        following_client=scheduled and orch_plan.has_following_client(keys, pending),
        report_entries=entries,
    )


class StepExecutor(QObject):
    """一次步骤执行的统一基类。"""

    log = Signal(str)
    status = Signal(str)
    preview = Signal(object)
    failed = Signal(str)
    finished = Signal()
    closed = Signal(object)

    kind = "worker"

    def __init__(self, task_keys, parent=None) -> None:
        super().__init__(parent)
        self.task_keys = [str(key) for key in (task_keys or [])]
        self.game_key = ""
        self.report_label = ""
        self.report_keys: list[str] = []
        self.results: list[dict] = []
        self.following_client = False
        self.scheduled = False
        self.launch_notices: list[str] = []
        self.start_status = ""
        self.thread: QThread | None = None
        self.worker = None
        self.location = None
        self.request = None
        self.timing = None
        self.ok: bool | None = None
        self.result_handled = False
        self.cancelled = False
        self._stop_requested = False

    # ------------------------------------------------------------- state
    @property
    def current_key(self) -> str:
        return str(getattr(self.worker, "current_key", "") or "")

    @property
    def stop_requested(self) -> bool:
        return bool(self._stop_requested)

    @property
    def stop_event(self):
        """底层 worker 的停止事件（如有），供外部判断是否已请求停止。"""
        return getattr(self.worker, "stop_event", None)

    def show_results(self, target):
        page = getattr(self, "daily_page", None) or target
        apply = getattr(page, "apply_results", None)
        if apply:
            apply(self.results)

    def is_chatter(self, message: str) -> bool:
        """只写入页面日志、不进入计划进度日志的刷屏行。"""
        return False

    # ----------------------------------------------------------- control
    def start(self) -> None:
        raise NotImplementedError

    def _start_worker(self, worker, on_finished, *, on_log=None):
        """Every Qt execution path owns and releases its worker the same way."""
        thread = QThread(self.owner)
        worker.moveToThread(thread)
        thread.started.connect(worker.run)
        worker.log.connect(on_log or self._relay_log, Qt.QueuedConnection)
        for name, relay in (("status", self._relay_status), ("preview", self._relay_preview),
                            ("failed", self._relay_failed)):
            signal = getattr(worker, name, None)
            if signal is not None:
                signal.connect(relay, Qt.QueuedConnection)
        worker.finished.connect(on_finished, Qt.QueuedConnection)
        worker.finished.connect(thread.quit)
        thread.finished.connect(worker.deleteLater)
        thread.finished.connect(self._on_thread_finished)
        self.thread = thread
        self.worker = worker
        thread.start()

    @Slot(str)
    def _relay_log(self, message: str) -> None:
        self.log.emit(message)

    @Slot(str)
    def _relay_status(self, message: str) -> None:
        self.status.emit(message)

    @Slot(object)
    def _relay_preview(self, frame) -> None:
        self.preview.emit(frame)

    @Slot(str)
    def _relay_failed(self, message: str) -> None:
        self.failed.emit(message)

    def stop(self) -> None:
        self._stop_requested = True
        worker = self.worker
        if worker is not None:
            try:
                worker.stop()
            except Exception:
                pass

    def mark_stopping(self, target=None) -> None:
        """GUI 线程：进入「正在停止中」状态（禁用停止按钮并更新状态文案）。"""
        if target is None:
            return
        stop_button = getattr(target, "stop_button", None)
        if stop_button is not None:
            stop_button.setEnabled(False)
        try:
            target.set_status("正在停止…")
        except Exception:
            pass

    def write_notice(self, message: str) -> None:
        """GUI 线程：写一条启动前/即时提示（不进入运行报告）。"""
        self.log.emit(message)

    def set_ui_running(self, running: bool) -> None:
        """GUI 线程：同步执行器自己的运行按钮/状态（默认无 UI）。"""
        return None

    def set_status_text(self, text: str) -> None:
        return None

    @Slot()
    def _on_thread_finished(self) -> None:
        # QThread.finished 发出时，线程仍可能在处理 worker.deleteLater。
        # 等线程真正退出后再释放 Python 引用，避免与 Qt 同时析构工作对象。
        thread = self.thread
        if thread is None:
            return
        if not thread.wait(0):
            QTimer.singleShot(10, self._on_thread_finished)
            return
        # 异常退出且没有业务结果时，不能让计划一直等 finished 或误报成功。
        if self.ok is None:
            self.ok = False
            self.launch_error = "工作线程已退出，未收到执行结果"
            self.finished.emit()
        thread.deleteLater()
        self.thread = None
        self.worker = None
        self.closed.emit(self)

    def shutdown(self, timeout_ms: int = 15000) -> bool:
        self.stop()
        thread = self.thread
        if thread is None:
            return True
        try:
            thread.quit()
        except Exception:
            pass
        try:
            return bool(thread.wait(timeout_ms))
        except Exception:
            return True


class WorkerStepExecutor(StepExecutor):
    """通用任务线程执行器：一个 QThread + ``Worker``。"""

    kind = "worker"

    def __init__(self, owner, task_keys, use_ocr: bool, foreground: bool) -> None:
        super().__init__(task_keys)
        self.owner = owner
        self.use_ocr = bool(use_ocr)
        self.foreground = bool(foreground)

    @property
    def stop_requested(self) -> bool:
        if self._stop_requested:
            return True
        worker = self.worker
        return bool(worker is not None and getattr(worker, "stop_requested", False))

    def start(self) -> None:
        from .. import child_session

        remote = self.location.remote if self.location else child_session.enabled_for_keys(self.task_keys)
        if remote:
            from ..child_session.executors import ChildPilotWorker

            worker = ChildPilotWorker(
                self.task_keys, self.use_ocr, self.foreground, owner=self.owner
            )
        else:
            worker = Worker(self.task_keys, self.use_ocr, self.foreground)
        worker.location = self.location
        worker.results = self.results
        worker.following_client = self.following_client
        worker.scheduled = self.scheduled
        started_at = getattr(self.owner, "_auto_started_at", "")
        if self.scheduled and started_at:
            from datetime import datetime
            from ..weekly import week_key

            worker.week = week_key(datetime.fromisoformat(started_at))
        self._start_worker(worker, self._relay_finished)

    @Slot()
    def _relay_finished(self) -> None:
        from ..results import resolve_completion

        if self.ok is not None:
            return
        final = resolve_completion(
            "stopped" if self.stop_requested else "success", self.results,
            required=self.task_keys, failures=getattr(self.worker, "failures", ()),
        )
        self.ok = final.outcome == "success"
        self.completion = final
        self._stop_requested = final.outcome == "stopped"
        self.finished.emit()

class LaunchWorker(QObject):
    """Run a module's launcher and report success only after its readiness check."""

    log = Signal(str)
    finished = Signal(bool)
    game_name = ""
    log_filename = ""

    def __init__(self):
        super().__init__()
        self.stop_event = Event()
        self.error = ""

    def stop(self):
        self.stop_event.set()

    def _emit(self, message):
        self.log.emit(message)
        if self.log_filename:
            try:
                LOG_DIR.mkdir(parents=True, exist_ok=True)
                with (LOG_DIR / self.log_filename).open("a", encoding="utf-8") as handle:
                    handle.write(f"{datetime.now():%Y-%m-%d %H:%M:%S} {message}\n")
            except OSError:
                pass

    def launch(self):
        raise NotImplementedError

    @Slot()
    def run(self):
        ready = False
        try:
            if not self.stop_event.is_set():
                ready = bool(self.launch())
        except Exception as exc:
            self.error = f"{self.game_name}启动失败：{exc}"
            self._emit(self.error)
        self.finished.emit(ready and not self.stop_event.is_set())


class LauncherStepExecutor(StepExecutor):
    """统一启动线程的停止、退出和信号转发。模块提供窗口就绪判断。"""

    kind = LAUNCHER_KIND

    @property
    def stop_requested(self) -> bool:
        if self._stop_requested:
            return True
        worker = self.worker
        return bool(worker is not None and worker.stop_event.is_set())

    def _create_worker(self):
        return self.worker_type()

    def start(self) -> None:
        self._start_worker(self._create_worker(), self._on_worker_finished)

    @Slot(bool)
    def _on_worker_finished(self, ok: bool) -> None:
        if self.ok is not None:
            return
        self.ok = bool(ok)
        self.launch_error = getattr(self.worker, "error", "")
        self.cancelled = self.stop_requested or bool(getattr(self.worker, "cancelled", False))
        self.finished.emit()

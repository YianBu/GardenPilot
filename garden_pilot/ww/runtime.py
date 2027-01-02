"""鸣潮（WW）· 引擎后台线程与运行控制。"""

from __future__ import annotations

import threading

from PySide6.QtCore import QObject, Signal, Slot

from ..orchestration.steps import LaunchWorker, LauncherStepExecutor, StepExecutor
from ..runtime_log import append_runtime_log
from ..ui_common import append_log_line, repolish as _repolish
from .bridge import run_engine


class WwLaunchWorker(LaunchWorker):
    game_name = "鸣潮"

    def launch(self):
        from .launcher_start import launch_ww_via_launcher

        return launch_ww_via_launcher(self._emit, self.stop_event)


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


def append_ww_engine_log(owner, log_view, message: str) -> None:
    """Write one daily-engine log line to the page log view and central logs."""
    if log_view is not None:
        append_log_line(log_view, message)
    if hasattr(owner, "logs_page") and not message.startswith("每日任务："):
        owner.logs_page.append("鸣潮每日", message)
    owner._write_auto_log(message)
    if message.startswith("每日任务：") and "剩余约" not in message:
        owner._append_schedule_log(message)


def _set_ww_entry_enabled(page, enabled: bool) -> None:
    """给未被当前引擎绑定的鸣潮页面同步入口可用状态，不改写其运行中文案。"""
    run_button = getattr(page, "run_button", None)
    if run_button is not None:
        run_button.setEnabled(enabled)
    for row in getattr(page, "rows", {}).values():
        play = getattr(row, "play", None)
        if play is not None:
            play.setEnabled(enabled)


def set_ww_daily_ui_running(owner, page, running: bool) -> None:
    """Sync the 鸣潮引擎页面（每日 / 杂项）控件与各任务板按钮的状态。"""
    running = bool(running)
    ww_page = getattr(owner, "ww_page", None)
    for other in (getattr(ww_page, "daily", None), getattr(ww_page, "misc", None)):
        if other is not None and other is not page:
            _set_ww_entry_enabled(other, not running)
    if page is not None:
        if not getattr(page, "handles_engine_running_controls", False):
            # 每日页只在运行状态里驱动流程，运行 / 停止按钮由这里同步。
            run_button = getattr(page, "run_button", None)
            if run_button is not None:
                run_button.setEnabled(not running)
                run_button.setText("运行中…" if running else "运行任务")
                run_button.setProperty("running", running)
                _repolish(run_button)
            stop_button = getattr(page, "stop_button", None)
            if stop_button is not None:
                stop_button.setEnabled(running)
        try:
            page.set_running(running)
        except Exception as exc:  # noqa: BLE001 - the flow view must never stall a run
            append_runtime_log(f"ww engine page view: {exc}")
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
    """鸣潮（WW）· 每日引擎 / 角色循环 / 手动标准融合步骤执行器。

    负责读取并保存每日页设置（由 WwModule.engine_executor 在构造前完成）、启动
    WwEngineWorker 线程、把引擎日志写回绑定页面（每日流程为每日页，手动标准融合为
    杂项页）与中央日志，并同步页面按钮状态。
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
        report_label = {"ww_daily": "鸣潮每日", "ww_fusion": "鸣潮-手动标准融合", "character": "角色循环"}[mode]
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

    def _set_page_status(self, text: str) -> None:
        """页面自带状态样式（如周常式任务面板）时交给它，否则只更新状态文字。"""
        setter = getattr(self.daily_page, "set_status", None)
        if callable(setter):
            setter(text)
        elif self.status_label is not None:
            self.status_label.setText(text)

    def start(self) -> None:
        self._set_page_status(self.start_status or "启动鸣潮每日流程…")
        worker = WwEngineWorker(self.mode, self.settings)
        worker.location = self.location
        worker.results = self.results
        self._start_worker(worker, self._on_worker_finished, on_log=self._on_worker_log)
        self.set_ui_running(True)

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
        stop_button = getattr(self.daily_page, "stop_button", None)
        if stop_button is not None:
            stop_button.setEnabled(False)
        super().stop()

    def mark_stopping(self, target=None) -> None:
        stop_button = getattr(self.daily_page, "stop_button", None)
        if stop_button is not None:
            stop_button.setEnabled(False)
        super().mark_stopping(target)

    def set_ui_running(self, running: bool) -> None:
        set_ww_daily_ui_running(self.owner, self.daily_page, running)

    def set_status_text(self, text: str) -> None:
        self._set_page_status(text)

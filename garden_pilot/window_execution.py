"""执行步骤的窗口适配。主窗口负责接收 Qt 信号，这里处理界面、关闭与报告交接。"""

from __future__ import annotations

from functools import cached_property

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QMessageBox

from .modules import REGISTRY
from .orchestration.runtime import PlanRuntime
from .results import resolve_completion
from .runtime_log import append_runtime_log as _append_runtime_log
from .ui_common import TaskBoard


def _runtime_field(name):
    """兼容旧页面与模块使用的窗口属性。所有读写均指向同一份状态。"""
    return property(lambda self: getattr(self.runtime, name),
                    lambda self, value: setattr(self.runtime, name, value))


class ExecutionWindowMixin:
    @cached_property
    def runtime(self):
        return PlanRuntime()

    auto_mode = _runtime_field("auto_mode")
    auto_exit = _runtime_field("auto_exit")
    auto_keys = _runtime_field("auto_keys")
    auto_wait_previous = _runtime_field("auto_wait_previous")
    _auto_started = _runtime_field("_auto_started")
    _auto_waiting = _runtime_field("_auto_waiting")
    _auto_wait_logged = _runtime_field("_auto_wait_logged")
    _auto_sequence_active = _runtime_field("_auto_sequence_active")
    _auto_plans = _runtime_field("_auto_plans")
    _active_auto_step = _runtime_field("_active_auto_step")
    _active_auto_label = _runtime_field("_active_auto_label")
    _active_auto_game = _runtime_field("_active_auto_game")
    _auto_release_pending = _runtime_field("_auto_release_pending")
    _background_run_active = _runtime_field("_background_run_active")
    _background_plan_name = _runtime_field("_background_plan_name")
    _background_marker = _runtime_field("_background_marker")
    _auto_summaries = _runtime_field("_auto_summaries")
    _auto_started_at = _runtime_field("_auto_started_at")
    _auto_error = _runtime_field("_auto_error")
    _auto_run_failed = _runtime_field("_auto_run_failed")
    _child_session_logoff_pending = _runtime_field("_child_session_logoff_pending")
    _run_location = _runtime_field("_run_location")
    _step = _runtime_field("_step")
    _pending_closes = _runtime_field("_pending_closes")
    _after_close_callbacks = _runtime_field("_after_close_callbacks")
    _run_exit_game = _runtime_field("_run_exit_game")
    _run_failed = _runtime_field("_run_failed")
    _last_run_error = _runtime_field("_last_run_error")
    _plan_limits = _runtime_field("_plan_limits")

    def _finish_engine_step(self, executor) -> None:
        final = resolve_completion(
            "stopped" if executor.stop_requested else ("success" if executor.ok else "failed"),
            executor.results, error=getattr(executor, "launch_error", ""),
        )
        outcome = final.outcome
        stopped, ok = outcome == "stopped", outcome == "success"
        error = final.error or ("" if ok or stopped else "每日任务引擎返回失败")
        for row in executor.results:
            if isinstance(row, dict) and row.get("cleanup_error") and self.report_recorder is not None:
                self.report_recorder.note_cleanup_error(row["cleanup_error"])
        label = executor.report_label or "每日任务"
        board = self.boards.get(executor.game_key)
        _append_runtime_log(
            f"engine step finished label={label} ok={ok} stopped={stopped}"
        )
        if not ok and not stopped:
            self._auto_run_failed = True
        state_text = "已停止" if stopped else ("已完成" if ok else "运行失败")
        try:
            executor.set_ui_running(False)
            executor.set_status_text(state_text)
            self.set_status(state_text, board)
            executor.show_results(board)
            self._append_schedule_log(f"{label}：" + state_text)
        except Exception as exc:  # noqa: BLE001 - UI refresh must not block the next plan
            self.append_log(f"刷新每日任务状态失败：{exc}")
        finally:
            self.active_ww_engine_status_label = None

        self._finish_step_report(outcome, error)

    def _finish_step_report(self, outcome, error):
        """同一执行步骤只在报告与关闭都已结束后推进一次。"""
        def resume():
            self.sequence.continue_after_worker(outcome == "stopped", outcome)

        if self._auto_sequence_active:
            resume = self.sequence.guarded(resume)
        submitted = False

        def after_report():
            nonlocal submitted
            if not submitted:
                submitted = True
                self._when_closes_done(resume)

        try:
            self._finish_report(outcome, error, on_done=after_report)
        except Exception as exc:
            self.append_log(f"保存运行报告失败：{exc}")
            after_report()

    def on_failed(self, message: str, board: TaskBoard | None = None) -> None:
        if self.auto_mode and self._auto_sequence_active:
            self._auto_error = str(message)
            self._auto_run_failed = True
        self.set_status("运行失败", board)
        self.append_log("失败：" + str(message), board)
        self._append_schedule_log("失败：" + str(message), central=False)
        if not self.auto_mode:
            box = QMessageBox(
                QMessageBox.Critical,
                "GardenPilot",
                "运行失败：" + message,
                QMessageBox.Ok,
                self,
            )
            box.setWindowFlag(Qt.WindowStaysOnTopHint, True)
            box.setWindowModality(Qt.NonModal)
            box.setAttribute(Qt.WA_DeleteOnClose)
            box.show()
            box.raise_()
            box.activateWindow()

    def on_finished(self, board: TaskBoard | None = None, stopped: bool = False) -> None:
        target = board or self.run_board
        final = getattr(self._step, "completion", None)
        error = (self._last_run_error or getattr(final, "error", "")
                 or getattr(self._step, "launch_error", ""))
        failed = self._run_failed or getattr(final, "outcome", "") == "failed"
        final = resolve_completion(
            "stopped" if stopped else ("failed" if failed else "success"),
            getattr(self._step, "results", ()), error=error,
        )
        outcome, error = final.outcome, final.error
        stopped = outcome == "stopped"
        if outcome == "failed" and self._auto_sequence_active:
            self._auto_run_failed = True
            self._auto_error = error
        label = getattr(self, "_active_run_label", "任务")
        self._last_run_error = ""
        _append_runtime_log(
            f"worker finished target={type(target).__name__ if target else '?'} stopped={stopped}"
        )
        try:
            if target is not None:
                target.set_running(False)
            self.set_status(
                "已停止" if stopped else ("运行失败" if outcome == "failed" else "已完成"),
                target,
            )
            if self._step is not None:
                self._step.show_results(target)
            self._append_schedule_log(
                f"运行结束：{label}" + ("（有失败项）" if outcome == "failed" else "")
            )
        except Exception as exc:  # noqa: BLE001 - UI refresh must not block the queue
            self.append_log(f"刷新任务状态失败：{exc}")
        finally:
            self.run_board = None
            self._active_run_label = None
            exit_game = self._run_exit_game
            self._run_exit_game = False

        location = self._run_location
        recorder = self.report_recorder

        if not exit_game or outcome != "success":
            self._finish_step_report(outcome, error)
            return
        game_key = location.game_key if location else getattr(target, "game_key", "")
        module = REGISTRY.get(game_key)
        game_name = module.profile.name
        self.append_log(f"任务结束，正在关闭{game_name}游戏{module.close_note()}…", target)

        def log_close(message):
            self.append_log(message, target)
            self._append_schedule_log(message)

        def done(close_ok):
            if self.report_recorder is not recorder:
                return  # 退出窗口时可能已经同步收尾
            if recorder is not None:
                recorder.timing.enter()
            if close_ok and self._active_auto_game == game_key:
                self._active_auto_game = ""
            elif not close_ok:
                warning = f"{game_name}任务已完成，未确认游戏和启动器退出"
                log_close(warning)
                if recorder is not None:
                    recorder.note_cleanup_error(warning)
            self._finish_step_report(outcome, error)

        def closer(emit):
            from garden_pilot.child_session import use_location

            with use_location(location):
                if recorder is not None:
                    recorder.capture_before_close()
                return bool(module.close_after_run(emit))

        if recorder is not None:
            recorder.timing.enter("close")
        self._close_session_async(closer, log_close, done, on_error=log_close)

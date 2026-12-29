"""手动与自动运行共用的启动适配。Qt 信号入口保留在主窗口。"""

from __future__ import annotations

from PySide6.QtCore import QTimer
from PySide6.QtWidgets import QMessageBox

from .games import get_game
from .modules import REGISTRY
from .orchestration import plan as orch_plan
from .orchestration.dispatch import Route, WorkerRequest, make_engine, make_launcher, worker_route
from .orchestration.serial import bind_location
from .orchestration.steps import WorkerStepExecutor, capture_request
from .runtime_log import append_runtime_log as _append_runtime_log
from .run_timing import StepTiming
from .tasks import get_spec, report_task_label, task_names
from .ui_common import TaskBoard
from .window import ensure_game_window_size, find_game_window


class StartWindowMixin:
    def _uses_child_desktop(self, game_key):
        from garden_pilot import child_session

        location = self._run_location
        if location and location.game_key == game_key and self._any_run_active():
            return location.remote
        return child_session.enabled_for(game_key)

    def _pin_location(self, keys, internal):
        from garden_pilot import child_session

        timing = getattr(getattr(self, "sequence", None), "timing", None) if internal else None
        self._step_timing = timing if isinstance(timing, StepTiming) else StepTiming()
        self._step_timing.enter()
        try:
            self._run_location = bind_location(keys, self._run_location, internal, child_session.resolve_location)
            REGISTRY.get(self._run_location.game_key).validate_run_settings()
            return True
        except ValueError as exc:
            self._run_location = None
            self._active_auto_game = ""
            self._auto_run_failed = True
            self._auto_error = str(exc)
            self.append_log(str(exc))
            self._report_start_failure(keys, str(exc))
            if self._auto_sequence_active:
                self._auto_plan_step_finished()
            return False

    def _start_executor(self, executor):
        executor.location = self._run_location
        timing = getattr(self, "_step_timing", None)
        if isinstance(timing, StepTiming):
            executor.timing = timing
            timing.enter("launch" if executor.kind == "launcher" else "execution")
        try:
            executor.start()
        except Exception as exc:
            thread = getattr(executor, "thread", None)
            if thread is not None and thread.isRunning() is True:
                self.append_log(f"执行器启动异常，正在停止：{exc}")
                self._run_failed = True
                self._last_run_error = str(exc)
                if self._auto_sequence_active:
                    self._auto_error = str(exc)
                    self._auto_run_failed = True
                executor.stop()
                return False
            self._step = None
            self._active_engine_keys = []
            self._nte_launch_keys = []
            target, self._active_step_target = self._active_step_target, None
            self.run_board = None
            if target is not None:
                target.set_running(False)
            message = f"执行器启动失败：{exc}"
            try:
                if self.report_recorder is not None:
                    self._finish_report("failed", message, blocking=True)
                else:
                    self._report_start_failure(
                        getattr(executor, "report_keys", None) or executor.task_keys, message,
                    )
            except Exception as report_error:
                self.append_log(f"启动失败报告写入失败：{report_error}")
            if self._auto_sequence_active:
                self.sequence.startup_failed(exc)
            else:
                self.append_log(message)
                self._refresh_run_indicators()
            return False
        return True

    def start(
        self,
        board: TaskBoard | None = None,
        keys=None,
        allow_launch: bool = True,
        internal: bool = False,
        request: WorkerRequest | None = None,
    ) -> None:
        target = board or self._current_board()
        if self._parallel_run is not None:
            self.append_log("当前有并行计划正在运行，请等待结束或先停止并行计划。", target)
            return
        if self._step is not None or (not internal and self._any_run_active()):
            message = "当前已有任务或计划正在运行，请等待结束或先停止。"
            if self.auto_mode:
                self.append_log("自动模式：" + message, target)
            else:
                self.append_log(message, target)
                if target is not None:
                    target.set_status("已有任务在运行")
            return
        self._run_exit_game = False
        if keys is None:
            keys = target.selected_keys() if target is not None else []
        manual = (
            not internal
            and not self._auto_sequence_active
            and not getattr(self, "_background_run_active", False)
        )
        if manual and keys:
            remaining = getattr(target, "remaining_daily_keys", None)
            if callable(remaining):
                try:
                    pending = list(remaining(keys))
                except Exception:  # noqa: BLE001 - fall back to the configured keys
                    pending = list(keys)
                if not pending:
                    message = "今日执行流程已全部完成，无需重跑；明日刷新后可再次运行。"
                    self.append_log(message, target)
                    try:
                        target.set_status("已完成")
                    except Exception:  # noqa: BLE001 - status refresh is optional
                        pass
                    QMessageBox.information(self, "GardenPilot", message)
                    return
                keys = pending
        if not keys:
            message = "请先勾选至少一个任务。"
            if self.auto_mode:
                self.append_log("自动模式：" + message, target)
                if self._auto_sequence_active:
                    self._auto_error = message
                    self._auto_run_failed = True
                    self._auto_plan_step_finished()
                else:
                    self._release_auto_lock()
                    if self.auto_exit:
                        QTimer.singleShot(600, self._request_quit)
            else:
                QMessageBox.information(self, "GardenPilot", message)
            return
        if target is None:
            target = self.boards.get(get_spec(keys[0]).game)
        auto_run = bool(self._auto_sequence_active or self._background_run_active)
        if request is None:
            if not self._pin_location(keys, internal):
                return
            request = capture_request(
                target, keys, self._run_location, scheduled=auto_run,
                original=self.auto_keys if auto_run else (), pending=self._auto_plans,
            )
        request.validate(keys, self._run_location)
        game_key = request.location.game_key
        module = REGISTRY.get(game_key)
        route = worker_route(
            module, request.location, allow_launch, find_window=find_game_window,
            ensure_size=ensure_game_window_size, log=lambda message: self.append_log(message, target),
        )
        if route == Route.LAUNCH:
            self._start_launch_step(target, keys, game_key, request=request)
            return
        if route == Route.MISSING:
            message = f"没有找到{module.profile.name}窗口，请先启动游戏并进入大世界"
            self._report_start_failure(request.recorded_keys(keys), message)
            if self._auto_sequence_active:
                self._auto_error = message
                self._auto_run_failed = True
                self.append_log("自动模式：" + message, target)
                self._auto_plan_step_finished()
            elif self.auto_mode:
                self._release_auto_lock()
                if self.auto_exit:
                    QTimer.singleShot(600, self._request_quit)
            else:
                QMessageBox.warning(self, "GardenPilot", message)
            return
        module.prepare_run(keys, auto=request.scheduled)
        self._run_exit_game = request.exit_game
        self._last_schedule_status = ""
        self.run_board = target
        recorded_keys = request.recorded_keys(keys)
        run_label = report_task_label(recorded_keys) or task_names(keys)
        self._begin_report(run_label, recorded_keys, [game_key])
        executor = WorkerStepExecutor(self, keys, request.use_ocr, request.foreground)
        executor.report_keys = list(recorded_keys)
        executor.scheduled = request.scheduled
        executor.following_client = request.following_client
        self.report_recorder.results = getattr(executor, "results", [])
        self._step = executor
        self._active_step_target = target
        executor.log.connect(self._on_worker_log)
        executor.status.connect(self._on_worker_status)
        executor.preview.connect(self._on_worker_preview)
        executor.failed.connect(self._on_worker_failed)
        executor.finished.connect(self._on_worker_finished)
        executor.closed.connect(self._on_step_closed)
        if not self._start_executor(executor):
            return
        if target is not None:
            target.set_running(True)
            self.set_status("运行中", target)
        self.append_log("开始运行：" + run_label, target)
        self._active_run_label = run_label
        self._append_schedule_log("开始运行：" + self._active_run_label)
        self._refresh_run_indicators()
        _append_runtime_log(f"worker start keys={keys} game={getattr(target, 'game_key', '?')}")

    # --------------------------------------------------- unified step runners
    def _start_launch_step(self, target, keys, game_key: str, *, request=None) -> bool:
        """Ask the game module for its launcher executor and start the pre-step."""
        if self._step is not None:
            return False
        try:
            executor = make_launcher(self, REGISTRY.get(game_key), keys, self._run_location)
        except Exception as exc:
            prefix = "子会话启动失败" if self._run_location.remote else "启动器创建失败"
            message = f"{prefix}：{exc}"
            if self._run_location.remote and isinstance(exc, ImportError):
                message += "。请重启 GardenPilot 和子会话运行器以加载同一版本。"
            self.append_log(message, target)
            recorded_keys = request.recorded_keys(keys) if request is not None else keys
            self._report_start_failure(recorded_keys, message)
            if self._auto_sequence_active:
                self._auto_error = message
                self._auto_run_failed = True
                self._active_auto_game = ""
                self._run_location = None
                self._append_schedule_log(message)
                self._auto_plan_step_finished()
            return True
        executor.request = request
        if request is not None:
            executor.report_keys = request.recorded_keys(keys)
        self._step = executor
        self._active_step_target = target
        self._nte_launch_keys = list(keys)
        executor.scheduled = self._auto_sequence_active
        for notice in executor.launch_notices:
            self.append_log(notice, target)
        if target is not None:
            target.set_running(True)
            target.set_status(executor.start_status or "正在启动…")
        executor.log.connect(self._on_launch_step_log)
        executor.finished.connect(self._on_launch_step_finished)
        executor.closed.connect(self._on_launcher_closed)
        if self._start_executor(executor):
            self._refresh_run_indicators()
        return True

    def _finish_launcher(self, executor) -> None:
        if self._step is not executor:
            return
        if executor.timing is not None:
            executor.timing.enter()
        target = self._active_step_target
        cancelled = bool(executor.cancelled or executor.stop_requested
                         or (executor.scheduled and not self._auto_sequence_active))
        ok = bool(executor.ok) and not cancelled
        self._on_step_closed(executor)
        keys = list(executor.task_keys)
        game_key = executor.game_key
        try:
            game_name = get_game(game_key).name
        except KeyError:
            game_name = game_key
        if not ok and not cancelled:
            reason = getattr(executor, "launch_error", "")
            self._auto_error = f"{game_name}启动失败：" + reason if reason else f"{game_name}启动失败。"
            self._auto_run_failed = True
            self._report_start_failure(getattr(executor, "report_keys", None) or keys,
                                       self._auto_error, launcher=executor)
        _append_runtime_log(
            f"launch finished game={game_key} ok={ok} cancelled={cancelled} keys={keys}"
        )
        self._append_schedule_log(
            f"{game_name}启动完成，开始执行任务。" if ok else
            (f"{game_name}启动已停止。" if cancelled else self._auto_error)
        )
        if target is not None:
            target.set_running(False)
        if ok:
            if target is not None:
                target.set_status("启动完成")
            try:
                if self._auto_sequence_active:
                    keys = orch_plan.current_actions(keys, self._auto_started_at)
                    if not keys:
                        self._append_schedule_log("启动期间任务过期或关闭，跳过执行。")
                        self._auto_plan_step_finished()
                        return
                options = {"request": executor.request} if executor.request is not None else {}
                self.start(target, keys=keys, allow_launch=False, internal=True, **options)
            except Exception as exc:
                if self._auto_sequence_active:
                    self.sequence.startup_failed(exc)
                else:
                    self.append_log(f"启动后执行任务失败：{exc}", target)
        elif cancelled:
            if target is not None:
                target.set_status("已停止")
            if hasattr(self, "schedule_status"):
                self.schedule_status.setText("当前步骤：已停止")
            if self.auto_mode and self._auto_sequence_active:
                self._abort_auto_sequence()
            elif self.auto_mode:
                self._release_auto_lock()
        else:
            if target is not None:
                target.set_status("启动失败")
            if self.auto_mode and self._auto_sequence_active:
                self.append_log(f"自动模式：未能启动{game_name}，跳过本项。", target)
                self._auto_plan_step_finished()
                return
            if self.auto_mode:
                self._release_auto_lock()
                self.append_log(f"自动模式：未能启动{game_name}", target)
                if self.auto_exit:
                    QTimer.singleShot(600, self._request_quit)
            else:
                QMessageBox.warning(
                    self,
                    "GardenPilot",
                    f"未能自动启动{game_name}，请手动打开游戏后重试。",
                )

    def start_engine(self, keys: list[str], *, internal: bool = False) -> None:
        """用模块声明的引擎执行器运行一个 engine 步骤（每日 / 角色循环共用）。"""
        if self._step is not None or self._parallel_run is not None:
            return
        if not internal and self._any_run_active():
            return
        game_key = orch_plan.plan_target_game(orch_plan.ENGINE_STEP, keys)
        try:
            module = REGISTRY.get(game_key)
        except KeyError:
            return
        manual = (
            not internal
            and not self._auto_sequence_active
            and not getattr(self, "_background_run_active", False)
        )
        if manual:
            complete_fn = getattr(module, "daily_complete", None)
            done = None
            if callable(complete_fn):
                try:
                    done = complete_fn(self, keys)
                except Exception:  # noqa: BLE001 - only gate the manual run
                    done = None
            if done:
                note, target = done
                self.append_log(note, target)
                QMessageBox.information(self, "GardenPilot", note)
                return
        if not self._pin_location(keys, internal):
            return
        try:
            executor = make_engine(self, module, keys, self._run_location)
        except Exception as exc:
            if internal:
                raise
            self.append_log(f"引擎准备失败：{exc}")
            self._report_start_failure(keys, str(exc))
            return
        for notice in executor.launch_notices:
            executor.write_notice(notice)
        self._active_engine_keys = list(executor.task_keys or keys)
        self._last_schedule_status = ""
        self._active_ww_engine_label = executor.report_label
        self.active_ww_engine_status_label = executor.status_label
        self._begin_report(
            executor.report_label, executor.report_keys or keys, [executor.game_key]
        )
        self.report_recorder.results = getattr(executor, "results", [])
        executor.preview.connect(self._on_worker_preview)
        executor.log.connect(self._on_engine_step_log)
        executor.finished.connect(self._on_engine_step_finished)
        executor.closed.connect(self._on_step_closed)
        self._step = executor
        if self._start_executor(executor):
            self._refresh_run_indicators()

    def _auto_start_engine(self, keys: list[str]) -> None:
        if self._auto_sequence_active:
            self.start_engine(list(keys), internal=True)

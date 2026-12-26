"""运行编排 · 仅用于历史兼容测试的并行计划控制器。

每轨复用单队列的 SerialRun，独立管理报告记录器与游戏关闭。
实际计划统一由 AutoSequence 调度。

每个步骤都通过统一执行器（``orchestration.steps.StepExecutor``）运行：任务线程由
``WorkerStepExecutor`` 执行；完整引擎与游戏启动器由模块声明的执行器执行
（``BaseGameModule.engine_executor`` / ``launch_executor``）。本类只负责轨道状态机、
报告与 UI 日志转发，不区分具体游戏。

运行状态（``_parallel_run`` / ``_parallel_statuses`` / ``_lane_release_pending``）
保存在宿主窗口上，本类只承载流程逻辑；窗口的方法保留为同名转发。
"""

from __future__ import annotations

import time

from PySide6.QtCore import QTimer

from ..background_task import BackgroundTask
from ..games import get_game
from ..modules import REGISTRY
from ..run_reports import RunReportRecorder
from ..runtime_log import append_runtime_log
from ..tasks import get_spec, report_task_label, schedule_plan_name, task_names
from ..ui_common import TaskBoard
from ..window import ensure_game_window_size, find_game_window
from .plan import ENGINE_STEP, WORKER_STEP, build_plan_groups, continues_same_game, current_actions, has_following_client, pending_group, plan_target_game, report_keys
from .serial import Advance, Phase
from .state import AutoLaneState, GameReleaseWait, ParallelAutoRun, ReleaseDecision
from .steps import LAUNCHER_KIND, StepExecutor, WorkerStepExecutor
from .summary import aggregate_parallel_summary


class ParallelLanes:
    """客户端轨 + 云游戏轨并行计划的调度；状态字段保存在宿主窗口上。"""

    def __init__(self, win) -> None:
        self.win = win

    def _later(self, lane: AutoLaneState, delay: int, callback) -> None:
        """轨道名可复用，延时操作只对原轨道的原阶段生效。"""
        token = lane.progress.token

        def invoke():
            run = self.win._parallel_run
            if (run is not None and not run.aborted and not run.finished
                    and run.lanes.get(lane.lane_id) is lane and lane.progress.accepts(token)):
                callback()

        QTimer.singleShot(delay, invoke)

    def start_background_plan(
        self,
        keys: list[str],
        name: str,
        cloud_keys: list[str],
        client_keys: list[str],
        marker: str | None = None,
    ) -> bool:
        if getattr(self.win, "_test_thread", None) is not None:
            return False
        if (
            self.win._background_run_active
            or self.win._auto_sequence_active
            or self.win._parallel_run is not None
            or getattr(self.win, "_step", None) is not None
        ):
            return False
        if not self.win._try_auto_lock(quiet=True):
            now = time.time()
            if now - self.win._schedule_skip_logged_at >= 60.0:
                self.win._schedule_skip_logged_at = now
                self.win.append_log("后台计划：另一个 GardenPilot 任务正在运行，稍后重试。")
            return False
        lanes: list[AutoLaneState] = []
        for lane_id, label, lane_keys in (
            ("cloud", "云游戏轨", list(cloud_keys)),
            ("client", "客户端轨", list(client_keys)),
        ):
            groups = build_plan_groups(lane_keys)
            if not groups:
                continue
            lanes.append(
                AutoLaneState(
                    lane_id,
                    label,
                    lane_keys,
                    groups,
                )
            )
        if not lanes:
            self.win._release_auto_lock()
            return False
        self.win._background_run_active = True
        self.win._background_plan_name = name
        self.win._background_marker = marker or "_".join(str(key) for key in keys)
        self.win._auto_started = True
        self.win.auto_wait_previous = False
        self.win.auto_mode = True
        self.win.auto_exit = False
        self.win.auto_keys = list(keys)
        self.win._auto_sequence_active = True
        self.win._auto_error = ""
        self.win._auto_run_failed = False
        self.win._auto_summaries = []
        self.win._auto_started_at = time.strftime("%Y-%m-%d %H:%M:%S")
        self.win._parallel_statuses = {}
        self.win._last_schedule_status = ""
        run = ParallelAutoRun(name, self.win._background_marker, list(keys), lanes)
        self.win._parallel_run = run
        self.win.append_log(f"后台计划触发：{name}（{task_names(keys)}）")
        self.win._append_schedule_log(f"后台计划触发：{name}")
        lane_text = "；".join(
            f"{lane.label}：{schedule_plan_name(lane.task_keys)}" for lane in lanes
        )
        self.win.append_log("并行计划轨道：" + lane_text)
        self.win._append_schedule_log("并行计划轨道：" + lane_text)
        self.win._refresh_run_indicators()
        for lane in lanes:
            self._later(lane, 0, lambda lid=lane.lane_id: self.win._advance_parallel_lane(lid))
        return True

    def format_status(self) -> str:
        parts: list[str] = []
        order: list[str] = []
        run = self.win._parallel_run
        if run is not None:
            order = list(run.lanes.keys())
        for lane_id in order or list(self.win._parallel_statuses.keys()):
            text = self.win._parallel_statuses.get(lane_id, "")
            if text:
                parts.append(text)
        return " ｜ ".join(parts)

    def set_lane_status(
        self, lane: AutoLaneState, message: str, board: TaskBoard | None = None
    ) -> None:
        if board is not None:
            board.set_status(message)
        text_value = str(message or "").strip()
        if not text_value:
            return
        if lane.last_status == text_value:
            return
        lane.last_status = text_value
        self.win._parallel_statuses[lane.lane_id] = f"{lane.label}：{text_value}"
        combined = self.win._format_parallel_status()
        if combined:
            self.win._last_schedule_status = combined
            if hasattr(self.win, "schedule_status"):
                self.win.schedule_status.setText("当前步骤：" + combined)
            tray = getattr(self.win, "tray", None)
            if tray is not None:
                tray.setToolTip("GardenPilot · " + combined)
        self.win._append_schedule_log(f"{lane.label}：{text_value}")
        self.win._sync_run_hud(update_passthrough=False)

    def begin_lane_report(
        self, lane: AutoLaneState, label: str, task_keys, game_keys
    ) -> None:
        old = lane.recorder
        if old is not None:
            BackgroundTask(self.win).start(lambda _log: old.finish("stopped"))
        lane.recorder = RunReportRecorder(label, list(task_keys), list(game_keys))
        lane.recorder.start()
        attach = getattr(self.win, "_attach_report_evidence", None)
        if callable(attach):
            attach(lane.recorder, game_keys)

    def finish_lane_report(
        self,
        lane: AutoLaneState,
        outcome: str,
        error: str = "",
        on_done=None,
        blocking: bool = False,
    ) -> None:
        recorder = lane.recorder
        lane.recorder = None
        if recorder is None:
            if on_done is not None:
                on_done()
            return
        if blocking:
            # 停止/退出路径需要同步拿到摘要，避免聚合时缺项。
            def record(summary) -> None:
                if summary is not None:
                    lane.summaries.append(summary)

            self.win._finish_report_recorder(
                recorder, outcome, error, on_done=record, blocking=True
            )
            if on_done is not None:
                on_done()
            return

        def complete(summary) -> None:
            if summary is not None:
                lane.summaries.append(summary)
            if on_done is not None:
                on_done()

        try:
            self.win._finish_report_recorder(recorder, outcome, error, on_done=complete)
        except Exception as exc:  # noqa: BLE001 - reporting must not stall a lane
            self.win.append_log(f"保存运行报告失败：{exc}")
            if on_done is not None:
                on_done()

    def advance_lane(self, lane_id: str) -> None:
        run = self.win._parallel_run
        if run is None or run.aborted or run.finished:
            return
        lane = run.lanes.get(lane_id)
        if lane is None or lane.done:
            return
        if lane_id in self.win._lane_release_pending:
            return
        if lane.active_kind or lane.executor is not None:
            return
        if lane.progress.phase != Phase.READY:
            return
        step = lane.progress.take()
        if step is None:
            self.win._finish_parallel_lane(lane_id)
            return
        kind, keys = step
        lane.step_failed = False
        lane.step_error = ""
        target_game = plan_target_game(kind, keys)
        if target_game and not self.win._release_lane_game_for_next(
            lane,
            target_game,
            on_result=lambda ok, lid=lane_id: self.win._resume_parallel_lane_release(lid, ok),
        ):
            return
        self.win._start_parallel_lane_step(lane_id, lane, kind, keys)

    def resume_lane_release(self, lane_id: str, ok: bool) -> None:
        run = self.win._parallel_run
        if run is None or run.aborted or run.finished:
            return
        lane = run.lanes.get(lane_id)
        if lane is None or lane.done:
            return
        if not ok:
            if lane.progress.retry():
                self._later(lane, 3000, lambda: self.win._advance_parallel_lane(lane_id))
            return
        self.win._start_parallel_lane_step(lane_id, lane, lane.current_kind, lane.current_keys)

    # ------------------------------------------------------- step executors
    def start_lane_step(
        self, lane_id: str, lane: AutoLaneState, kind: str, keys: list[str]
    ) -> None:
        if not lane.progress.launch():
            return
        keys = list(keys)
        target_game = plan_target_game(kind, keys)
        if not target_game and keys:
            try:
                target_game = get_spec(keys[0]).game
            except Exception:
                target_game = ""
        lane.active_kind = "starting"
        if kind == ENGINE_STEP:
            lane.active_game = target_game or lane.active_game
            try:
                lane.active_label = (
                    schedule_plan_name(keys)
                    or REGISTRY.get(lane.active_game).daily_label()
                )
            except Exception:
                lane.active_label = schedule_plan_name(keys) or task_names(keys)
            board = self.win.boards.get(lane.active_game)
            delay = 300
        else:
            lane.active_game = target_game
            lane.active_label = schedule_plan_name(keys) or task_names(keys)
            board = self.win._select_plan_board(keys, switch_ui=False)
            delay = 0
        self.win.append_log(
            "自动模式启动：" + lane.active_label + f"（{lane.label}）", board
        )
        self.win._append_schedule_log(f"开始模块（{lane.label}）：{lane.active_label}")
        self._later(lane, delay, lambda: self.start_lane_executor(lane_id, keys, kind, True))

    def _fail_lane_step(self, lane_id: str, lane: AutoLaneState, message: str) -> None:
        self.win.append_log("自动模式：" + message, lane.target)
        lane.failed = True
        lane.step_failed = True
        lane.error = message
        lane.step_error = message
        if lane.current_keys:
            lane.recorder = self.win._unstarted_report(lane.current_keys, message, scheduled=True)
            self.finish_lane_report(lane, "failed", message, blocking=True)
        lane.active_kind = ""
        self.set_lane_status(lane, "运行失败", lane.target)
        self.win._append_schedule_log(f"{lane.label}失败：{message}")
        self.schedule_lane_advance(lane_id, 0)

    def start_lane_executor(
        self, lane_id: str, keys: list[str], kind: str, allow_launch: bool = True
    ) -> None:
        run = self.win._parallel_run
        if run is None or run.aborted or run.finished:
            return
        lane = run.lanes.get(lane_id)
        if lane is None or lane.done or lane.active_kind != "starting":
            return
        keys = current_actions(keys, self.win._auto_started_at)
        if not keys:
            lane.active_kind = ""
            self.win._append_schedule_log(f"{lane.label}当前任务已过期或关闭，跳过启动。")
            self.schedule_lane_advance(lane_id, 0)
            return
        try:
            first_game = plan_target_game(kind, keys) or get_spec(keys[0]).game
            module = REGISTRY.get(first_game)
        except Exception as exc:  # noqa: BLE001 - surfaced on the lane
            lane.failed = True
            lane.error = str(exc)
            lane.active_kind = ""
            self.win._append_schedule_log(f"{lane.label}启动失败：{exc}")
            self.schedule_lane_advance(lane_id, 0)
            return
        target = self.win._lane_board_for_keys(keys)
        if kind != ENGINE_STEP and not getattr(module, "owns_game_session", False):
            try:
                from .. import child_session

                child_route = child_session.enabled_for(first_game)
            except Exception:  # noqa: BLE001 - child session is optional
                child_session = None
                child_route = False
            if child_route:
                # 子会话游戏：宿主机看不到窗口，启动交给子会话运行器完成。
                if allow_launch:
                    launcher = child_session.launch_executor(self.win, first_game, keys)
                    if launcher is not None:
                        self._start_lane_launcher(lane, launcher, target)
                        return
            else:
                window = find_game_window(get_game(first_game))
                needs_launch_check = window is None or (
                    allow_launch and getattr(module, "launch_checks_existing_window", False)
                )
                if needs_launch_check:
                    if allow_launch:
                        launcher = module.launch_executor(self.win, keys)
                        if launcher is not None:
                            self._start_lane_launcher(lane, launcher, target)
                            return
                    if window is None:
                        self._fail_lane_step(
                            lane_id,
                            lane,
                            f"没有找到{get_game(first_game).name}窗口，请先启动游戏并进入大世界",
                        )
                        return
        if kind == ENGINE_STEP:
            executor = module.engine_executor(self.win, keys)
            if executor is None:
                self._fail_lane_step(
                    lane_id, lane, f"{module.profile.name}没有可用的引擎执行器"
                )
                return
            for notice in executor.launch_notices:
                executor.write_notice(notice)
            self.begin_lane_report(
                lane,
                executor.report_label or lane.active_label,
                executor.report_keys or keys,
                [first_game],
            )
            run_label = lane.active_label
        else:
            if getattr(module, "keeps_window_size", False) and not child_route:
                ensure_game_window_size(
                    get_game(first_game),
                    lambda message, t=target: self.win.append_log(message, t),
                )
            if not getattr(lane, "active_game", ""):
                lane.active_game = first_game
            game_keys = list(dict.fromkeys(get_spec(key).game for key in keys))
            recorded_keys = report_keys(keys, lane.task_keys)
            run_label = report_task_label(recorded_keys) or task_names(keys)
            self.begin_lane_report(lane, run_label, recorded_keys, game_keys)
            for game_key in game_keys:
                REGISTRY.get(game_key).prepare_run(keys, auto=True)
            use_ocr = bool(target.ocr_check.isChecked()) if target is not None else True
            foreground = (
                bool(target.foreground_check.isChecked())
                if target is not None
                else False
            )
            executor = WorkerStepExecutor(self.win, keys, use_ocr, foreground)
            executor.scheduled = True
            executor.following_client = has_following_client(keys, lane.groups)
        lane.recorder.results = getattr(executor, "results", [])
        lane.target = target
        if kind != ENGINE_STEP:
            lane.run_exit_game = bool(
                target is not None
                and getattr(target, "exit_after_check", None) is not None
                and target.exit_after_check.isChecked()
                and not continues_same_game(keys, lane.groups)
            )
        self._attach_lane_executor(lane, executor)
        executor.start()
        lane.thread = executor.thread
        lane.worker = executor.worker
        if kind == ENGINE_STEP:
            self.win._refresh_run_indicators()
            append_runtime_log(
                f"parallel engine start lane={lane_id} keys={keys} game={first_game}"
            )
            return
        if target is not None:
            target.set_running(True)
            self.set_lane_status(lane, "运行中", target)
        self.win.append_log(f"开始运行：{run_label}（{lane.label}）", target)
        self.win._append_schedule_log(f"开始运行（{lane.label}）：{run_label}")
        self.win._refresh_run_indicators()
        append_runtime_log(
            f"parallel worker start lane={lane_id} keys={keys} game={first_game}"
        )

    def _attach_lane_executor(
        self, lane: AutoLaneState, executor: StepExecutor
    ) -> None:
        callbacks = self.win._lane_callbacks(lane)
        lane.executor = executor
        lane.thread = executor.thread
        lane.worker = executor.worker
        lane.active_kind = executor.kind
        lane.pending_step = None
        executor.log.connect(callbacks.step_log)
        executor.status.connect(callbacks.step_status)
        executor.preview.connect(callbacks.step_preview)
        executor.failed.connect(callbacks.step_failed)
        executor.finished.connect(callbacks.step_finished)
        executor.closed.connect(callbacks.step_closed)

    def _start_lane_launcher(
        self, lane: AutoLaneState, executor: StepExecutor, target
    ) -> None:
        lane.target = target
        for notice in executor.launch_notices:
            self.win.append_log(notice, target)
        if target is not None:
            target.set_running(True)
            target.set_status(executor.start_status or "正在启动…")
        self._attach_lane_executor(lane, executor)
        executor.start()
        lane.thread = executor.thread
        lane.worker = executor.worker

    # ------------------------------------------------------ executor signals
    def on_executor_log(self, lane_id: str, message: str) -> None:
        run = self.win._parallel_run
        if run is None:
            return
        lane = run.lanes.get(lane_id)
        if lane is None:
            return
        executor = lane.executor
        kind = getattr(executor, "kind", "")
        if kind == "engine":
            # 引擎执行器自己负责页面与中央日志，这里只补运行报告。
            if lane.recorder is not None:
                lane.recorder.log(message)
            return
        self.win.append_log(message, lane.target)
        if lane.recorder is not None:
            lane.recorder.log(message)
        if kind == LAUNCHER_KIND:
            if executor is None or not executor.is_chatter(message):
                self.win._append_schedule_log(f"{lane.label}：{message}")
        elif str(message).startswith("开始任务："):
            self.win._sync_run_hud(update_passthrough=False)

    def on_executor_status(self, lane_id: str, message: str) -> None:
        run = self.win._parallel_run
        if run is None:
            return
        lane = run.lanes.get(lane_id)
        if lane is None:
            return
        self.set_lane_status(lane, message, lane.target)

    def on_executor_preview(self, lane_id: str, frame) -> None:
        run = self.win._parallel_run
        if run is None:
            return
        lane = run.lanes.get(lane_id)
        if lane is None:
            return
        if lane.recorder is not None:
            lane.recorder.frame(frame)
        self.win.show_frame(frame, lane.target)

    def on_executor_failed(self, lane_id: str, message: str) -> None:
        run = self.win._parallel_run
        if run is None:
            return
        lane = run.lanes.get(lane_id)
        if lane is None:
            return
        text_value = str(message)
        lane.step_failed = True
        lane.step_error = text_value
        lane.failed = True
        lane.error = text_value
        if lane.recorder is not None:
            lane.recorder.add_issue("运行失败", text_value)
        self.set_lane_status(lane, "运行失败", lane.target)
        self.win._append_schedule_log(f"失败（{lane.label}）：" + text_value)

    def on_executor_finished(self, lane_id: str) -> None:
        run = self.win._parallel_run
        if run is None:
            return
        lane = run.lanes.get(lane_id)
        if lane is None or lane.done:
            return
        executor = lane.executor
        if executor is None:
            return
        target = lane.target
        stopped = bool(
            run.aborted or lane.stopping or executor.stop_requested
        )
        if executor.kind == LAUNCHER_KIND:
            self._finish_launcher(run, lane, executor, stopped)
            return
        if executor.kind == "engine":
            ok = bool(executor.ok)
            outcome = "stopped" if stopped else ("success" if ok else "failed")
            error = "" if ok or stopped else "每日任务引擎返回失败"
            append_runtime_log(
                f"parallel engine finished lane={lane_id} ok={ok} stopped={stopped}"
            )
            if not ok and not stopped:
                lane.failed = True
                lane.error = error
            state_text = "已停止" if stopped else ("已完成" if ok else "运行失败")
            try:
                executor.set_ui_running(False)
                executor.set_status_text("已完成" if ok else "运行失败")
                self.set_lane_status(
                    lane, state_text, self.win.boards.get(executor.game_key)
                )
                self.win._append_schedule_log(
                    f"{executor.report_label or lane.active_label}（{lane.label}）："
                    + state_text
                )
            except Exception as exc:  # noqa: BLE001 - UI refresh must not stall the lane
                self.win.append_log(f"刷新每日任务状态失败：{exc}")
            delay = 500
        else:
            outcome = "stopped" if stopped else (
                "failed" if lane.step_failed else "success"
            )
            label = lane.active_label or schedule_plan_name(lane.current_keys) or "任务"
            error = lane.step_error if outcome == "failed" else ""
            append_runtime_log(
                f"parallel worker finished lane={lane_id} outcome={outcome} "
                f"target={type(target).__name__ if target else '?'}"
            )
            try:
                if target is not None:
                    target.set_running(False)
                state_text = {
                    "stopped": "已停止",
                    "failed": "运行失败",
                }.get(outcome, "已完成")
                self.set_lane_status(lane, state_text, target)
                self.win._append_schedule_log(
                    f"运行结束（{lane.label}）：{label}"
                    + ("（有失败项）" if outcome == "failed" else "")
                )
            except Exception as exc:  # noqa: BLE001 - UI refresh must not stall a lane
                self.win.append_log(f"刷新任务状态失败：{exc}")
            delay = 600
        if isinstance(executor, StepExecutor):
            executor.show_results(target)
        exit_game = lane.run_exit_game
        lane.run_exit_game = False
        token = lane.progress.token

        def advance() -> None:
            if self.win._parallel_run is not run or not lane.progress.accepts(token):
                return
            if run.aborted or stopped:
                lane.progress.finish()
                self.win._maybe_finalize_aborted_parallel_run()
                return
            self.schedule_lane_advance(lane_id, delay)

        def after_report() -> None:
            if self.win._parallel_run is not run or not lane.progress.accepts(token):
                return
            lane.step_failed = False
            lane.step_error = ""
            lane.active_kind = ""
            if exit_game and not stopped and outcome == "success":
                self.win._close_lane_target_game(
                    lane, target, on_done=lambda _ok: advance()
                )
                return
            advance()

        self.finish_lane_report(lane, outcome, error, on_done=after_report)

    def _finish_launcher(
        self, run: ParallelAutoRun, lane: AutoLaneState, executor: StepExecutor, stopped: bool
    ) -> None:
        game_key = executor.game_key
        try:
            game_name = get_game(game_key).name
        except KeyError:
            game_name = game_key
        ok = bool(executor.ok)
        cancelled = bool(stopped or getattr(executor, "cancelled", False))
        if not ok and not cancelled:
            lane.failed = True
            lane.error = f"{game_name}启动失败。"
            lane.recorder = self.win._unstarted_report(executor.task_keys, lane.error, scheduled=True)
            self.finish_lane_report(lane, "failed", lane.error, blocking=True)
        append_runtime_log(
            f"parallel launch finished lane={lane.lane_id} game={game_key} "
            f"ok={ok} cancelled={cancelled}"
        )
        self.win._append_schedule_log(
            f"{game_name}启动完成，开始执行任务。"
            if ok
            else (f"{game_name}启动已停止。" if cancelled else f"{game_name}启动失败。")
        )
        if lane.target is not None:
            lane.target.set_running(False)
        if run.aborted or cancelled:
            lane.active_kind = ""
            lane.progress.finish()
            self.win._maybe_finalize_aborted_parallel_run()
            return
        if ok:
            if lane.target is not None:
                lane.target.set_status("启动完成")
            lane.pending_step = (WORKER_STEP, list(executor.task_keys), False)
            lane.active_kind = "starting"
            QTimer.singleShot(
                60000,
                lambda lid=lane.lane_id, ex=executor: self._launch_exit_watchdog(lid, ex),
            )
            return
        if lane.target is not None:
            lane.target.set_status("启动失败")
        self.win.append_log(f"自动模式：未能启动{game_name}，跳过本项。", lane.target)
        lane.active_kind = ""
        self.schedule_lane_advance(lane.lane_id, 0)

    def _launch_exit_watchdog(self, lane_id: str, executor) -> None:
        run = self.win._parallel_run
        if run is None or run.aborted or run.finished:
            return
        lane = run.lanes.get(lane_id)
        if lane is None or lane.done or lane.executor is not executor:
            return
        try:
            game_name = get_game(executor.game_key).name
        except KeyError:
            game_name = executor.game_key
        lane.failed = True
        lane.error = f"{game_name}启动线程未及时退出。"
        self.win._abort_parallel_run(mark_done=False)

    def on_executor_closed(self, lane_id: str, executor) -> None:
        run = self.win._parallel_run
        if run is None:
            return
        lane = run.lanes.get(lane_id)
        if lane is None:
            return
        if lane.executor is not executor:
            return
        lane.executor = None
        lane.thread = None
        lane.worker = None
        pending = lane.pending_step
        lane.pending_step = None
        if run.aborted:
            self.win._maybe_finalize_aborted_parallel_run()
            return
        if pending and not lane.done:
            kind, keys, allow_launch = pending
            self.start_lane_executor(lane_id, list(keys), kind, allow_launch)

    def schedule_lane_advance(self, lane_id: str, delay: int = 600) -> None:
        run = self.win._parallel_run
        if run is None or run.aborted or run.finished:
            return
        lane = run.lanes.get(lane_id)
        if lane is not None and lane.progress.drain(time.monotonic(), timeout=60):
            self._later(lane, int(delay), lambda: self.win._wait_and_advance_parallel_lane(lane_id, 0))

    def wait_and_advance_lane(
        self, lane_id: str, attempts: int = 0
    ) -> None:
        run = self.win._parallel_run
        if run is None or run.aborted or run.finished:
            return
        lane = run.lanes.get(lane_id)
        if lane is None or lane.progress.phase != Phase.DRAINING:
            return
        decision = lane.progress.advance(
            time.monotonic(), busy=lane.executor is not None or bool(lane.active_kind),
            queued=bool(self.win._schedule_queue), pending_group=pending_group,
        )
        if decision == Advance.TIMEOUT:
            lane.failed = True
            lane.error = "上一模块超过 60 秒仍未退出，已停止并行计划。"
            self.win.append_log(f"{lane.label}：上一模块超过 60 秒仍未退出，停止后续模块。")
            self.win._append_schedule_log(f"{lane.label}：上一模块未退出，停止后续模块。")
            self.win._abort_parallel_run(mark_done=False)
        elif decision in (Advance.WAIT, Advance.LOG_WAIT):
            self._later(lane, 200, lambda: self.win._wait_and_advance_parallel_lane(lane_id, attempts + 1))
        elif decision == Advance.COMPLETE:
            self.win._finish_parallel_lane(lane_id)
        else:
            self.win._advance_parallel_lane(lane_id)

    def release_lane_game(
        self, lane: AutoLaneState, next_game: str, on_result=None
    ) -> bool:
        previous = lane.active_game
        if not previous or previous == next_game:
            return True
        try:
            game_name = get_game(previous).name
        except KeyError:
            lane.active_game = ""
            return True
        module = REGISTRY.get(previous)
        if module is None:
            lane.active_game = ""
            return True
        if lane.lane_id in self.win._lane_release_pending:
            return False
        run = self.win._parallel_run
        if lane.release_wait is None:
            lane.release_wait = GameReleaseWait(game_name)
        wait = lane.release_wait

        def log(message: str) -> None:
            self.win.append_log(message)
            self.win._append_schedule_log(message)

        def decide(decision: ReleaseDecision) -> None:
            if self.win._parallel_run is not run or lane.release_wait is not wait:
                return
            self.win._lane_release_pending.discard(lane.lane_id)
            if run is None or run.aborted or run.finished or lane.done:
                return
            if decision == ReleaseDecision.RELEASED:
                lane.release_wait = None
                lane.active_game = ""
                self.win._append_schedule_log(
                    f"{lane.label}：{game_name}已完全退出，继续下一个模块。"
                )
            elif decision == ReleaseDecision.TIMEOUT:
                lane.failed = True
                lane.error = wait.error
                log(f"{lane.label}：{wait.error}")
                self.win._finish_parallel_lane(lane.lane_id)
                return
            else:
                log(f"{lane.label}：尚未确认{game_name}已退出，3 秒后重试。")
            if on_result is not None:
                on_result(decision == ReleaseDecision.RELEASED)

        def fail(message: str) -> None:
            log(f"关闭{game_name}失败：{message}")

        done = wait.begin(decide)
        if done is None:
            return False
        self.win._lane_release_pending.add(lane.lane_id)
        self.win.append_log(
            f"自动模式（{lane.label}）：关闭{game_name}后再继续下一个模块…"
        )
        self.win._append_schedule_log(f"{lane.label}：等待{game_name}完全退出…")
        self.win._close_session_async(
            lambda log_cb: bool(module.close_session(log_cb)),
            log,
            done,
            on_error=fail,
        )
        return False

    def close_lane_target_game(self, lane: AutoLaneState, target, on_done=None) -> None:
        if target is None:
            if on_done is not None:
                on_done(False)
            return
        game_key = str(getattr(target, "game_key", "") or "")
        if not game_key:
            if on_done is not None:
                on_done(False)
            return
        try:
            module = REGISTRY.get(game_key)
        except KeyError:
            if on_done is not None:
                on_done(False)
            return
        game_name = module.profile.name
        launcher_note = module.close_note()
        self.win.append_log(
            f"任务结束，正在关闭{game_name}游戏{launcher_note}…", target
        )

        def log_close(message: str) -> None:
            self.win.append_log(message, target)
            self.win._append_schedule_log(message)

        def done(close_ok: bool) -> None:
            if close_ok and lane.active_game == game_key:
                lane.active_game = ""
            if on_done is not None:
                on_done(bool(close_ok))

        def fail(message: str) -> None:
            self.win.append_log(f"关闭{game_name}游戏失败：{message}", target)

        def closer(emit) -> bool:
            return bool(module.close_after_run(emit))

        self.win._close_session_async(closer, log_close, done, on_error=fail)

    def finish_lane(self, lane_id: str) -> None:
        run = self.win._parallel_run
        if run is None or run.aborted or run.finished:
            return
        lane = run.lanes.get(lane_id)
        if lane is None or lane.done:
            return

        def complete() -> None:
            if lane.recorder is not None:
                self.win._finish_lane_report(lane, "stopped", "任务未开始", blocking=True)
            lane.progress.finish()
            lane.active_kind = ""
            state_text = "运行失败" if lane.failed else "已完成"
            self.win._set_lane_status(lane, state_text, lane.target)
            self.win._append_schedule_log(f"{lane.label}完成（{state_text}）。")
            self.win._maybe_finish_parallel_run()

        complete()

    def maybe_finish_run(self) -> None:
        run = self.win._parallel_run
        if run is None or run.finished or run.aborted:
            return
        if not all(
            lane.done and lane.executor is None
            for lane in run.lanes.values()
        ):
            return
        run.finished = True
        outcome = (
            "failed" if any(lane.failed for lane in run.lanes.values()) else "success"
        )
        notification = aggregate_parallel_summary(run, outcome)
        outcome = notification["outcome"]
        if outcome == "success" and self.win.auto_keys:
            self.win._mark_plan_done(self.win.auto_keys)
        elif outcome == "failed":
            self.win.append_log("计划存在失败项，不写当日完成标记，便于补跑。")
        self.win._parallel_run = None
        self.win._parallel_statuses = {}
        self.win._auto_sequence_active = False
        self.win._background_run_active = False
        self.win._background_plan_name = ""
        self.win._background_marker = ""
        self.win._auto_started = False
        self.win.auto_mode = False
        self.win.auto_exit = False
        self.win._release_auto_lock()
        self.win._append_schedule_log(
            "全部计划模块已完成。" if outcome == "success" else "并行计划结束（有失败项）。"
        )
        self.win._last_schedule_status = "已完成" if outcome == "success" else "有失败项"
        if hasattr(self.win, "schedule_status"):
            self.win.schedule_status.setText("当前步骤：" + self.win._last_schedule_status)
        self.win._refresh_run_indicators()
        if notification and (notification.get("tasks") or outcome == "failed"):
            self.win._notify_run_finished(notification, is_auto=True)
        self.win._auto_summaries = []
        self.win._auto_started_at = ""
        self.win._auto_error = ""
        self.win._auto_run_failed = outcome == "failed"
        if hasattr(self.win, "refresh_schedules"):
            self.win.refresh_schedules()
        limits = getattr(self.win, "_plan_limits", None)
        if limits is not None and limits.complete():
            return
        self.win.append_log(
            "并行计划完成，GardenPilot 继续在托盘运行。"
            if outcome == "success"
            else "并行计划结束，存在失败项，GardenPilot 继续在托盘运行。"
        )
        QTimer.singleShot(1500, self.win._pump_schedule_queue)

    def abort_run(self, mark_done: bool = True) -> None:
        run = self.win._parallel_run
        if run is None or run.finalized:
            return
        if not run.aborted:
            run.aborted = True
            limits = getattr(self.win, "_plan_limits", None)
            if limits is None or not limits.timed_out:
                if mark_done and self.win.auto_keys:
                    self.win._mark_plan_done(self.win.auto_keys, stopped=True)
                self.win._schedule_queue.clear()
            for lane in run.lanes.values():
                lane.stopping = True
                executor = lane.executor
                if executor is not None:
                    try:
                        executor.stop()
                    except Exception:
                        pass
                else:
                    lane.active_kind = ""
                    lane.progress.finish()
                if lane.target is not None:
                    try:
                        stop_button = getattr(lane.target, "stop_button", None)
                        if stop_button is not None:
                            stop_button.setEnabled(False)
                        self.win._set_lane_status(lane, "正在停止…", lane.target)
                    except Exception:
                        pass
            self.win._append_schedule_log("并行计划正在停止…")
            if hasattr(self.win, "schedule_status"):
                self.win.schedule_status.setText("当前步骤：正在停止…")
            self.win._refresh_run_indicators()
        self.win._maybe_finalize_aborted_parallel_run()

    def maybe_finalize_aborted_run(self) -> None:
        run = self.win._parallel_run
        if run is None or not run.aborted or run.finalized:
            return
        for lane in run.lanes.values():
            if lane.executor is not None:
                return
        for lane in run.lanes.values():
            if lane.recorder is not None:
                self.win._finish_lane_report(lane, "stopped", "", blocking=True)
            lane.active_kind = ""
            lane.progress.finish()
        self.win._finalize_parallel_abort()

    def finalize_abort(self) -> None:
        run = self.win._parallel_run
        if run is None or run.finalized:
            return
        run.finalized = True
        limits = getattr(self.win, "_plan_limits", None)
        timed_out = bool(limits is not None and limits.timed_out)
        if limits is not None:
            limits.cancel()
        notification = aggregate_parallel_summary(run, "failed" if timed_out else "stopped")
        if timed_out and isinstance(notification, dict):
            notification["error"] = self.win._auto_error
        self.win._lane_release_pending.clear()
        self.win._parallel_run = None
        self.win._parallel_statuses = {}
        self.win._auto_sequence_active = False
        self.win._background_run_active = False
        self.win._background_plan_name = ""
        self.win._background_marker = ""
        self.win._auto_started = False
        self.win.auto_mode = False
        self.win.auto_exit = False
        self.win._child_session_logoff_pending = False
        self.win._release_auto_lock()
        if not timed_out:
            self.win._schedule_queue.clear()
        self.win._refresh_run_indicators()
        self.win._last_schedule_status = "计划超时" if timed_out else "已停止"
        if hasattr(self.win, "schedule_status"):
            self.win.schedule_status.setText("当前步骤：计划超时" if timed_out else "当前步骤：已停止")
        if timed_out:
            self.win._append_schedule_log("并行计划超时，GardenPilot 保持运行。")
            QTimer.singleShot(1500, self.win._pump_schedule_queue)
        else:
            self.win._append_schedule_log("并行计划已停止，GardenPilot 保持运行。")
        if notification and (notification.get("tasks") or notification.get("error")):
            self.win._notify_run_finished(notification, is_auto=True)
        self.win._auto_summaries = []
        self.win._auto_started_at = ""
        self.win._auto_error = ""
        self.win._auto_run_failed = False
        if hasattr(self.win, "refresh_schedules"):
            self.win.refresh_schedules()

    def shutdown_for_exit(self) -> bool:
        run = self.win._parallel_run
        if run is None:
            return True
        run.aborted = True
        for lane in run.lanes.values():
            lane.stopping = True
            executor = lane.executor
            if executor is not None:
                try:
                    executor.stop()
                except Exception:
                    pass
            if lane.recorder is not None:
                self.win._finish_lane_report(lane, "stopped", "GardenPilot 已退出", blocking=True)
        for lane in run.lanes.values():
            executor = lane.executor
            if executor is None:
                continue
            if not executor.shutdown(15000):
                append_runtime_log(
                    f"parallel lane thread did not stop within 15s lane={lane.lane_id}"
                )
                return False
        run.finalized = True
        self.win._parallel_run = None
        self.win._parallel_statuses = {}
        self.win._auto_sequence_active = False
        self.win._background_run_active = False
        self.win._background_plan_name = ""
        self.win._background_marker = ""
        self.win._auto_started = False
        self.win.auto_mode = False
        self.win.auto_exit = False
        self.win._release_auto_lock()
        self.win._refresh_run_indicators()
        return True
